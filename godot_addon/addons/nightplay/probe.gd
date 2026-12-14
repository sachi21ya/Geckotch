extends Node
## NightPlay probe (ADR-0014). Does nothing unless this is a debug build started with
## "-- --np-port=N". Then it listens on 127.0.0.1:N, one JSON-RPC 2.0 message per line,
## and holds every physics frame until the runner says how many frames may run.

const Sounds := preload("res://addons/nightplay/sounds.gd")
const PROTOCOL_VERSION := 1
const QUIT_MARKER := "NIGHTPLAY_QUIT"
const RulesApi := preload("res://addons/nightplay/rules_api.gd")
const Watchers := preload("res://addons/nightplay/watchers.gd")
const CheckpointFile := preload("res://addons/nightplay/checkpoint_file.gd")
const Pointer := preload("res://addons/nightplay/pointer.gd")
const Loads := preload("res://addons/nightplay/loads.gd")
const Tape := preload("res://addons/nightplay/tape.gd")
const Boot := preload("res://addons/nightplay/probe_boot.gd")
const CONNECT_WAIT_MS := 60000  # quit if no runner connects (an orphaned process)
const POLL_USEC := 300

var active := false
var api: RulesApi
var args := {}
var frame := 0  # frames completed since start

var _server: TCPServer
var _peer: StreamPeerTCP
var _buffer := PackedByteArray()
var _budget := 0
var _gated := true
var _running := false
var _advance_id: Variant = null
var _inputs: Array[Dictionary] = []
var _events: Array[Dictionary] = []
var _watchers: Watchers
var _quitting := false
var _released := false  # a person plays on (jump): no gate, and no quit when the runner leaves
var _audio_held := false  # the audio driver, held so that its clock does not run (ADR-0023)
var _window_guarded := false  # a drawn run's window, kept from the person's mouse and keys
var _loads: Loads  # scenes waited for while they load on a thread (ADR-0048)
var _tape: Tape  # a person's play, recorded or played back (ADR-0064)
var _stop_waiting := func() -> bool: return _quitting


func _ready() -> void:
	args = Boot.parse_args(OS.get_cmdline_user_args())
	if not OS.has_feature("debug") or not args.has("np-port"):
		set_process(false)
		set_physics_process(false)
		return
	active = true
	process_mode = Node.PROCESS_MODE_ALWAYS
	if DisplayServer.get_name() == "headless":
		# No window: the root would be a sliver (100x100, or a 1920x1920 square with
		# "expand"), and the GUI would lay out and pick clicks in it. Give it the
		# project's own size, as a window would (G5b, ADR-0018).
		get_tree().root.size = Vector2i(
			int(ProjectSettings.get_setting("display/window/size/viewport_width", 1152)),
			int(ProjectSettings.get_setting("display/window/size/viewport_height", 648)))
	_hold_outside()
	_loads = Loads.new(String(args.get("np-hold-loads", "0")) == "1")
	api = RulesApi.new(self)
	preload("res://addons/nightplay/expressions.gd").install(api)  # np.eval, np.watch (ADR-0058)
	preload("res://addons/nightplay/entry.gd").install(api)  # np.entry.start, .poll (ADR-0086)
	Boot.load_glue(String(args.get("np-glue", "")), api)
	_watchers = Watchers.new(self, api)
	_tape = Tape.new(self)
	Sounds.current = Sounds.new(get_tree())  # np.sounds() (ADR-0096)
	process_priority = 2147483647  # _process runs after the game's: the tape's frame end
	_server = TCPServer.new()
	var err := _server.listen(int(args["np-port"]), "127.0.0.1")
	if err != OK:
		push_error("NightPlay: cannot listen on port %s (error %d)" % [args["np-port"], err])
		_quit(70)
		return
	get_tree().physics_frame.connect(_gate)


