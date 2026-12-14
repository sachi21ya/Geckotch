extends RefCounted
## The checkpoint file of the probe (ADR-0017): the game's state as its saver gives it,
## with the scene, the frame, the seed and the time scale. Both functions return
## {"result": ...} or {"error": [code, message]} for the probe to answer with.

const FORMAT := "nightplay/checkpoint@1"
const NO_SAVER := [1002, "the game registered no saver (np.saver)"]


static func save(api: RefCounted, frame: int, path: String) -> Dictionary:
	if not api.can_save():
		return {"error": NO_SAVER}
	var data := {
		"format": FORMAT,
		"scene": api.scene_name(),
		"frame": frame,
		"seed": api.seed_value,
		"time_scale": Engine.time_scale,
		"game": api.capture_game(),
	}
	var file := FileAccess.open(path, FileAccess.WRITE)
	if file == null:
		var why := error_string(FileAccess.get_open_error())
		return {"error": [1002, "cannot write %s (%s)" % [path, why]]}
	file.store_string(var_to_str(data))
	file.close()
	return {"result": {"scene": data["scene"], "frame": frame}}


static func restore(api: RefCounted, path: String) -> Dictionary:
	if not api.can_save():
		return {"error": NO_SAVER}
	if not FileAccess.file_exists(path):
		return {"error": [-32602, "no checkpoint at " + path]}
	var data: Variant = str_to_var(FileAccess.get_file_as_string(path))
	if not data is Dictionary or String(data.get("format", "")) != FORMAT:
		return {"error": [1002, "not a %s file: %s" % [FORMAT, path]]}
	Engine.time_scale = float(data.get("time_scale", 1.0))
	api.seed_value = int(data.get("seed", api.seed_value))
	var problem: Variant = api.restore_game(data.get("game"))
	if problem != null:
		return {"error": [1002, String(problem)]}
	return {"result": {"scene": api.scene_name(), "saved_scene": data.get("scene", "")}}
