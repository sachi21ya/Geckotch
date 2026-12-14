extends RefCounted
## The watchers that run inside the game after every frame (ADR-0016): scene changes,
## invariants, the stall watcher and, when frames are drawn, the screen watcher.

const STALL_EVERY := 15  # frames between state hashes
const SCREEN_EVERY := 30  # frames between screen samples
const SAMPLE := Vector2i(32, 18)

var _probe: Node
var _api: RefCounted
var _scene := ""
var _stall_frames := 0
var _stall_limit := 0
var _last_hash := 0
var _unchanged := 0
var _stall_reported := false
var _dark := 0.04
var _flat := 0.015
var _drawing := false


func _init(probe: Node, api: RefCounted) -> void:
	_probe = probe
	_api = api
	var fps := float(Engine.physics_ticks_per_second)
	_stall_limit = int(float(probe.args.get("np-stall", "30")) * fps)
	_dark = float(probe.args.get("np-dark", "0.04"))
	_flat = float(probe.args.get("np-flat", "0.015"))
	_drawing = DisplayServer.get_name() != "headless"


## No more screen samples: a person plays, and reading the screen back takes time (ADR-0064).
func stop_screens() -> void:
	_drawing = false


func after_frame(frame: int) -> Array[Dictionary]:
	var out: Array[Dictionary] = []
	var scene: String = _api.scene_name()
	if scene != _scene:
		out.append(event("scene", frame, scene, {"name": scene, "from": _scene}))
		_scene = scene
	for violation: Dictionary in _api.evaluate(frame):
		out.append(event("violation", frame, scene, violation))
	if frame % STALL_EVERY == 0:
		var stall := _check_stall(frame, scene)
		if not stall.is_empty():
			out.append(stall)
	if _drawing and frame % SCREEN_EVERY == 0:
		out.append_array(_check_screens(frame, scene))
	return out


func _check_stall(frame: int, scene: String) -> Dictionary:
	var keys: PackedStringArray = _api.progress_keys
	var active: Callable = _api.progress_active
	if keys.is_empty() or _stall_limit <= 0 or (active.is_valid() and not _api.yes(active.call())):
		_unchanged = 0
		_stall_reported = false
		return {}
	var values: Dictionary = _api.read_state(Array(keys))
	var digest := JSON.stringify(values).hash()
	if digest != _last_hash:
		_last_hash = digest
		_unchanged = 0
		_stall_reported = false
		return {}
	_unchanged += STALL_EVERY
	if _unchanged < _stall_limit or _stall_reported:
		return {}
	_stall_reported = true
	var seconds := float(_unchanged) / float(Engine.physics_ticks_per_second)
	return event("stall", frame, scene, {"name": "state_hash",
		"message": "%s unchanged for %.1f s" % [", ".join(keys), seconds], "values": values})


func _check_screens(frame: int, scene: String) -> Array[Dictionary]:
	var out: Array[Dictionary] = []
	for watched: Dictionary in _api.screens:
		if not _api.yes((watched["active"] as Callable).call()):
			watched["bad"] = false
			continue
		var images := _images((watched["image"] as Callable).call())
		var problem := ""
		var stats := {}
		for index in images.size():
			stats = _stats(images[index])
			if stats.is_empty():
				continue
			if float(stats["mean"]) < _dark:
				problem = "image %d is too dark (mean %.3f < %.3f)" % [index, stats["mean"], _dark]
				break
			if float(stats["spread"]) < _flat:
				problem = "image %d is flat (spread %.4f < %.4f)" % [index, stats["spread"], _flat]
				break
		if problem == "":
			watched["bad"] = false
		elif not watched["bad"]:
			watched["bad"] = true
			out.append(event("screen", frame, scene, {"name": watched["name"], "message": problem,
				"mean": stats.get("mean", 0.0), "spread": stats.get("spread", 0.0)}))
	return out


static func _images(value: Variant) -> Array[Image]:
	var out: Array[Image] = []
	var items: Array = value if value is Array else [value]
	for item: Variant in items:
		var image: Image = null
		if item is Image:
			image = item
		elif item is Texture2D:
			image = (item as Texture2D).get_image()
		elif item is Viewport:
			image = (item as Viewport).get_texture().get_image()
		if image != null and not image.is_empty():
			out.append(image)
	return out


## Mean luminance and its standard deviation, from 0 to 1, on a small copy.
static func _stats(source: Image) -> Dictionary:
	var image := source.duplicate() as Image
	if image.is_compressed():
		image.decompress()
	image.convert(Image.FORMAT_RGB8)
	image.resize(SAMPLE.x, SAMPLE.y, Image.INTERPOLATE_BILINEAR)
	var total := 0.0
	var squares := 0.0
	var count := float(SAMPLE.x * SAMPLE.y)
	for y in SAMPLE.y:
		for x in SAMPLE.x:
			var c := image.get_pixel(x, y)
			var luminance := 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b
			total += luminance
			squares += luminance * luminance
	var mean := total / count
	return {"mean": mean, "spread": sqrt(maxf(squares / count - mean * mean, 0.0))}


static func event(kind: String, frame: int, scene: String, data: Dictionary) -> Dictionary:
	return {"kind": kind, "frame": frame, "scene": scene, "data": data}
