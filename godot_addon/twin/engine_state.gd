extends RefCounted
## NightPlay twin: what the engine itself holds for every node (ADR-0027).
##
## The observer reads script variables and the texts on show. A game also breaks where no
## script variable changes: a material, a texture, a flag of a node, where a node is. So
## for every node in the tree this reads the properties the engine would store with a
## scene (PROPERTY_USAGE_STORAGE), and for 3D nodes where they are.
##
## Nearly every such property holds the default of its class, so only the others are
## written:
##   eng.<path>#<i>          the node is there; its class
##   eng.<path>#<i>.<prop>   a stored property that is not at its class default
##   eng.<path>#<i>.pos/rot/scl/vis   a 3D node's place, and whether a node is on show
##   tree.orphans            how many nodes exist outside the tree
##   file.<path>             a file under user://: its size and the md5 of its content
##                           (runs of digits in the path are one "#": a date, a counter)
## and, once per class and property, the default itself ("<Class>.<prop>" in `defaults`),
## so that the reader can put it back where a run did not write the key
## (core/twin/defaults.py). <path> is the node's path by names; a generated name ("@")
## is replaced by the class. <i> counts the nodes that share a path.
##
## What is read of a node depends on the node alone, never on what was read before: two
## versions of a game must be read the same way. What was read before only saves work:
## - a value that did not change is not turned into JSON again;
## - a node is asked for its list of properties again only when the engine says the list
##   changed (a mesh was set: there is a material slot per surface now);
## - most nodes of a scene never change (the walls of a school). A node that gave the same
##   values QUIET_AFTER times in a row is read with the full reads only. The observer asks
##   for a full read at fixed frames and at every mark, the same in both versions.
## Which nodes are there, under which names and parents, is looked at with every read;
## while that is as it was, the nodes keep their keys and only the others are read.

# Types that are not read: a transform says what pos/rot/scl say, the others are rare.
const SKIP_MASK := (1 << TYPE_TRANSFORM2D) | (1 << TYPE_TRANSFORM3D) | (1 << TYPE_BASIS) 		| (1 << TYPE_QUATERNION) | (1 << TYPE_AABB) | (1 << TYPE_PLANE) | (1 << TYPE_PROJECTION) 		| (1 << TYPE_RECT2) | (1 << TYPE_RECT2I) | (1 << TYPE_VECTOR4) | (1 << TYPE_VECTOR4I)
const FILE_SKIP_DIRS := ["logs", "shader_cache", "vulkan"]  # the engine's own
const FILE_MAX := 100
const FILE_MAX_BYTES := 1 << 20  # of a larger file only the size is read
const FILE_MAX_DEPTH := 3
const PLACE: Array[StringName] = [&"pos", &"rot", &"scl", &"vis"]  # read by code, not by name
const PLACE_DEFAULTS := [Vector3.ZERO, Vector3.ZERO, Vector3.ONE, true]
const QUIET_AFTER := 2

## One node, as last read.
class Seen:
	var path := ""  # by names
	var name := &""  # the node's own name and parent, as of that path
	var parent := 0
	var ordinal := -1  # among the nodes of the same path; -1: its keys must be made (again)
	var key := ""
	var cls := ""
	var names: Array[StringName] = []  # PLACE first (for a node that has a place), then the stored ones
	var class_defaults := {}  # name -> the default of the node's class (shared by the class)
	var place := 0  # how many of PLACE this node has: 4 (3D), 1 (2D: vis only) or 0
	var raws: Array = []  # the value of each name as the engine gave it (objects: their id)
	var plains: Array = []  # as JSON; null where the value is at its default
	var keys := PackedStringArray()  # key + "." + name; "" until the name is first written
	var stale := true  # the list of properties must be asked for (again)
	var quiet := 0  # reads in a row that found nothing changed
	var held_keys := PackedStringArray()  # what the trace holds of this node
	var held: Array = []

