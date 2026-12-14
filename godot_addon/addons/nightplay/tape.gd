extends RefCounted
## Geckotch tape (ADR-0064): records a person's play as the raw input events the game
## got, and plays such a recording back through the same door.
##
## Frames: an event is numbered with the frame it reached the game before (the probe's
## next frame). Recording takes each event from the root window's `window_input`, which
## Godot emits before the game's _input, the GUI and _unhandled_input see it. Playing puts
## the events of frame N into Input at the very end of frame N-1 (the probe's _process,
## last of all) without flushing: Godot hands them over at the top of the next iteration,
## where it hands over the operating system's input, so "just pressed" counts the same.
##
## Lines (JSON, one each) go after the head NightPlay wrote: "ev" events, "fp" prints of
## the state, "watch" what the watchers saw, "focus" the window's focus, "end" how the
## recording went, "play" how many events a replay put in and the game got.
##
## With `telemetry` (a path), every frame also writes one line there (ADR-0099): the frame
## "f", its work in ms "ms" (process and physics, not the wait for the clock), the nodes
## "n", a print "h" of the state's values (the tape's paths, read every frame) and the
## input events that reached the game "i". It is how long each input took to move the game.

enum Mode { OFF, RECORD, PLAY }

const RulesApi := preload("res://addons/nightplay/rules_api.gd")
const SLOW_USEC := 25000  # a frame slower than 25 ms counts as slow (redteam-14 G1)
const WAIT_SLICE_USEC := 500
const SKIP := ["script", "resource_local_to_scene", "resource_name", "resource_path"]

var mode := Mode.OFF
var _probe: Node
var _file: FileAccess
var _paths: Array = []
var _every := 30
var _limit := 0  # record: stop after this many frames (0: when the window closes)
var _fps := 60
var _t0 := 0  # where frame 0 would have started (moves on after a hitch)
var _began := 0  # when the tape started, for real time
var _last := 0
var _slow := 0
var _max_gap := 0
var _mid := 0
var _dropped := 0  # usec of hitches not caught up
var _between := false  # between a frame's end and the next frame's start
var _ended := false
var _queue := {}  # play: frame -> Array of [class, data]
var _expected := {}  # play: frame -> events put in for it
var _got := {}  # play: frame -> events the game got
var _injected := 0
var _dispatched := 0
var _off: Array[int] = []
var _stepped := false  # record: the runner gives the frames (no wall clock), as a replay
var _tm: FileAccess  # the frames' telemetry (ADR-0099), or null
var _heard := {}  # record: frame -> events the game got


func _init(probe: Node) -> void:
	_probe = probe


## tape.record {path, paths, every, frames}, tape.play {path, out, paths, every},
## tape.finish: {"result": ...} or {"error": [code, message]}.
func handle(method: String, params: Dictionary) -> Dictionary:
	match method:
		"tape.record":
			return _start(Mode.RECORD, String(params.get("path", "")), params)
		"tape.play":
			var loaded := _load(String(params.get("path", "")))
			if loaded != "":
				return {"error": [1002, loaded]}
			return _start(Mode.PLAY, String(params.get("out", "")), params)
		"tape.finish":
			finish("runner")
			return {"result": {}}
	return {"error": [-32601, "unknown method " + method]}


func _start(how: Mode, path: String, params: Dictionary) -> Dictionary:
	if mode != Mode.OFF:
		return {"error": [1002, "a tape is already running"]}
	_file = FileAccess.open(path, FileAccess.READ_WRITE)
	if _file == null:
		return {"error": [1002, "cannot open %s (error %d)" % [path, FileAccess.get_open_error()]]}
	_file.seek_end()
	# The window first: mouse motion reaches the game scaled by the stretch
	# (Viewport._make_input_local), so a replay in another size turns the view by another
	# amount. The runner compares this line before playing (ADR-0064).
	var size := DisplayServer.window_get_size()
	var scale := _probe.get_tree().root.get_final_transform().get_scale().x
	_write({"k": "win", "size": [size.x, size.y], "scale": snappedf(scale, 0.000001)})
	_file.flush()
	_paths = params.get("paths", []) if params.get("paths") is Array else []
	_every = maxi(1, int(params.get("every", 30)))
	_limit = int(params.get("frames", 0))
	_fps = Engine.physics_ticks_per_second
	_stepped = bool(params.get("stepped", false))
	var telemetry := String(params.get("telemetry", ""))
	if telemetry != "":
		_tm = FileAccess.open(telemetry, FileAccess.WRITE)
		if _tm == null:
			return {"error": [1002, "cannot open %s (error %d)" % [telemetry, FileAccess.get_open_error()]]}
	mode = how
	_probe.get_tree().root.window_input.connect(_on_input)
	_t0 = Time.get_ticks_usec()
	_began = _t0
	_last = _t0
	return {"result": {"frame": _probe.frame}}


## Reads the "ev" lines of a recording into the queue.
func _load(path: String) -> String:
	var text := FileAccess.get_file_as_string(path)
	if text == "":
		return "cannot read " + path
	for line in text.split("\n", false):
		var item: Variant = JSON.parse_string(line)
		if item is Dictionary and String(item.get("k", "")) == "ev":
			var frame := int(item["f"])
			if not _queue.has(frame):
				_queue[frame] = []
			_queue[frame].append([String(item["c"]), String(item["p"])])
	return ""


