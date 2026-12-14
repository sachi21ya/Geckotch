extends RefCounted
## What the game's glue (states.gd, rules.gd) calls as `np` (ADR-0016).
##
## Conditions return true when they hold. An invariant may instead return a String that
## says what is wrong. Times are in seconds of game time (frames / physics ticks).

const Space := preload("res://addons/nightplay/space.gd")
const SPACE_EVERY := 6  # frames between overlap checks
const MESSAGE_LIMIT := 300

var probe: Node
var args: Dictionary
var seed_value: int
var run_id: String
var progress_keys: PackedStringArray = []
var progress_active := Callable()
var screens: Array[Dictionary] = []

var _states := {}
var _commands := {}
var _scene_fn := Callable()
var _scene_loader := Callable()
var _seeder := Callable()
var _capture := Callable()
var _look := Callable()
var _targets := {}
var _restore := Callable()
var _keep: Array = []
var _rules: Array[Dictionary] = []
var _before_quit: Array[Callable] = []


func _init(owner: Node) -> void:
	probe = owner
	args = owner.args
	seed_value = int(args.get("np-seed", "0"))
	run_id = String(args.get("np-run", "run"))


func tree() -> SceneTree:
	return probe.get_tree()


func keep(glue: Object) -> void:
	_keep.append(glue)


## `run` is called once when the run ends, before the game quits: the last moment to
## write something down (the twin observer's last sample).
func before_quit(run: Callable) -> void:
	_before_quit.append(run)


func run_before_quit() -> void:
	for run in _before_quit:
		if run.is_valid():
			run.call()
	_before_quit.clear()


# --- what the game exposes ----------------------------------------------------------

func state(path: String, reader: Callable) -> void:
	_states[path] = reader


func command(name: String, run: Callable, description := "") -> void:
	_commands[name] = {"run": run, "description": description}


func scene(namer: Callable) -> void:
	_scene_fn = namer


func scene_loader(loader: Callable) -> void:
	_scene_loader = loader


func seeder(seed_fn: Callable) -> void:
	_seeder = seed_fn


## Somewhere to click that is not a button (G5b): `where` returns a Vector2 in the
## root viewport's canvas, an Array of them, or null when there is none now.
func target(name: String, where: Callable) -> void:
	_targets[name] = where


## Mouse look without a window: headless Godot cannot capture the mouse, so games that
## read motion only while captured never see it. `turn(dx, dy)` applies it instead.
func look_handler(turn: Callable) -> void:
	_look = turn


## Every place a click may go now: visible, enabled buttons, then the game's targets.
## [{name, x, y}] in window pixels, sorted by name (explore picks by index).
func targets() -> Array:
	var out := []
	var screen := tree().root.get_screen_transform()
	for node in tree().root.find_children("*", "BaseButton", true, false):
		var button := node as BaseButton
		if button.disabled or not button.is_visible_in_tree():
			continue
		var centre := button.get_global_transform_with_canvas() * (button.size / 2.0)
		var at := screen * centre
		var words: Variant = button.get("text")  # a TextureButton has none
		out.append({"name": String(tree().root.get_path_to(button)), "x": at.x, "y": at.y,
			"text": String(words) if words != null else ""})
	for name: String in _targets:
		var found: Variant = (_targets[name] as Callable).call()
		var points: Array = found if found is Array else ([found] if found is Vector2 else [])
		for index in points.size():
			var at: Vector2 = screen * (points[index] as Vector2)
			out.append({"name": "%s#%d" % [name, index], "x": at.x, "y": at.y})
	out.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return String(a["name"]) < String(b["name"]))
	return out


## The window position of `spec`: "#k" is the k-th target (wrapping), else a name.
func target_position(spec: String) -> Variant:
	var all := targets()
	if all.is_empty():
		return null
	if spec.begins_with("#"):
		var item: Dictionary = all[int(spec.substr(1)) % all.size()]
		return Vector2(item["x"], item["y"])
	for item: Dictionary in all:
		if String(item["name"]) == spec:
			return Vector2(item["x"], item["y"])
	return null


func turn_view(dx: float, dy: float) -> void:
	if _look.is_valid() and DisplayServer.get_name() == "headless":
		_look.call(dx, dy)


## Checkpoints (ADR-0017): `capture` returns the game's state as plain data;
## `restore(data)` puts it back and returns true, or a String saying what failed.
func saver(capture: Callable, restore: Callable) -> void:
	_capture = capture
	_restore = restore