var usec_lists := 0  # time spent asking nodes for their property lists; never compared
var _seen := {}  # instance id -> Seen
var _order: Array[Seen] = []  # the nodes as last read, in order
var _order_ids := PackedInt64Array()
var _active := PackedInt32Array()  # of those, the places of the nodes that are not quiet
var _any_stale := false
var _orphans := -1
var _defaults := {}  # class -> {name -> the class default}
var _told := {}  # those already written to the trace
var _unset := RefCounted.new()  # no value read yet
var _files := {}  # key -> [size, md5], as the trace holds
var _digit_runs := RegEx.create_from_string("[0-9]+(?:[-_.][0-9]+)*")


## Reads `nodes` (parents before their children). What is new or different since the
## last read goes to `changed`, the keys that are no more to `gone`; defaults compared
## with for the first time go to `defaults`. `observer` turns a value into JSON (its
## `_plain`). `full`: read every node; otherwise the quiet ones are taken as last read.
func read(nodes: Array[Node], root: Node, observer: RefCounted, full: bool,
		changed: Dictionary, gone: Array, defaults: Dictionary) -> void:
	var first_gone := gone.size()
	if not full and _steady(nodes):
		var still := PackedInt32Array()
		for i in _active:
			var seen: Seen = _order[i]
			_poll(nodes[i], seen, observer, false, changed, gone, defaults)
			if seen.quiet < QUIET_AFTER:
				still.append(i)
		_active = still
	else:
		_read_all(nodes, root, observer, full, changed, gone, defaults)
	# A key that left one node and came to another (the first of two bullets is gone:
	# the second is #0 now) is still there.
	if gone.size() > first_gone:
		var left: Array = []
		for i in range(first_gone, gone.size()):
			if not changed.has(gone[i]):
				left.append(gone[i])
		gone.resize(first_gone)
		gone.append_array(left)
	var orphans := int(Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT))
	if orphans != _orphans:
		_orphans = orphans
		changed["tree.orphans"] = orphans
	# With every read, not only the full ones: a game saves when a round ends, and a run
	# may end before the next full read.
	_read_files(changed, gone)


## What the game keeps outside the tree: its files under user://.
func _read_files(changed: Dictionary, gone: Array) -> void:
	var found := {}  # key -> [[size, md5], ...]
	_walk_files("user://", "", 0, found)
	var now := {}
	for key: String in found:
		var items: Array = found[key]
		if items.size() == 1:
			now[key] = items[0]
		else:  # several files go by one key (a file per day): their sizes and contents together
			var size := 0
			var sums := PackedStringArray()
			for item: Array in items:
				size += int(item[0])
				sums.append(str(item[1]))
			now[key] = [size, ",".join(sums).md5_text()]
	for key: String in now:
		if not _files.has(key) or _files[key] != now[key]:
			changed[key] = now[key]
	for key: String in _files:
		if not now.has(key):
			gone.append(key)
	_files = now


func _walk_files(dir_path: String, rel: String, depth: int, found: Dictionary) -> int:
	var dir := DirAccess.open(dir_path)
	var count := 0
	if dir == null:
		return 0
	var names := dir.get_files()
	names.sort()
	for name in names:
		if count >= FILE_MAX:
			break
		count += 1
		var full := dir_path.path_join(name)
		var file := FileAccess.open(full, FileAccess.READ)
		if file == null:
			continue
		var size := file.get_length()
		file.close()
		# Read every time: a file written twice within a second has the same time and
		# may have the same size.
		var sum := FileAccess.get_md5(full) if size <= FILE_MAX_BYTES else ""
		var key := "file." + _digit_runs.sub(rel.path_join(name), "#", true)
		if not found.has(key):
			found[key] = []
		(found[key] as Array).append([size, sum])
	if depth < FILE_MAX_DEPTH:
		var dirs := dir.get_directories()
		dirs.sort()
		for name in dirs:
			if not FILE_SKIP_DIRS.has(name) and count < FILE_MAX:
				count += _walk_files(dir_path.path_join(name), rel.path_join(name), depth + 1, found)
	return count


