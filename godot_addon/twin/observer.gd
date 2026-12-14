extends RefCounted
## NightPlay twin observer (ADR-0022). Knows no game: it reads what the engine can
## list by itself and writes it down every few physics frames, so that two versions of
## a game, run with the same plan, can be compared line by line.
##
## What it reads:
##   ui.shows.<text>     each text a visible control shows (digits out), and how many
##   ui.n.<class>        how many visible controls of each class
##   tree.n.<script|class>   how many nodes of each kind
##   cam / vp.<i>            the current 3D camera, and what each SubViewport draws
##   state.<path>            states the game's glue registered (np.state), if any
##   sig                     every signal an autoload's script declares, as it fires
##   eng.* / tree.orphans    what the engine holds for each node (engine_state.gd), read
##                           with every ENGINE_EVERY-th sample and at every mark
##
## It writes one JSON line per sample: {"f", "scene", "set": {key: value}, "del": [key],
## "sig": [[frame, name, args]], "dflt": {"<Class>.<prop>": default}}; only keys whose
## value changed since the last sample.
## Nothing here may depend on object identity (instance ids, generated node names):
## those differ between two runs of different code even when the game behaves the same.

const SNAP := 0.001
const MAX_DEPTH := 4
const MAX_ITEMS := 40  # larger containers are written as {n, h}
const MAX_LIST := 12
const DIGEST_TAIL := 64  # of a long array, only the size and its last items are hashed
const MAX_NODES := 60000
const BIG_INT := 1 << 32
const MAX_TEXT_KEY := 160
const ENGINE_EVERY := 4  # the engine's state is read with every 4th regular sample,
const ENGINE_FULL_EVERY := 4  # and of those reads every 4th reads the quiet nodes too
const EngineState := preload("engine_state.gd")

var every := 15

var _tree: SceneTree
var _np: RefCounted = null
var _file: FileAccess
var _frame := 0  # physics frames that have run
var _begun := false
var _last := {}
var _signals: Array = []
var _autoloads: Array[Node] = []
var _usec := 0
var _samples := 0
var _notes := {}
var _kinds := {}  # script -> the name its objects go by
var _object_id := RegEx.create_from_string("#-?\\d+>")
var _digits := RegEx.create_from_string("\\d+")
var _ids := {}  # instance ids of the nodes in the tree, as of this sample
var _walked: Array[Node] = []  # the nodes of this sample
var _engine: RefCounted = null
var _engine_frame := -1
var _engine_reads := 0  # since the last mark


## Under NightPlay's probe: `np` is the rules API the glue gets.
func attach(np: RefCounted, path: String, sample_every := 15) -> void:
	_np = np
	if start(np.tree(), path, sample_every) and np.has_method("before_quit"):
		np.before_quit(finish)


func start(tree: SceneTree, path: String, sample_every := 15) -> bool:
	_tree = tree
	every = maxi(1, sample_every)
	if OS.get_environment("NIGHTPLAY_TWIN_ENGINE") != "off":
		_engine = EngineState.new()
	DirAccess.make_dir_recursive_absolute(path.get_base_dir())
	_file = FileAccess.open(path, FileAccess.WRITE)
	if _file == null:
		push_warning("NightPlay twin: cannot write " + path)
		return false
	for name in _autoload_names():
		var node := tree.root.get_node_or_null(NodePath(name))
		if node != null:
			_autoloads.append(node)
			_listen(node)
	tree.physics_frame.connect(_on_frame)
	return true


## A sample right now, with a label (a test's name, a step): {"mark": label, ...}.
func mark(label: String) -> void:
	_sample(label)


## A value of the caller's own, read with the next samples until it is cleared (null).
func note(key: String, value: Variant) -> void:
	if value == null:
		_notes.erase(key)
	else:
		_notes[key] = value


## The run ends here: one more sample, with a full read of the engine's state. What
## changed after the last regular sample is in the trace too.
func finish() -> void:
	if _file == null:
		return
	_engine_reads = 0
	_engine_frame = -1
	_sample("")
	stop()


func stop() -> void:
	if _file != null:
		_file.store_line(JSON.stringify({"end": _frame, "samples": _samples, "usec": _usec}))
		_file.close()
		_file = null


## A physics frame begins: `_frame` frames have run so far. Under the probe this comes
## just before its gate (the observer connects first), so the state after the last frame
## a runner asked for is written before the runner hears that the frames are done.
func _on_frame() -> void:
	if _begun:
		_frame += 1
	_begun = true
	if _frame % every == 0:
		_sample("")