## The state paths whose values must keep changing (the stall watcher).
func watch_progress(keys: PackedStringArray, active := Callable()) -> void:
	progress_keys = keys
	progress_active = active


## A screen the screen watcher samples while `active` holds. `image` returns an Image,
## a Texture2D, a Viewport, or an Array of them.
func screen(name: String, active: Callable, image: Callable) -> void:
	screens.append({"name": name, "active": active, "image": image, "bad": false})


# --- the four kinds of invariant, and the plain one -----------------------------------

func invariant(name: String, holds: Callable) -> void:
	_rules.append({"type": "state", "name": name, "holds": holds, "bad": false})


## Progress: once `start` holds, `done` must hold within `max_sec`.
func progress(name: String, done: Callable, max_sec: float, start := Callable()) -> void:
	_rules.append({"type": "progress", "name": name, "done": done, "max_sec": max_sec,
		"start": start, "since": -1, "bad": false})


## Outcome: the moment `when` starts to hold, `check` must hold.
func outcome(name: String, when: Callable, check: Callable) -> void:
	_rules.append({"type": "outcome", "name": name, "when": when, "check": check, "was": false})


## Schedule: after `trigger` starts to hold, `happened` must hold within `within_sec`.
func schedule(name: String, trigger: Callable, happened: Callable, within_sec: float) -> void:
	_rules.append({"type": "schedule", "name": name, "trigger": trigger, "happened": happened,
		"within_sec": within_sec, "was": false, "since": -1})


## Space: no two people closer than 2 * radius, and none inside a wall. `people` returns
## [{name, pos: Vector3}]; `walls` returns the Node3D whose meshes are the walls.
func space(name: String, people: Callable, radius: float, walls := Callable(), wall_filter := Callable()) -> void:
	_rules.append({"type": "space", "name": name, "people": people, "radius": radius,
		"walls": walls, "filter": wall_filter, "bad": false})


# --- used by the probe ------------------------------------------------------------------

func scene_name() -> String:
	if _scene_fn.is_valid():
		return String(_scene_fn.call())
	var current := tree().current_scene
	return current.scene_file_path if current != null else ""


func load_scene(name: String) -> Variant:
	if _scene_loader.is_valid():
		var result: Variant = _scene_loader.call(name)
		return null if result == null or yes(result) else "cannot load scene " + name
	return null if tree().change_scene_to_file(name) == OK else "cannot load scene " + name


func state_paths() -> Array:
	var out := _states.keys()
	out.sort()
	return out


func can_save() -> bool:
	return _capture.is_valid() and _restore.is_valid()


func capture_game() -> Variant:
	return _capture.call()


## null when the game took the state back, else what went wrong.
func restore_game(data: Variant) -> Variant:
	var result: Variant = _restore.call(data)
	if yes(result):
		return null
	return String(result) if result is String else "the game did not take the state back"


func read_state(paths: Array) -> Dictionary:
	var out := {}
	for path: Variant in paths:
		var key := String(path)
		if _states.has(key):
			var value: Variant = (_states[key] as Callable).call()
			if value != null:
				out[key] = jsonable(value)
	return out


func command_list() -> Array:
	var out := []
	for name: String in _commands:
		out.append({"name": name, "description": _commands[name]["description"]})
	return out


func run_command(name: String, command_args: Variant) -> Dictionary:
	if not _commands.has(name):
		return {"error": "unknown command " + name, "code": 1001}
	var result: Variant = (_commands[name]["run"] as Callable).call(command_args if command_args is Dictionary else {})
	if result is String and String(result).begins_with("error:"):
		return {"error": String(result).substr(6).strip_edges(), "code": 1002}
	return {"result": jsonable(result)}


func seed_rng(value: int) -> void:
	seed_value = value
	if _seeder.is_valid():
		_seeder.call(value)
	else:
		seed(value)


## Checks every rule but the space ones after a frame. Returns [{name, type, message}]
## for new violations.
func evaluate(frame: int) -> Array[Dictionary]:
	var fps := float(Engine.physics_ticks_per_second)
	var out: Array[Dictionary] = []
	for rule in _rules:
		var message := ""
		match String(rule["type"]):
			"state":
				message = _state_rule(rule)
			"progress":
				message = _progress_rule(rule, frame, fps)
			"outcome":
				message = _outcome_rule(rule)
			"schedule":
				message = _schedule_rule(rule, frame, fps)
		if message != "":
			out.append({"name": rule["name"], "type": rule["type"], "message": message.left(MESSAGE_LIMIT)})
	return out