## Whether the same nodes are there as at the last read, under the same names and parents.
func _steady(nodes: Array[Node]) -> bool:
	if _any_stale or nodes.size() != _order.size():
		return false
	for i in nodes.size():
		var node := nodes[i]
		var seen: Seen = _order[i]
		if node.get_instance_id() != _order_ids[i] or node.name != seen.name 				or node.get_parent().get_instance_id() != seen.parent:
			return false
	return true


func _read_all(nodes: Array[Node], root: Node, observer: RefCounted, full: bool,
		changed: Dictionary, gone: Array, defaults: Dictionary) -> void:
	_any_stale = false
	_order = []
	_order_ids = PackedInt64Array()
	_order_ids.resize(nodes.size())
	_active = PackedInt32Array()
	var ordinal := {}
	var alive := {}
	var repathed := {}  # nodes whose path is not the one they were last read under
	for at in nodes.size():
		var node := nodes[at]
		var id := node.get_instance_id()
		_order_ids[at] = id
		var parent := node.get_parent().get_instance_id()
		var seen: Seen = _seen.get(id)
		if seen == null:
			seen = Seen.new()
			seen.cls = node.get_class()
			if not _defaults.has(seen.cls):
				_defaults[seen.cls] = {}
			seen.class_defaults = _defaults[seen.cls]
			_seen[id] = seen
			node.property_list_changed.connect(_on_list_changed.bind(id))
		if seen.parent != parent or seen.name != node.name or repathed.has(parent):
			seen.parent = parent
			seen.name = node.name
			var path := _path(node, root)
			if path != seen.path:
				seen.path = path
				seen.ordinal = -1
				repathed[id] = true
		if seen.stale:
			_list(node, seen)
		var n := int(ordinal.get(seen.path, 0))
		ordinal[seen.path] = n + 1
		alive[id] = true
		var moved := n != seen.ordinal
		if moved:
			_drop(seen, gone)
			seen.ordinal = n
			seen.key = "eng.%s#%d" % [seen.path, n]
			seen.keys = PackedStringArray()
			seen.keys.resize(seen.names.size())
			changed[seen.key] = seen.cls
		if full or moved or seen.quiet < QUIET_AFTER:
			_poll(node, seen, observer, moved, changed, gone, defaults)
		_order.append(seen)
		if seen.quiet < QUIET_AFTER:
			_active.append(at)
	if _seen.size() > alive.size():
		for id: int in _seen.keys():
			if not alive.has(id):
				_drop(_seen[id], gone)
				_seen.erase(id)


## Reads one node and writes what differs from what the trace holds of it.
func _poll(node: Node, seen: Seen, observer: RefCounted, moved: bool,
		changed: Dictionary, gone: Array, defaults: Dictionary) -> void:
	var same := _read_node(node, seen, observer, defaults)
	if not same or moved:
		var old := {}
		for i in seen.held_keys.size():
			old[seen.held_keys[i]] = seen.held[i]
		seen.held_keys = PackedStringArray()
		seen.held = []
		for i in seen.names.size():
			var plain: Variant = seen.plains[i]
			if plain == null:
				continue
			var key := seen.keys[i]
			if key == "":
				key = "%s.%s" % [seen.key, seen.names[i]]
				seen.keys[i] = key
			seen.held_keys.append(key)
			seen.held.append(plain)
			if not old.has(key) or typeof(old[key]) != typeof(plain) or old[key] != plain:
				changed[key] = plain
			old.erase(key)
		gone.append_array(old.keys())
	seen.quiet = seen.quiet + 1 if same else 0


## The keys of a node leave the trace (it left, or it goes by other keys now).
func _drop(seen: Seen, gone: Array) -> void:
	if seen.key == "":
		return
	gone.append(seen.key)
	gone.append_array(seen.held_keys)
	seen.held_keys = PackedStringArray()
	seen.held = []


