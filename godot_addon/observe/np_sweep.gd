extends SceneTree
## NightPlay's scene sweep (ADR-0095): every scene of the game opened on its own, and a node
## made of every script that is a node and needs no argument (a game built in code).
##
##   godot --path <game> --fixed-fps 60 --script res://nightplay/sweep/np_sweep.gd \
##         -- --np-sweep-list=<file, one res:// scene or script a line> --np-sweep-frames=30
##
## For each scene: NP_SWEEP_BEGIN, the scene put in the tree as the current scene, the
## frames run, its tree printed (np_observe.gd, under sweep|<scene>|tree), what is left
## of it freed, the errors the engine and its scripts gave meanwhile (a Logger, not the
## console: one line each, NP_SWEEP_ERROR), NP_SWEEP_END. A scene that cannot be opened
## says so, with why (NP_SWEEP_OPEN_FAILED: cannot load, cannot instantiate, not a node,
## needs arguments). A scene that ends the game leaves a begin with no end;
## NightPlay starts the scenes after it in a new Godot. Nothing here knows a game.

const NP := preload("np_observe.gd")
const Sounds := preload("np_sounds.gd")  # the add-on's sounds.gd (ADR-0096)
# Every declaration has its type written out: the game may make any warning an error
# (ADR-0153).
const LIST_ARG: String = "--np-sweep-list="
const FRAMES_ARG: String = "--np-sweep-frames="

var _audio_held: bool = false


class Errors:
	extends Logger
	var _mutex: Mutex = Mutex.new()
	var _lines: Array[String] = []

	func _log_error(_function: String, file: String, _line: int, code: String,
			rationale: String, _editor_notify: bool, error_type: int,
			_script_backtraces: Array[ScriptBacktrace]) -> void:
		if error_type == ERROR_TYPE_WARNING:
			return
		var text: String = rationale if rationale != "" else code
		_mutex.lock()
		_lines.append((file + ": " + text).replace("\n", " ").replace("\t", " "))
		_mutex.unlock()

	func take() -> Array[String]:
		_mutex.lock()
		var out: Array[String] = _lines.duplicate()
		_lines.clear()
		_mutex.unlock()
		return out

	func drop() -> void:
		_mutex.lock()
		_lines.clear()
		_mutex.unlock()


func _initialize() -> void:
	var scenes: Array[String] = []
	var frames: int = 30
	for arg: String in OS.get_cmdline_user_args():
		if arg.begins_with(LIST_ARG):
			var text: String = FileAccess.get_file_as_string(arg.substr(LIST_ARG.length()))
			for line: String in text.split("\n", false):
				if line.strip_edges() != "":
					scenes.append(line.strip_edges())
		elif arg.begins_with(FRAMES_ARG):
			frames = int(arg.substr(FRAMES_ARG.length()))
	var errors: Errors = Errors.new()
	OS.add_logger(errors)
	var kept: Array[Node] = root.get_children()  # the autoloads
	var sounds: RefCounted = Sounds.new(self)
	# The audio driver held, as the probe holds it (ADR-0023): a sound never ends on the
	# mixer's own clock, so what a scene does when one ends cannot differ from run to run.
	AudioServer.lock()
	_audio_held = true
	for scene: String in scenes:
		print("NP_SWEEP_BEGIN\t" + scene)
		errors.drop()  # what freeing the scene before gave is that scene's, already told
		var made: Variant = _make(scene)
		if made is String:
			_tell(errors, scene)
			print("NP_SWEEP_OPEN_FAILED\t%s\t%s" % [scene, made])
			print("NP_SWEEP_END\t" + scene)
			continue
		var node: Node = made
		sounds.call("clear")
		root.add_child(node)
		current_scene = node
		for _frame: int in frames:
			await physics_frame
			sounds.call("poll")  # what the frame before started
		# physics_frame comes just before the nodes' _physics_process: the last frame's runs
		# only after it, so wait for the frame's process too, and `frames` frames have run
		await process_frame
		sounds.call("poll")
		NP.observe("sweep|%s|now" % scene, current_scene.scene_file_path if current_scene != null else "")
		NP.observe_tree("sweep|%s|tree" % scene, current_scene)
		var counts: Dictionary = sounds.call("counts")
		for where: String in counts:
			# one value a player, so a changed sound shows both names (ADR-0096)
			print("OBSERVE" + char(9) + "sweep|%s|sounds/%s" % [scene, where] + char(9) + JSON.stringify(counts[where]))
		for child: Node in root.get_children():
			if not kept.has(child):
				child.queue_free()
		current_scene = null
		paused = false
		Engine.time_scale = 1.0
		await process_frame
		_tell(errors, scene)
		print("NP_SWEEP_END\t" + scene)
	quit(0)


## Lets go of the audio driver as the engine shuts down (it waits for the audio thread,
## which would wait for the driver), also when a scene quits the game itself.
func _finalize() -> void:
	if _audio_held:
		_audio_held = false
		AudioServer.unlock()


## A node of the scene or script at `item`, or why there is none.
func _make(item: String) -> Variant:
	if item.ends_with(".tscn"):
		var packed: PackedScene = load(item) as PackedScene
		if packed == null:
			return "cannot load"
		var instance: Node = packed.instantiate()
		if instance == null:
			return "cannot instantiate"
		return instance
	var script: Script = load(item) as Script
	if script == null:
		return "cannot load"
	if not script.can_instantiate():
		return "cannot instantiate"  # a parse error, or abstract
	if not ClassDB.is_parent_class(script.get_instance_base_type(), "Node"):
		return "not a node"
	for method: Dictionary in script.get_script_method_list():
		var args: Array = method["args"]
		var defaults: Array = method["default_args"]
		if method["name"] == "_init" and args.size() > defaults.size():
			return "needs arguments"
	var object: Object = script.call("new")
	if object is Node:
		if (object as Node).name == "":
			(object as Node).name = item.get_file().get_basename()  # not @Node@<id>: the same each run
		return object
	return "cannot instantiate"


func _tell(errors: Errors, scene: String) -> void:
	for line: String in errors.take():
		print("NP_SWEEP_ERROR\t%s\t%s" % [scene, line])