## Only what NightPlay puts in may reach the game (ADR-0023).
##
## Sound: Godot mixes it on a thread of its own against the wall clock, while the frames
## run as fast as the runner asks for them. When a sound ends, and everything a game does
## on "finished" (freeing a player, drawing a random number), would land on a frame that
## depends on the machine's speed. Holding the driver stops that clock: sounds start and
## never end, the same in every run. "--np-audio=live" leaves it running.
##
## Window: a headless run has none, so the person at the machine cannot reach it. A drawn
## run's window is made one that takes no focus and lets the mouse through.
func _hold_outside() -> void:
	if String(args.get("np-audio", "stopped")) != "live":
		AudioServer.lock()
		_audio_held = true
	if DisplayServer.get_name() != "headless":
		DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_NO_FOCUS, true)
		DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_MOUSE_PASSTHROUGH, true)
		_window_guarded = true


## Lets go of the audio driver and the window: when a person plays on, and before the
## engine shuts down (it waits for the audio thread, which would wait for the driver).
func _let_go_outside() -> void:
	if _audio_held:
		_audio_held = false
		AudioServer.unlock()
	if _window_guarded:
		_window_guarded = false
		DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_NO_FOCUS, false)
		DisplayServer.window_set_flag(DisplayServer.WINDOW_FLAG_MOUSE_PASSTHROUGH, false)


func _notification(what: int) -> void:
	if what == NOTIFICATION_EXIT_TREE or what == NOTIFICATION_PREDELETE:
		if _tape != null:
			_tape.finish("closed")  # the person closed the window
		_let_go_outside()  # the game quit by itself, or the tree is going away
	elif _tape != null and what in [NOTIFICATION_APPLICATION_FOCUS_IN, NOTIFICATION_APPLICATION_FOCUS_OUT]:
		_tape.focus(what == NOTIFICATION_APPLICATION_FOCUS_IN)


## Runs at the start of every physics frame: finish the frame that ran, then wait.
func _gate() -> void:
	if _quitting:
		return
	if _running:
		_running = false
		frame += 1
		var seen := _watchers.after_frame(frame)
		_tape.after_frame(frame, seen)
		if _released:
			Boot.report(seen)
		elif _tape.mode != Tape.Mode.RECORD:
			_events.append_array(seen)
		_budget -= 1
		if _budget <= 0 and _advance_id != null:
			_reply(_advance_id, {"frame": frame, "scene": api.scene_name(), "events": _events})
			_events = []
			_advance_id = null
	var waited_since := Time.get_ticks_msec()
	while _gated and _budget <= 0 and not _quitting:
		if not _serve_once():
			OS.delay_usec(POLL_USEC)
		if _peer == null and Time.get_ticks_msec() - waited_since > CONNECT_WAIT_MS:
			push_error("NightPlay: no runner connected; quitting")
			_quit(71)
	if _tape.mode == Tape.Mode.RECORD:
		_serve_once()  # the runner may still ask (run.quit); nobody holds the frame
	if _quitting:
		return
	if not _released:
		_loads.wait(_stop_waiting)  # threaded loads land between frames (ADR-0048)
	if _tape.mode == Tape.Mode.OFF:
		_apply_inputs(frame, true)  # a tape puts its input in at the frame's end instead
	_running = true


func _physics_process(_delta: float) -> void:
	if not active or _quitting:
		return
	var violations: Array[Dictionary] = api.evaluate_space(frame)
	for violation in violations:
		var item := Watchers.event("violation", frame, api.scene_name(), violation)
		_events.append(item)
		_tape.note(item)


## The last of every frame (process_priority): where a tape puts in the next frame's input.
func _process(_delta: float) -> void:
	if active and not _quitting:
		if Sounds.current != null:
			Sounds.current.call("poll")  # the frame's sounds, before its print
		_tape.late(frame)


## The frame an input event that reaches the game now acts in first.
func next_frame() -> int:
	return frame + (1 if _running else 0)


