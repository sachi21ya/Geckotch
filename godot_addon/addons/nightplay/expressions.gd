extends RefCounted
## Scenario expressions (ADR-0058): what a coding agent writes in a scenario, run by the
## probe as two commands every game has, so that no glue of the game's own is needed.
##
##   np.eval  {expr}        runs a Godot expression now and gives its value back
##                          (a step's `do`, an until's `expr`)
##   np.watch {name, expr}  makes the expression the state "watch.<name>", read with every
##                          sample of the twin observer and by state.get
##
## An expression sees `root` (the tree's root), `scene` (the current scene), `tree`, the
## engine's singletons `Input`, `Engine`, `OS`, `ProjectSettings`, and `np` (NpHelper
## below); other calls go to the probe node (get_node("/root/...")). It cannot assign:
## set a value with `node.set("prop", value)`. Nothing here knows a game.

const NAMES: PackedStringArray = ["root", "scene", "tree", "np", "Input", "Engine", "OS", "ProjectSettings"]


## What an expression cannot say by itself: files, resources, calls with arguments.
class NpHelper extends RefCounted:  # not Helper: games have autoloads by that name
	const SCREEN_ITEMS := 8  # np.screen(): the items in view kept, at most
	const SCREEN_DEPTH := 5  # ... the levels of the tree looked at
	const SCREEN_COVER := 0.8  # ... a Control this much of the window wide and high

	var _tree: SceneTree

	func _init(tree: SceneTree) -> void:
		_tree = tree

	## The first node named `name` under the current scene (then the root), or null.
	func find(name: String) -> Node:
		var scene := _tree.current_scene
		var found: Node = scene.find_child(name, true, false) if scene != null else null
		return found if found != null else _tree.root.find_child(name, true, false)

	func group(name: String) -> Array:
		return _tree.get_nodes_in_group(name)

	func first(name: String) -> Node:
		return _tree.get_first_node_in_group(name)

	func call_on(object: Object, method: String, args := []) -> Variant:
		return object.callv(method, args) if object != null else null

	func exists(path: String) -> bool:
		return FileAccess.file_exists(path)

	## A file's text ("" when it is not there): a save file, a config.
	func read(path: String) -> String:
		return FileAccess.get_file_as_string(path) if FileAccess.file_exists(path) else ""

	func json(path: String) -> Variant:
		return JSON.parse_string(read(path))

	func cfg(path: String, section: String, key: String) -> Variant:
		var file := ConfigFile.new()
		return file.get_value(section, key) if file.load(path) == OK and file.has_section_key(section, key) else null

	func resource(path: String) -> Resource:
		return ResourceLoader.load(path)

	func press(action: String, strength := 1.0) -> void:
		Input.action_press(action, strength)

	func release(action: String) -> void:
		Input.action_release(action)

	## What every game has, for a play recorded with no glue of the game's own (PM 11/27).
	func scene_path() -> String:
		var scene := _tree.current_scene
		return scene.scene_file_path if scene != null else ""

	## The sounds started since the run began: player path -> {stream -> starts} (ADR-0096).
	func sounds() -> Dictionary:
		var tracker: RefCounted = preload("res://addons/nightplay/sounds.gd").current
		return tracker.call("counts") if tracker != null else {}

	## The camera in use: its place and turn, rounded to a millimetre and a milliradian so a
	## print says where the view is, not the float's last bits. [] when there is none.
	func camera() -> Array:
		var viewport := _tree.root.get_viewport()
		var c3 := viewport.get_camera_3d()
		if c3 != null:
			var p := c3.global_position
			var r := c3.global_rotation
			return [snappedf(p.x, 0.001), snappedf(p.y, 0.001), snappedf(p.z, 0.001),
				snappedf(r.x, 0.001), snappedf(r.y, 0.001), snappedf(r.z, 0.001)]
		var c2 := viewport.get_camera_2d()
		if c2 != null:
			var q := c2.get_screen_center_position()
			return [snappedf(q.x, 0.001), snappedf(q.y, 0.001), snappedf(c2.zoom.x, 0.001)]
		return []

	## The nodes of the current scene only: what sits beside it under the root (autoloads,
	## a test runner, NightPlay's own) differs between a game's folder and a copy (11/27:
	## 6 against 29 from the same commit), and is not the game's play.
	func node_count() -> int:
		var scene := _tree.current_scene
		return _count(scene) if scene != null else 0

	func _count(node: Node) -> int:
		var n := 1
		for child in node.get_children():
			n += _count(child)
		return n

	## The screen in view (PM 11/27): a game that builds its screens in code keeps one scene
	## path from the menu to the play. The shallowest visible CanvasLayers and the visible
	## Controls that cover most of the window, each as "name:script" (its class when it has
	## no script), at most SCREEN_ITEMS, the tree looked at down to SCREEN_DEPTH (it is read
	## every frame for the frames' telemetry). NightPlay's own and the add-ons' are left out;
	## a name Godot made up loses its number. No places and no texts: they waver.
	func screen() -> Array:
		var out: Array = []
		var view := _tree.root.get_visible_rect().size
		var level: Array[Node] = [_tree.root]
		for _depth in SCREEN_DEPTH:
			var next: Array[Node] = []
			for node: Node in level:
				for child in node.get_children():
					if _ours(child):
						continue
					next.append(child)
					if out.size() >= SCREEN_ITEMS:
						continue
					if child is CanvasLayer and (child as CanvasLayer).visible:
						out.append(_screen_label(child))
					elif child is Control and (child as Control).is_visible_in_tree():
						var size := (child as Control).get_global_rect().size
						if size.x >= view.x * SCREEN_COVER and size.y >= view.y * SCREEN_COVER:
							out.append(_screen_label(child))
			level = next
		return out

	func _ours(node: Node) -> bool:
		if node.get_parent() == _tree.root and node.name == "NightPlay":
			return true  # the probe
		var script := node.get_script() as Script
		return script != null and script.resource_path.begins_with("res://addons/")

	func _screen_label(node: Node) -> String:
		var name := String(node.name)
		if name.begins_with("@"):
			name = "@" + name.split("@")[1]  # @Control@123: Godot's own name, its number left out
		var script := node.get_script() as Script
		var kind := script.resource_path.get_file() if script != null and script.resource_path != "" else node.get_class()
		return name + ":" + kind


