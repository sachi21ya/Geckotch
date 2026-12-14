extends RefCounted
## What the probe does once, at its start and its end: read its arguments, load the
## game's glue, print the marks a replay passed (moved out of probe.gd, ADR-0064).


## "--key=value" arguments after "--", as a Dictionary ("--flag" gives "").
static func parse_args(raw: PackedStringArray) -> Dictionary:
	var out := {}
	for item in raw:
		if not item.begins_with("--"):
			continue
		var parts := item.substr(2).split("=", true, 1)
		out[parts[0]] = parts[1] if parts.size() > 1 else ""
	return out


## The glue's states.gd and rules.gd in `folder`: each gets setup(api) and is kept.
static func load_glue(folder: String, api: RefCounted) -> void:
	if folder == "":
		return
	for file_name in ["states.gd", "rules.gd"]:
		var path := folder.path_join(file_name)
		if not FileAccess.file_exists(path):
			continue
		var script: Variant = load(path)
		if not script is GDScript:
			push_error("NightPlay: cannot load " + path)
			continue
		var glue: Object = (script as GDScript).new()
		if glue.has_method("setup"):
			glue.call("setup", api)
		api.call("keep", glue)


## After release, what the watchers see goes to the console for the person playing.
static func report(seen: Array[Dictionary]) -> void:
	for item in seen:
		if String(item["kind"]) == "scene":
			continue
		var data: Dictionary = item["data"]
		print("NIGHTPLAY %s %s (frame %d, %s): %s" % [item["kind"], data.get("name", ""),
			item["frame"], item["scene"], data.get("message", "")])


## The marks a twin replay put in the changed functions and the play passed (ADR-0056).
static func print_hits() -> void:
	var hits := PackedStringArray()
	for key: StringName in Engine.get_meta_list():
		if String(key).begins_with("_np_hit_"):
			hits.append(String(key))
	print("[NightPlay] hits: " + " ".join(hits))