## The queued inputs for frames up to `next`, left in Input for Godot to hand over.
func apply_inputs_before(next: int) -> void:
	_apply_inputs(next, false)


func _apply_inputs(upto: int, flush: bool) -> void:
	var keep: Array[Dictionary] = []
	var applied := false
	for item in _inputs:
		if int(item["frame"]) > upto:
			keep.append(item)
			continue
		var name := String(item["action"])
		if name.begins_with("click:") or name.begins_with("look:"):
			Pointer.send(name, api, get_viewport())
			applied = true
			continue
		if name.begins_with("key:"):
			# A key as it is (ADR-0044): for games that read keys, not actions.
			var key := InputEventKey.new()
			key.keycode = OS.find_keycode_from_string(name.substr(4))
			key.physical_keycode = key.keycode
			key.pressed = bool(item["pressed"])
			Input.parse_input_event(key)
			applied = true
			continue
		var event := InputEventAction.new()
		event.action = StringName(item["action"])
		event.pressed = bool(item["pressed"])
		event.strength = float(item.get("strength", 1.0)) if event.pressed else 0.0
		Input.parse_input_event(event)
		applied = true
	_inputs = keep
	if applied and flush:
		# Godot hands buffered input over at the start of the next frame; flush now so an
		# input for frame F acts in frame F (found with checkpoints, 2026-11-13).
		Input.flush_buffered_events()


# --- connection -------------------------------------------------------------------

## Reads and answers what has arrived. Returns false when there was nothing to do.
func _serve_once() -> bool:
	if _peer == null:
		if not _server.is_connection_available():
			return false
		_peer = _server.take_connection()
		_peer.set_no_delay(true)
	_peer.poll()
	if _peer.get_status() != StreamPeerTCP.STATUS_CONNECTED:
		_peer = null
		if not _released:
			_quit(0)
		return true
	var available := _peer.get_available_bytes()
	if available <= 0:
		return false
	var got := _peer.get_data(available)
	if int(got[0]) != OK:
		return false
	_buffer.append_array(got[1])
	var did := false
	while true:
		var at := _buffer.find(10)
		if at < 0:
			break
		var line := _buffer.slice(0, at).get_string_from_utf8()
		_buffer = _buffer.slice(at + 1)
		did = true
		_handle(line)
		if _quitting:
			break
	return did


func _handle(line: String) -> void:
	var message: Variant = JSON.parse_string(line)
	if not message is Dictionary or not message.has("id") or not message.has("method"):
		return
	var id: Variant = message["id"]
	var params: Dictionary = message.get("params", {}) if message.get("params") is Dictionary else {}
	var method := String(message["method"])
	match method:
		"hello":
			_reply(id, {
				"protocol_version": PROTOCOL_VERSION,
				"app_name": String(ProjectSettings.get_setting("application/config/name", "")),
				"app_version": String(ProjectSettings.get_setting("application/config/version", "")),
				"capabilities": ["frames"],
			})
		"run.advance":
			var frames := int(params.get("frames", 1))
			if frames < 1:
				_error(id, -32602, "frames must be at least 1")
				return
			_budget = frames
			_advance_id = id  # answered by _gate once the frames have run
		"run.release":
			_let_go_outside()
			_gated = false
			_released = true
			active = false  # the game behaves as in a normal debug run (focus pause included)
			_reply(id, {})
		"run.quit":
			_reply(id, {})
			_quit(0)
		"input.action":
			_queue_input(id, {"frame": frame, "action": params.get("action", ""),
				"pressed": params.get("pressed", true), "strength": params.get("strength", 1.0)}, true)
		"input.sequence":
			var events: Variant = params.get("events", [])
			if not events is Array:
				_error(id, -32602, "events must be a list")
				return
			for item: Variant in events:
				if not item is Dictionary or not _queue_input(id, item, false):
					return
			_reply(id, {})
		"scene.current":
			_reply(id, {"scene": api.scene_name()})
		"scene.load":
			var result: Variant = api.load_scene(String(params.get("scene", "")))
			if result is String:
				_error(id, 1002, result)
			else:
				_reply(id, {})
		"ui.targets":
			_reply(id, {"targets": api.targets()})
		"state.paths":
			_reply(id, {"paths": api.state_paths()})
		"state.save":
			_save_state(id, String(params.get("path", "")))
		"state.load":
			_load_state(id, String(params.get("path", "")))
		"state.get":
			var paths: Variant = params.get("paths", [])
			_reply(id, {"values": api.read_state(paths if paths is Array else [])})
		"command.list":
			_reply(id, {"commands": api.command_list()})
		"command.run":
			var outcome: Dictionary = api.run_command(String(params.get("name", "")), params.get("args", {}))
			if outcome.has("error"):
				_error(id, int(outcome["code"]), String(outcome["error"]))
			else:
				_reply(id, {"result": outcome.get("result")})
		"rng.seed":
			api.seed_rng(int(params.get("seed", 0)))
			_reply(id, {})
		"tape.record", "tape.play", "tape.finish":
			var done := _tape.handle(method, params)
			if method == "tape.record" and not done.has("error") and bool(params.get("stepped", false)):
				pass  # stepped: the runner still gives the frames, as in a replay (geckotch walk)
			elif method == "tape.record" and not done.has("error"):
				_gated = false  # the frames run on the wall clock now, for a person
				_watchers.stop_screens()  # reading the screen back would make frames slow
				_let_go_outside()
				DisplayServer.window_move_to_foreground()
			_answer(id, done)
		_:
			_error(id, -32601, "unknown method " + method)


