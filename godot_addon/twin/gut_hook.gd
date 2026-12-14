extends GutHookScript
## NightPlay twin: watches the game's own GUT tests with the observer (ADR-0022).
##
## Given to GUT as its pre-run hook. It first runs the hook the game configured itself
## (NIGHTPLAY_TWIN_PRE_RUN), then starts the observer and marks the start and the end
## of every test in the trace (NIGHTPLAY_TWIN_TRACE):
##   "> <script>::<test>"   and   "< pass" / "< fail" / "< pending"

const Observer := preload("observer.gd")

var _observer: Observer
var _script_name := ""
var _seed := 0


func run() -> void:
	var own := OS.get_environment("NIGHTPLAY_TWIN_PRE_RUN")
	if own != "" and FileAccess.file_exists(own):
		var hook: Variant = (load(own) as GDScript).new()
		if hook is GutHookScript:
			hook.gut = gut
			await hook.run()
			gut.set_meta("nightplay_twin_own_hook", hook)
	var trace := OS.get_environment("NIGHTPLAY_TWIN_TRACE")
	if trace == "":
		return
	_seed = int(OS.get_environment("NIGHTPLAY_TWIN_SEED"))
	seed(_seed)
	_observer = Observer.new()
	var every := int(OS.get_environment("NIGHTPLAY_TWIN_EVERY"))
	if not _observer.start(gut.get_tree(), trace, every if every > 0 else 15):
		return
	gut.start_script.connect(func(collected: Variant) -> void: _script_name = _name_of(collected))
	gut.start_test.connect(_on_start_test)
	gut.end_test.connect(_on_end_test)
	gut.end_run.connect(_observer.stop)
	gut.set_meta("nightplay_twin", self)  # GUT drops the hook after run(); stay alive


func _on_start_test(test_name: Variant) -> void:
	# Every test starts the engine's generator from the same place, whatever the tests
	# before it drew: one test that runs a frame more must not move the others' numbers.
	seed(hash("%s::%s" % [_script_name, test_name]) ^ _seed)
	_observer.mark("> %s::%s" % [_script_name, test_name])


func _on_end_test() -> void:
	var test: Variant = gut.get("_current_test")
	var status := "?"
	if test != null:
		status = "pending" if test.is_pending() else ("pass" if test.is_passing() else "fail")
		# What the asserts looked at: the text of each passing assert holds its operands,
		# so a value that moved inside a loose assert (assert_gt, assert_between) shows.
		# Few asserts are kept as they are; many become their number and a hash (the
		# observer does that), which tells that a value moved but not which.
		_observer.note("asserts", test.pass_texts)
	_observer.mark("< " + status)
	_observer.note("asserts", null)


static func _name_of(collected: Variant) -> String:
	if collected != null and collected.has_method("get_filename_and_inner"):
		return str(collected.get_filename_and_inner())
	return str(collected)