func _sample(label: String) -> void:
	if _file == null:
		return
	var t0 := Time.get_ticks_usec()
	var now := {}
	_read(now)
	var changed := {}
	var gone := []
	for key: String in now:
		if not _last.has(key) or not _same(_last[key], now[key]):
			changed[key] = now[key]
	for key: String in _last:
		if not now.has(key):
			gone.append(key)
	_last = now
	var defaults := {}
	# At a mark too: a test's segment must hold what the engine held when it began and
	# ended, wherever the regular reads fall.
	if _engine != null and (label != "" or _engine_frame < 0 or _frame - _engine_frame >= every * ENGINE_EVERY):
		_engine_frame = _frame
		if label != "":
			_engine_reads = 0  # the full reads fall at the same frames of a test in both versions
		_engine.read(_walked, _tree.root, self, _engine_reads % ENGINE_FULL_EVERY == 0, changed, gone, defaults)
		_engine_reads += 1
	var line := {"f": _frame}
	if label != "":
		line["mark"] = label
		line["ms"] = Time.get_ticks_msec()  # never compared
	if not changed.is_empty():
		line["set"] = changed
	if not gone.is_empty():
		line["del"] = gone
	if not defaults.is_empty():
		line["dflt"] = defaults
	if not _signals.is_empty():
		line["sig"] = _signals
		_signals = []
	_samples += 1
	_usec += Time.get_ticks_usec() - t0
	line["us"] = _usec  # time spent observing so far; never compared
	if _engine != null:
		line["lus"] = _engine.usec_lists  # of that, asking nodes for their property lists
	_file.store_line(JSON.stringify(line))
	_file.flush()


static func _same(a: Variant, b: Variant) -> bool:
	return typeof(a) == typeof(b) and a == b


# --- what is read ---------------------------------------------------------------------

func _read(out: Dictionary) -> void:
	_walk(out)
	if _np != null:
		var states: Dictionary = _np.read_state(_np.state_paths())
		for path: String in states:
			_put("state." + path, states[path], 1, out)
		out["scene"] = _np.scene_name()
	out["paused"] = _tree.paused
	for key: String in _notes:
		out["note." + key] = _whole(_notes[key])
	var camera := _tree.root.get_camera_3d()
	if camera != null and camera.is_inside_tree():
		var at := camera.global_transform
		out["cam.pos"] = _plain(at.origin, 0)
		out["cam.rot"] = _plain(at.basis.get_euler(), 0)
		out["cam.fov"] = _num(camera.fov)


func _walk(out: Dictionary) -> void:
	# First every node, so that an int holding a node's id can be told from a number.
	var nodes: Array[Node] = []
	var stack: Array[Node] = [_tree.root]
	_ids.clear()
	while not stack.is_empty() and nodes.size() < MAX_NODES:
		var node: Node = stack.pop_back()
		var kids := node.get_children()
		kids.reverse()
		stack.append_array(kids)
		if node == _tree.root or _mine(node):
			continue
		if node is AudioStreamPlayer or node is AudioStreamPlayer2D or node is AudioStreamPlayer3D:
			continue  # freed when their sound ends, which is wall-clock time
		nodes.append(node)
		_ids[node.get_instance_id()] = true
	_walked = nodes
	var counts := {}
	var controls := {}
	var viewports := 0
	var worlds: Array = [_tree.root.find_world_3d()]
	for node in nodes:
		var kind := _kind(node)
		counts[kind] = int(counts.get(kind, 0)) + 1
		if node is Control:
			var control := node as Control
			if control.is_visible_in_tree():
				var cls := control.get_class()
				controls[cls] = int(controls.get(cls, 0)) + 1
				if "text" in control:
					var text := str(control.get("text"))
					if text != "":
						# One key per text on show (digits out: a clock is one text), so
						# that a text that flickers is noise by itself, not all of them.
						var shown := "ui.shows." + _text_key(text)
						out[shown] = int(out.get(shown, 0)) + 1
		elif node is SubViewport:
			var view := node as SubViewport
			var world := view.find_world_3d()
			if not worlds.has(world):
				worlds.append(world)
			# which world it draws, as "the n-th world met" (0: the main one), never an id
			out["vp.%d" % viewports] = [view.get_camera_3d() != null, worlds.find(world),
				view.size.x, view.size.y, view.render_target_update_mode]
			viewports += 1
	for kind: String in counts:
		out["tree.n." + kind] = counts[kind]
	for cls: String in controls:
		out["ui.n." + cls] = controls[cls]


func _text_key(text: String) -> String:
	var plain := _digits.sub(text.strip_edges().replace("\n", " "), "#", true)
	if plain.length() <= MAX_TEXT_KEY:
		return plain
	return "%s…%d" % [plain.left(MAX_TEXT_KEY), hash(plain) % 100000]


func _mine(node: Node) -> bool:
	return node.get_parent() == _tree.root and String(node.name) == "NightPlay"


func _kind(object: Object) -> String:
	var script: Variant = object.get_script()
	if script == null:
		return object.get_class()
	if not _kinds.has(script):
		var path: String = (script as Script).resource_path
		_kinds[script] = path.get_file().get_basename() if path != "" else object.get_class()
	return _kinds[script]