## Writes scene, frame, seed, time scale and the game's own data (np.saver) to `path`
## as Godot text (var_to_str), so a fresh process can carry on from here (ADR-0017).
func _save_state(id: Variant, path: String) -> void:
	_answer(id, CheckpointFile.save(api, frame, path))


func _load_state(id: Variant, path: String) -> void:
	_answer(id, CheckpointFile.restore(api, path))


## What a helper did: {"result": ...}, or {"error": [code, message]}.
func _answer(id: Variant, done: Dictionary) -> void:
	if done.has("error"):
		_error(id, int(done["error"][0]), String(done["error"][1]))
	else:
		_reply(id, done["result"])


func _queue_input(id: Variant, item: Dictionary, reply: bool) -> bool:
	var action := String(item.get("action", ""))
	var pointer := action.begins_with("click:") or action.begins_with("look:")
	var key := action.begins_with("key:")
	if key and OS.find_keycode_from_string(action.substr(4)) == KEY_NONE:
		_error(id, -32602, "unknown key " + action)
		return false
	if not pointer and not key and not InputMap.has_action(action):
		_error(id, -32602, "unknown input action " + action)
		return false
	_inputs.append({"frame": int(item.get("frame", frame)), "action": action,
		"pressed": bool(item.get("pressed", true)), "strength": float(item.get("strength", 1.0))})
	if reply:
		_reply(id, {})
	return true


func _reply(id: Variant, result: Variant) -> void:
	_send({"jsonrpc": "2.0", "id": id, "result": RulesApi.jsonable(result)})


func _error(id: Variant, code: int, message: String) -> void:
	_send({"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}})


func _send(message: Dictionary) -> void:
	if _peer != null and _peer.get_status() == StreamPeerTCP.STATUS_CONNECTED:
		_peer.put_data((JSON.stringify(message) + "\n").to_utf8_buffer())


# --- lifecycle --------------------------------------------------------------------

func _quit(code: int) -> void:
	if _quitting:
		return
	_quitting = true
	_gated = false
	if api != null:
		api.run_before_quit()
	if _tape != null:
		_tape.finish("quit")
	_let_go_outside()
	Boot.print_hits()
	print(QUIT_MARKER)
	printerr(QUIT_MARKER)
	get_tree().quit(code)