## Reads one node into `seen`. Whether every value was as last read.
func _read_node(node: Node, seen: Seen, observer: RefCounted, defaults: Dictionary) -> bool:
	var names := seen.names
	var same := true
	for i in names.size():
		var value: Variant
		if i >= seen.place:
			value = node.get(names[i])
		elif seen.place == 1:
			value = (node as CanvasItem).is_visible_in_tree()
		else:
			var spatial := node as Node3D
			match i:
				0: value = spatial.position
				1: value = spatial.rotation
				2: value = spatial.scale
				_: value = spatial.is_visible_in_tree()
		var kind := typeof(value)
		if kind == TYPE_OBJECT:
			# Never hold on to an object of the game: its id is enough to see it change.
			var object: Object = value
			value = object.get_instance_id() if is_instance_valid(object) else 0
			if typeof(seen.raws[i]) == TYPE_INT and value == seen.raws[i]:
				continue
			seen.raws[i] = value
			seen.plains[i] = _plain_or_null(seen.cls, names[i], object, null, observer, defaults)
		else:
			if kind == typeof(seen.raws[i]) and value == seen.raws[i]:
				continue
			if SKIP_MASK & (1 << kind):
				seen.raws[i] = value
				seen.plains[i] = null
				continue
			# A container is shared with the game: keep a copy, or a change made in place
			# would be compared with itself.
			seen.raws[i] = value.duplicate() if kind >= TYPE_DICTIONARY else value
			var default: Variant
			if i < seen.place:
				default = PLACE_DEFAULTS[i + 3] if seen.place == 1 else PLACE_DEFAULTS[i]
			else:
				default = seen.class_defaults.get(names[i], _unset)
				if typeof(default) == TYPE_OBJECT and default == _unset:
					default = ClassDB.class_get_property_default_value(seen.cls, names[i])
					seen.class_defaults[names[i]] = default
			if kind == typeof(default) and value == default:
				seen.plains[i] = null  # nearly always: the default is not written
			else:
				seen.plains[i] = _plain_or_null(seen.cls, names[i], value, default, observer, defaults)
		same = false
	return same


## The value as JSON; null when it is the default (then nothing is written).
func _plain_or_null(cls: String, name: StringName, value: Variant, default: Variant,
		observer: RefCounted, defaults: Dictionary) -> Variant:
	if typeof(value) == TYPE_OBJECT and not is_instance_valid(value):
		value = null
	if typeof(value) == typeof(default) and value == default:
		return null
	var id := "%s.%s" % [cls, name]
	if not _told.has(id):
		_told[id] = true
		defaults[id] = observer._plain(default, 2)
	var plain: Variant = observer._plain(value, 2)
	# null is "at its default" here; a value that reads as null is written as a word.
	return "<null>" if plain == null else plain


func _on_list_changed(id: int) -> void:
	var seen: Seen = _seen.get(id)
	if seen != null:
		seen.stale = true
		_any_stale = true


func _list(node: Node, seen: Seen) -> void:
	seen.stale = false
	seen.ordinal = -1  # the keys are made again
	seen.quiet = 0
	seen.names.clear()
	seen.place = 0
	if node is Node3D:
		seen.place = 4
		seen.names.assign(PLACE)
	elif node is CanvasItem:
		seen.place = 1
		seen.names.append(&"vis")
	var t0 := Time.get_ticks_usec()
	for info: Dictionary in node.get_property_list():
		var usage := int(info["usage"])
		if usage & PROPERTY_USAGE_STORAGE == 0 or usage & PROPERTY_USAGE_SCRIPT_VARIABLE != 0:
			continue
		var name := String(info["name"])
		if name != "script" and not name.begins_with("metadata/") and not name.contains("."):
			seen.names.append(StringName(name))
	usec_lists += Time.get_ticks_usec() - t0
	seen.raws = []
	seen.raws.resize(seen.names.size())
	seen.raws.fill(_unset)
	seen.plains = []
	seen.plains.resize(seen.names.size())


## The path by names, from the path its parent was last read under.
func _path(node: Node, root: Node) -> String:
	var name := String(node.name)
	var own := node.get_class() if name.contains("@") else name  # "@" marks a generated name
	var parent := node.get_parent()
	if parent == null or parent == root:
		return own
	var above: Seen = _seen.get(parent.get_instance_id())
	# A parent the observer does not read has no entry: its path is worked out.
	return "%s/%s" % [above.path if above != null else _path(parent, root), own]
