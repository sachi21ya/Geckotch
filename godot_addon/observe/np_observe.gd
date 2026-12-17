extends RefCounted
## NightPlay's observe helper for tests that do not assert (ADR-0059). A test prints the
## values it looks at; NightPlay compares them with the same test's values on the game
## before the change, so no expected value is written anywhere.
##
##   const NP := preload("res://ai_tests/np_observe.gd")
##   NP.observe("player.health", player.health)
##   NP.observe_tree("level", get_tree().current_scene)   # every node under it, at once
##
## Each value is one line on stdout: OBSERVE <name> <JSON>. A dictionary, an array and a
## vector are written one line per item (name/key, name[i], name.x). A name used again
## gets "#2", "#3", ... Floats are rounded to 4 decimals. Nothing here knows a game.

## Every declaration has its type written out (ADR-0153): a game may make any
## GDScript warning an error (untyped or inferred declarations, unsafe access, ...), and this
## file is compiled under the game's settings.

const MAX_DEPTH: int = 6
const MAX_ITEMS: int = 200
const MAX_NODES: int = 3000
const PROPS: Array[String] = ["text", "position", "rotation", "scale", "size", "value", "frame",
		"animation", "disabled", "button_pressed"]

static var _seen: Dictionary = {}


## Prints `value` under `name`.
static func observe(name: String, value: Variant) -> void:
	var key: String = name.replace("\t", " ").replace("\n", " ")
	var count: int = _seen.get(key, 0)
	count += 1
	_seen[key] = count
	if count > 1:
		key += "#" + str(count)
	_emit(key, value, 0)


## Prints every node under `root` (itself included): its class, whether it shows, its
## text, where it is, and the values of its script's variables.
static func observe_tree(name: String, root: Node) -> void:
	observe(name, tree(root))


## The nodes under `root` as a dictionary: relative path -> what observe_tree prints.
static func tree(root: Node) -> Dictionary:
	var out: Dictionary = {}
	if root == null:
		return out
	var stack: Array[Node] = [root]
	while not stack.is_empty() and out.size() < MAX_NODES:
		var node: Node = stack.pop_back()
		out[str(root.get_path_to(node))] = node_values(node)
		var children: Array[Node] = node.get_children()
		children.reverse()
		stack.append_array(children)
	return out


## What observe_tree prints for one node.
static func node_values(node: Node) -> Dictionary:
	var out: Dictionary = {"class": node.get_class()}
	if node is CanvasItem:
		var item: CanvasItem = node as CanvasItem
		out["visible"] = item.is_visible_in_tree()
	elif node is Node3D:
		var spatial: Node3D = node as Node3D
		out["visible"] = spatial.is_visible_in_tree()
	for prop: String in PROPS:
		if prop in node:
			out[prop] = node.get(prop)
	var script: Script = node.get_script()
	if script != null:
		for info: Dictionary in script.get_script_property_list():
			var usage: int = info.get("usage", 0)
			if usage & PROPERTY_USAGE_SCRIPT_VARIABLE == 0:
				continue
			var prop_name: String = info["name"]
			out["var." + prop_name] = node.get(prop_name)
	return out


static func _emit(key: String, value: Variant, depth: int) -> void:
	if depth > MAX_DEPTH:
		_line(key, "<deep>")
		return
	match typeof(value):
		TYPE_DICTIONARY:
			var dict: Dictionary = value
			if dict.is_empty():
				_line(key, {})
			var keys: Array = dict.keys()
			keys.sort_custom(func(a: Variant, b: Variant) -> bool: return str(a) < str(b))
			for k: Variant in keys.slice(0, MAX_ITEMS):
				_emit(key + "/" + str(k), dict[k], depth + 1)
			if dict.size() > MAX_ITEMS:
				_line(key + "/<size>", dict.size())
		TYPE_ARRAY, TYPE_PACKED_BYTE_ARRAY, TYPE_PACKED_INT32_ARRAY, TYPE_PACKED_INT64_ARRAY, \
		TYPE_PACKED_FLOAT32_ARRAY, TYPE_PACKED_FLOAT64_ARRAY, TYPE_PACKED_STRING_ARRAY, \
		TYPE_PACKED_VECTOR2_ARRAY, TYPE_PACKED_VECTOR3_ARRAY, TYPE_PACKED_COLOR_ARRAY:
			var size: int = len(value)
			_line(key + "/<size>", size)
			for i: int in mini(size, MAX_ITEMS):
				_emit(key + "[" + str(i) + "]", value[i], depth + 1)
		TYPE_VECTOR2, TYPE_VECTOR2I:
			_emit(key + ".x", value[0], depth + 1)
			_emit(key + ".y", value[1], depth + 1)
		TYPE_VECTOR3, TYPE_VECTOR3I:
			_emit(key + ".x", value[0], depth + 1)
			_emit(key + ".y", value[1], depth + 1)
			_emit(key + ".z", value[2], depth + 1)
		TYPE_COLOR:
			var color: Color = value
			_line(key, color.to_html())
		TYPE_FLOAT:
			var number: float = value
			_line(key, snappedf(number, 0.0001))
		TYPE_OBJECT:
			_line(key, _object(value))
		TYPE_NIL, TYPE_BOOL, TYPE_INT:
			_line(key, value)
		TYPE_STRING, TYPE_STRING_NAME, TYPE_NODE_PATH:
			_line(key, str(value))
		_:
			_line(key, var_to_str(value))


## An object as a name that does not change from run to run (never its instance id).
static func _object(value: Variant) -> String:
	if not is_instance_valid(value):
		return "<freed>"
	var object: Object = value
	if object is Node:
		var node: Node = object as Node
		return node.get_class() + ":" + (str(node.get_path()) if node.is_inside_tree() else str(node.name))
	if object is Resource:
		var resource: Resource = object as Resource
		if resource.resource_path != "":
			return object.get_class() + ":" + resource.resource_path
	return object.get_class()


static func _line(key: String, value: Variant) -> void:
	print("OBSERVE\t" + key + "\t" + JSON.stringify(value))