## The space rules. Physics queries only see bodies from inside _physics_process, not
## from the frame gate (checked 2026-11-13), so the probe calls this from there.
func evaluate_space(frame: int) -> Array[Dictionary]:
	var out: Array[Dictionary] = []
	if frame % SPACE_EVERY != 0:
		return out
	for rule in _rules:
		if String(rule["type"]) != "space":
			continue
		var message := _space_rule(rule)
		if message != "":
			out.append({"name": rule["name"], "type": "space", "message": message.left(MESSAGE_LIMIT)})
	return out


func _state_rule(rule: Dictionary) -> String:
	var problem := _problem((rule["holds"] as Callable).call(), "the condition is false")
	return _once(rule, problem)


func _progress_rule(rule: Dictionary, frame: int, fps: float) -> String:
	var start: Callable = rule["start"]
	if (start.is_valid() and not yes(start.call())) or yes((rule["done"] as Callable).call()):
		rule["since"] = -1
		rule["bad"] = false
		return ""
	if int(rule["since"]) < 0:
		rule["since"] = frame
	var waited := float(frame - int(rule["since"])) / fps
	if waited > float(rule["max_sec"]) and not rule["bad"]:
		rule["bad"] = true
		return "not done %.1f s after it started (limit %.1f s)" % [waited, float(rule["max_sec"])]
	return ""


func _outcome_rule(rule: Dictionary) -> String:
	var now := yes((rule["when"] as Callable).call())
	var rising: bool = now and not bool(rule["was"])
	rule["was"] = now
	if not rising:
		return ""
	return _problem((rule["check"] as Callable).call(), "the outcome does not match")


func _schedule_rule(rule: Dictionary, frame: int, fps: float) -> String:
	var now := yes((rule["trigger"] as Callable).call())
	if now and not rule["was"]:
		rule["since"] = frame
	rule["was"] = now
	if int(rule["since"]) < 0:
		return ""
	if yes((rule["happened"] as Callable).call()):
		rule["since"] = -1
		return ""
	var waited := float(frame - int(rule["since"])) / fps
	if waited > float(rule["within_sec"]):
		rule["since"] = -1
		return "did not happen within %.1f s of its trigger" % float(rule["within_sec"])
	return ""


func _space_rule(rule: Dictionary) -> String:
	var people: Variant = (rule["people"] as Callable).call()
	if not people is Array:
		return ""
	var radius := float(rule["radius"])
	var problem := Space.overlap(people, radius)
	var walls: Callable = rule["walls"]
	if problem == "" and walls.is_valid():
		var root: Variant = walls.call()
		if root is Node3D:
			problem = Space.inside_walls(root, people, radius, rule["filter"])
	return _once(rule, problem)


func _once(rule: Dictionary, problem: String) -> String:
	if problem == "":
		rule["bad"] = false
		return ""
	if rule["bad"]:
		return ""
	rule["bad"] = true
	return problem


## True only for the bool true: a condition that returns a reason String does not hold.
static func yes(value: Variant) -> bool:
	return value is bool and value


static func _problem(result: Variant, fallback: String) -> String:
	if yes(result):
		return ""
	if result is String and String(result) != "":
		return String(result)
	return fallback


## Godot values as JSON: vectors become lists, objects their string form.
static func jsonable(value: Variant) -> Variant:
	match typeof(value):
		TYPE_NIL, TYPE_BOOL, TYPE_INT, TYPE_STRING:
			return value
		TYPE_FLOAT:
			return value if is_finite(value) else null
		TYPE_STRING_NAME, TYPE_NODE_PATH:
			return String(value)
		TYPE_VECTOR2, TYPE_VECTOR2I:
			return [value.x, value.y]
		TYPE_VECTOR3, TYPE_VECTOR3I:
			return [value.x, value.y, value.z]
		TYPE_DICTIONARY:
			var out := {}
			for key: Variant in value:
				out[String(key)] = jsonable(value[key])
			return out
		TYPE_ARRAY, TYPE_PACKED_STRING_ARRAY, TYPE_PACKED_INT32_ARRAY, TYPE_PACKED_FLOAT32_ARRAY, TYPE_PACKED_INT64_ARRAY, TYPE_PACKED_FLOAT64_ARRAY:
			var items := []
			for item: Variant in value:
				items.append(jsonable(item))
			return items
	return str(value)