## The probe's gate, once the frame count moved on to `frame`: prints and watcher events.
func after_frame(frame: int, seen: Array[Dictionary]) -> void:
	if mode == Mode.OFF or _ended:
		return
	_between = false
	for item in seen:
		note(item)
	if mode == Mode.PLAY and int(_got.get(frame, 0)) != int(_expected.get(frame, 0)):
		_off.append(frame)
	if _tm != null:
		_mark(frame)
	if frame > 0 and frame % _every == 0:
		_write({"k": "fp", "f": frame, "v": _probe.api.read_state(_paths)})
		_file.flush()
		if _tm != null:
			_tm.flush()
	if mode == Mode.RECORD and _limit > 0 and frame >= _limit:
		finish("frames")
		_probe.call("_quit", 0)


## The very end of the frame `frame` (the probe's _process, last of all).
func late(frame: int) -> void:
	if mode == Mode.OFF or _ended:
		return
	var next := frame + 1
	if mode == Mode.PLAY:
		var items: Array = _queue.get(next, [])
		for item: Array in items:
			Input.parse_input_event(unpack(String(item[0]), String(item[1])))
		_expected[next] = items.size()
		_injected += items.size()
	else:
		_probe.call("apply_inputs_before", next)  # the bot's moves come in by the same door
		if not _stepped:
			_pace(next)
	_between = true


## Waits until the wall clock reaches the start of frame `next`.
func _pace(next: int) -> void:
	var due := _t0 + int(next * 1e6 / _fps)
	var now := Time.get_ticks_usec()
	while now < due:
		OS.delay_usec(mini(WAIT_SLICE_USEC, due - now))
		now = Time.get_ticks_usec()
	var frame_usec := int(1e6 / _fps)
	if now - due > frame_usec:
		# A hitch (a load, a shader): start the clock again from here rather than run the
		# missed frames back to back, which a person would feel as a burst of speed.
		_t0 += now - due
		_dropped += now - due
	var gap := now - _last
	_last = now
	if gap > SLOW_USEC:
		_slow += 1
	_max_gap = maxi(_max_gap, gap)


func _on_input(event: InputEvent) -> void:
	if mode == Mode.OFF or _ended:
		return
	var frame: int = _probe.call("next_frame")
	if mode == Mode.PLAY:
		_got[frame] = int(_got.get(frame, 0)) + 1
		_dispatched += 1
		return
	if not _between:
		_mid += 1
	_heard[frame] = int(_heard.get(frame, 0)) + 1
	var packed := pack(event)
	_write({"k": "ev", "f": frame, "c": packed[0], "p": packed[1], "t": event.as_text()})


## A watcher's event (Watchers.event), at the frame it carries.
func note(item: Dictionary) -> void:
	if mode != Mode.OFF and not _ended:
		_write({"k": "watch", "f": int(item.get("frame", 0)), "e": item})


func focus(focused: bool) -> void:
	if mode == Mode.RECORD and not _ended:
		_write({"k": "focus", "f": _probe.call("next_frame"), "in": focused})


## Writes the last lines and closes the tape (once).
func finish(why: String) -> void:
	if mode == Mode.OFF or _ended:
		return
	_ended = true
	var root := _probe.get_tree().root
	if root.window_input.is_connected(_on_input):
		root.window_input.disconnect(_on_input)
	if mode == Mode.RECORD:
		_write({"k": "end", "frames": _probe.frame, "real_s": (Time.get_ticks_usec() - _began) / 1e6,
			"slow": _slow, "max_ms": _max_gap / 1000.0, "mid": _mid, "dropped_ms": _dropped / 1000.0,
			"why": why})
	else:
		_write({"k": "play", "injected": _injected, "dispatched": _dispatched, "off": _off.slice(0, 50)})
	_file.close()
	if _tm != null:
		_tm.close()
		_tm = null


## One frame's telemetry line (ADR-0099).
func _mark(frame: int) -> void:
	var work := Performance.get_monitor(Performance.TIME_PROCESS) \
		+ Performance.get_monitor(Performance.TIME_PHYSICS_PROCESS)
	var state := JSON.stringify(RulesApi.jsonable(_probe.api.read_state(_paths)), "", true, true)
	var heard: Dictionary = _got if mode == Mode.PLAY else _heard
	_tm.store_string(JSON.stringify({"f": frame, "ms": snappedf(work * 1000.0, 0.01),
		"n": int(Performance.get_monitor(Performance.OBJECT_NODE_COUNT)),
		"h": "%08x" % (state.hash() & 0xffffffff), "i": int(heard.get(frame, 0))}) + "\n")


func _write(line: Dictionary) -> void:
	_file.store_string(JSON.stringify(RulesApi.jsonable(line), "", false, true) + "\n")


## [class, base64 of var_to_bytes of every stored property]: floats come back exactly.
static func pack(event: InputEvent) -> Array:
	var props := {}
	for property in event.get_property_list():
		var name := String(property["name"])
		if int(property["usage"]) & PROPERTY_USAGE_STORAGE and not (name in SKIP):
			props[name] = event.get(name)
	return [event.get_class(), Marshalls.raw_to_base64(var_to_bytes(props))]


static func unpack(cls: String, data: String) -> InputEvent:
	var event: InputEvent = ClassDB.instantiate(cls)
	var props: Dictionary = bytes_to_var(Marshalls.base64_to_raw(data))
	for name: String in props:
		event.set(name, props[name])
	return event
