extends RefCounted
## Entry tests (ADR-0086): once a tape has played up to frame N, NightPlay runs the observe
## tests written for that scene in the same game, from that state.
##
##   np.entry.start {dir, snapshot}  starts every test_*.gd in `dir` (a res:// folder), in
##                                   name order, without waiting; or, with snapshot, prints
##                                   the scene's tree (np_observe.gd's observe_tree) only.
##   np.entry.poll {}                {"done": bool, "ran": int}
##
## A test is a script with `func run(tree: SceneTree)`, which may await frames and put in
## input itself; it prints values with np_observe.gd (in `dir`). It passes when run returns
## anything but false. The runner advances the frames while the tests run, and reads their
## lines between NP_ENTRY_BEGIN and NP_ENTRY_END on stdout. A test that stops on a script
## error never prints its line, as an AI test that never says how it went.

const BEGIN := "NP_ENTRY_BEGIN"
const END := "NP_ENTRY_END"
const OBSERVER := "np_observe.gd"

static var _state := {"running": false, "done": false, "ran": 0}


static func install(api: RefCounted) -> void:
	api.command("np.entry.start", func(args: Dictionary) -> Variant:
		return _start(api, String(args.get("dir", "")), bool(args.get("snapshot", false))),
		"Runs the entry tests of a folder from the state the game is in (ADR-0086)")
	api.command("np.entry.poll", func(_args: Dictionary) -> Variant:
		return {"done": _state["done"], "ran": _state["ran"]},
		"Whether the entry tests are done")


static func _start(api: RefCounted, dir: String, snapshot: bool) -> Variant:
	if bool(_state["running"]):
		return "error: the entry tests were started already"
	var observer: Variant = load(dir.path_join(OBSERVER))
	if observer == null:
		return "error: no %s in %s" % [OBSERVER, dir]
	var files: Array[String] = []
	if not snapshot:
		for name in DirAccess.get_files_at(dir):
			if name.begins_with("test_") and name.ends_with(".gd"):
				files.append(dir.path_join(name))
		files.sort()
		if files.is_empty():
			return "error: no test_*.gd in " + dir
	_state = {"running": true, "done": false, "ran": 0}
	_run(api.tree(), files, observer if snapshot else null)  # not awaited: frames go on
	return {"tests": files.size()}


static func _run(tree: SceneTree, files: Array[String], snapshot: Variant) -> void:
	print(BEGIN)
	if snapshot != null:
		snapshot.observe_tree("scene", tree.current_scene)
	for path in files:
		var name := path.get_file().get_basename()
		var script: Variant = load(path)
		if not script is GDScript or not (script as GDScript).can_instantiate():
			print("FAIL %s: cannot load" % name)
			continue
		var test: Object = (script as GDScript).new()
		if not test.has_method("run"):
			print("FAIL %s: no run(tree)" % name)
			continue
		var passed: Variant = await test.run(tree)
		print(("FAIL %s" if passed is bool and not passed else "PASS %s") % name)
		_state["ran"] = int(_state["ran"]) + 1
	_print_sounds()
	print(END)
	_state["done"] = true


## The sounds started up to now, one value per player (ADR-0096), as np_observe.gd prints.
static func _print_sounds() -> void:
	var tracker: RefCounted = preload("res://addons/nightplay/sounds.gd").current
	if tracker == null:
		return
	var counts: Dictionary = tracker.call("counts")
	for where: String in counts:
		print("OBSERVE\tsounds/%s\t%s" % [where, JSON.stringify(counts[where])])