func _put(key: String, value: Variant, depth: int, out: Dictionary) -> void:
	match typeof(value):
		TYPE_DICTIONARY:
			var dict: Dictionary = value
			if depth >= MAX_DEPTH or dict.size() > MAX_ITEMS:
				out[key] = _digest(dict.size(), _plain(dict, depth))
			elif dict.is_empty():
				out[key] = {}
			else:
				for k: Variant in dict:
					_put(key + "." + str(k), dict[k], depth + 1, out)
		_:
			out[key] = _plain(value, depth)


## A note in full: a long list is hashed whole, not only its last items.
func _whole(value: Variant) -> Variant:
	if not value is Array:
		return _plain(value, 1)
	var items := []
	for item: Variant in value:
		# The engine prints an object as <Class#id>; the id is an identity, not a value.
		items.append(_object_id.sub(item, ">", true) if item is String else _plain(item, 2))
	if items.size() > MAX_LIST:
		return {"n": items.size(), "h": hash(JSON.stringify(items))}
	return items


static func _digest(size: int, plain: Variant) -> Dictionary:
	return {"n": size, "h": hash(JSON.stringify(plain))}


static func _num(value: float) -> Variant:
	if not is_finite(value):
		return str(value)
	var snapped := snappedf(value, SNAP)
	return 0.0 if snapped == 0.0 else snapped


## A value as JSON, with no object identity in it. Long arrays become {n, h}.
func _plain(value: Variant, depth: int) -> Variant:
	match typeof(value):
		TYPE_NIL, TYPE_BOOL, TYPE_STRING:
			return value
		TYPE_INT:
			# An int that names a node in the tree is an identity, not a number. (Asking
			# the engine about any int is not an option: it logs an error for most.)
			if _ids.has(value):
				return "<ref %s>" % _kind(instance_from_id(value))
			# Too large for a count or an amount: an object id of something outside the
			# tree, or a hash. Ids shift with any change that makes one object more.
			return value if absi(value) < BIG_INT else "<big>"
		TYPE_FLOAT:
			return _num(value)
		TYPE_STRING_NAME, TYPE_NODE_PATH:
			return String(value)
		TYPE_VECTOR2, TYPE_VECTOR2I:
			return [_num(value.x), _num(value.y)]
		TYPE_VECTOR3, TYPE_VECTOR3I:
			return [_num(value.x), _num(value.y), _num(value.z)]
		TYPE_COLOR:
			return [_num(value.r), _num(value.g), _num(value.b), _num(value.a)]
		TYPE_DICTIONARY:
			if depth >= MAX_DEPTH + 2:
				return {"n": (value as Dictionary).size()}
			var out := {}
			for key: Variant in value:
				out[str(key)] = _plain(value[key], depth + 1)
			return out
		TYPE_OBJECT:
			if not is_instance_valid(value):
				return null
			var object: Object = value
			if object is RandomNumberGenerator:
				return "<rng %s>" % str((object as RandomNumberGenerator).state)
			if object is Resource and (object as Resource).resource_path != "":
				return "<%s %s>" % [object.get_class(), (object as Resource).resource_path]
			return "<%s>" % _kind(object)
		TYPE_CALLABLE, TYPE_SIGNAL, TYPE_RID:
			return "<%s>" % type_string(typeof(value))
	if value is Array or typeof(value) >= TYPE_PACKED_BYTE_ARRAY:
		var size: int = value.size()
		if depth >= MAX_DEPTH + 2:
			return {"n": size}
		var items := []
		var first := maxi(0, size - DIGEST_TAIL)
		for i in range(first, size):
			items.append(_plain(value[i], depth + 1))
		if size > MAX_LIST:
			return _digest(size, items)
		return items
	return str(value)


# --- signals --------------------------------------------------------------------------

static func _autoload_names() -> PackedStringArray:
	var names := PackedStringArray()
	for info: Dictionary in ProjectSettings.get_property_list():
		var name := String(info["name"])
		if name.begins_with("autoload/"):
			names.append(name.substr(9))
	return names


func _listen(node: Node) -> void:
	var script: Variant = node.get_script()
	if not script is Script:
		return
	var owner := String(node.name)
	for info: Dictionary in (script as Script).get_script_signal_list():
		var name := owner + "." + String(info["name"])
		var sig := Signal(node, StringName(info["name"]))
		match (info["args"] as Array).size():
			0: sig.connect(func() -> void: _fired(name, []))
			1: sig.connect(func(a: Variant) -> void: _fired(name, [a]))
			2: sig.connect(func(a: Variant, b: Variant) -> void: _fired(name, [a, b]))
			3: sig.connect(func(a: Variant, b: Variant, c: Variant) -> void: _fired(name, [a, b, c]))
			4: sig.connect(func(a: Variant, b: Variant, c: Variant, d: Variant) -> void: _fired(name, [a, b, c, d]))
			5: sig.connect(func(a: Variant, b: Variant, c: Variant, d: Variant, e: Variant) -> void: _fired(name, [a, b, c, d, e]))


func _fired(name: String, args: Array) -> void:
	_signals.append([_frame, name, _plain(args, 1)])
