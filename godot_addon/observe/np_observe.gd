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

const MAX_DEPTH := 6
const MAX_ITEMS := 200
const MAX_NODES := 3000

static var _seen := {}


## Prints `value` under `name`.
static func observe(name: String, value: Variant) -> void:
	var key := name.replace("\t", " ").replace("\n", " ")
	var count := int(_seen.get(key, 0)) + 1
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
	var out := {}
	if root == null:
		return out
	var stack: Array[Node] = [root]
	while not stack.is_empty() and out.size() < MAX_NODES:
		var node: Node = stack.pop_back()
		out[str(root.get_path_to(node))] = node_values(node)
		var children := node.get_children()
		children.reverse()
		for child in children:
			stack.append(child)
	return out


## What observe_tree prints for one node.
static func node_values(node: Node) -> Dictionary:
	var out := {"class": node.get_class()}
	if node is CanvasItem:
		out["visible"] = (node as CanvasItem).is_visible_in_tree()
	elif node is Node3D:
		out["visible"] = (node as Node3D).is_visible_in_tree()
	for prop in ["text", "position", "rotation", "scale", "size", "value", "frame", "animation", "disabled", "button_pressed"]:
		if prop in node:
			out[prop] = node.get(prop)
	var script := node.get_script() as Script
	if script != null:
		for info: Dictionary in script.get_script_property_list():
			var usage := int(info.get("usage", 0))
			if usage & PROPERTY_USAGE_SCRIPT_VARIABLE == 0:
				continue
			var prop_name := String(info["name"])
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
			var keys := dict.keys()
			keys.sort_custom(func(a: Variant, b: Variant) -> bool: return str(a) < str(b))
			for k: Variant in keys.slice(0, MAX_ITEMS):
				_emit(key + "/" + str(k), dict[k], depth + 1)
			if dict.size() > MAX_ITEMS:
				_line(key + "/<size>", dict.size())
		TYPE_ARRAY, TYPE_PACKED_BYTE_ARRAY, TYPE_PACKED_INT32_ARRAY, TYPE_PACKED_INT64_ARRAY, \
		TYPE_PACKED_FLOAT32_ARRAY, TYPE_PACKED_FLOAT64_ARRAY, TYPE_PACKED_STRING_ARRAY, \
		TYPE_PACKED_VECTOR2_ARRAY, TYPE_PACKED_VECTOR3_ARRAY, TYPE_PACKED_COLOR_ARRAY:
			var size: int = value.size()
			_line(key + "/<size>", size)
			for i in mini(size, MAX_ITEMS):
				_emit(key + "[" + str(i) + "]", value[i], depth + 1)
		TYPE_VECTOR2, TYPE_VECTOR2I:
			_emit(key + ".x", value.x, depth + 1)
			_emit(key + ".y", value.y, depth + 1)
		TYPE_VECTOR3, TYPE_VECTOR3I:
			_emit(key + ".x", value.x, depth + 1)
			_emit(key + ".y", value.y, depth + 1)
			_emit(key + ".z", value.z, depth + 1)
		TYPE_COLOR:
			_line(key, (value as Color).to_html())
		TYPE_FLOAT:
			_line(key, snappedf(value, 0.0001))
		TYPE_OBJECT:
			_line(key, _object(value))
		TYPE_NIL, TYPE_BOOL, TYPE_INT, TYPE_STRING, TYPE_STRING_NAME, TYPE_NODE_PATH:
			_line(key, value if typeof(value) in [TYPE_NIL, TYPE_BOOL, TYPE_INT] else str(value))
		_:
			_line(key, var_to_str(value))


## An object as a name that does not change from run to run (never its instance id).
static func _object(value: Variant) -> String:
	if not is_instance_valid(value):
		return "<freed>"
	var object: Object = value
	if object is Node:
		var node := object as Node
		return node.get_class() + ":" + (str(node.get_path()) if node.is_inside_tree() else str(node.name))
	if object is Resource and (object as Resource).resource_path != "":
		return object.get_class() + ":" + (object as Resource).resource_path
	return object.get_class()


static func _line(key: String, value: Variant) -> void:
	print("OBSERVE\t" + key + "\t" + JSON.stringify(value))
