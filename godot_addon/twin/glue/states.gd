extends RefCounted
## NightPlay twin (ADR-0022): the glue the probe loads when a run is observed.
## It hands the probe's API to the game's own glue first (--np-twin-glue), then starts
## the observer, which writes the trace (--np-twin-trace). Nothing here knows a game.

const Observer := preload("../observer.gd")

var _kept: Array = []


func setup(np: RefCounted) -> void:
	# The engine's own generator is seeded from the clock at start: give it the run's
	# seed, so that a game calling randf() or randi() directly repeats itself too.
	seed(int(np.seed_value))
	var folder := String(np.args.get("np-twin-glue", ""))
	for file_name: String in ["states.gd", "rules.gd"]:
		var path := folder.path_join(file_name)
		if folder == "" or not FileAccess.file_exists(path):
			continue
		var script: Variant = load(path)
		if not script is GDScript:
			push_error("NightPlay twin: cannot load " + path)
			continue
		var glue: Object = (script as GDScript).new()
		if glue.has_method("setup"):
			glue.call("setup", np)
		_kept.append(glue)
	var trace := String(np.args.get("np-twin-trace", ""))
	if trace == "":
		return
	var observer := Observer.new()
	observer.attach(np, trace, maxi(1, int(np.args.get("np-twin-every", "15"))))
	_kept.append(observer)