static func install(api: RefCounted) -> void:
	api.command("np.eval", func(args: Dictionary) -> Variant:
		return _eval(api, String(args.get("expr", ""))),
		"Runs a Godot expression (root, scene, tree, np) and returns its value")
	api.command("np.watch", func(args: Dictionary) -> Variant:
		return _watch(api, String(args.get("name", "")), String(args.get("expr", ""))),
		"Records a Godot expression as the state watch.<name>")


static func _eval(api: RefCounted, text: String) -> Variant:
	var expression := Expression.new()
	if expression.parse(text, NAMES) != OK:
		return "error: " + expression.get_error_text()
	var done := _execute(api, expression)
	return done["value"] if not done.has("error") else "error: " + String(done["error"])


static func _watch(api: RefCounted, name: String, text: String) -> Variant:
	if name == "":
		return "error: a watch needs a name"
	var expression := Expression.new()
	if expression.parse(text, NAMES) != OK:
		return "error: " + expression.get_error_text()
	# A value that cannot be read now (a node not there yet) is left out of the sample.
	api.state("watch." + name, func() -> Variant:
		var done := _execute(api, expression)
		return null if done.has("error") else done["value"])
	return null


static func _execute(api: RefCounted, expression: Expression) -> Dictionary:
	var tree: SceneTree = api.tree()
	var inputs := [tree.root, tree.current_scene, tree, NpHelper.new(tree), Input, Engine, OS, ProjectSettings]
	var value: Variant = expression.execute(inputs, api.probe, false)
	if expression.has_execute_failed():
		return {"error": expression.get_error_text()}
	if value is String and String(value).begins_with("error:"):
		value = " " + String(value)  # a game's own text is never taken for a failure
	return {"value": value}
