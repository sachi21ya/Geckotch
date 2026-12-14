extends RefCounted
## Threaded loads land between frames (ADR-0048).
##
## With --fixed-fps, a frame is 1/60 s of game time however long it took, and the runner
## asks for the next one at once: a frame takes microseconds. A scene the game loads on a
## thread (a loading screen) takes milliseconds, so hundreds of frames go by: a game that
## gives up after a few seconds of game time gives up first, and the frame where the load
## lands depends on how fast the machine was. Before each frame, no scene of the project
## may still be loading on a thread: the load lands on the frame after the request.
## Asking about a scene nobody asked for answers "invalid", with no error.

const POLL_USEC := 300
const WAIT_MS := 10000  # a threaded load that takes longer is left to the game

var _scene_files := PackedStringArray()


func _init(enabled: bool) -> void:
	if enabled:
		_scene_files = list_scenes("res://")


## Waits until no scene of the project is loading on a thread, or `stop` says to give up.
func wait(stop: Callable) -> void:
	if _scene_files.is_empty():
		return
	var since := Time.get_ticks_msec()
	for path in _scene_files:
		while ResourceLoader.load_threaded_get_status(path) == ResourceLoader.THREAD_LOAD_IN_PROGRESS:
			if stop.call() or Time.get_ticks_msec() - since > WAIT_MS:
				return
			OS.delay_usec(POLL_USEC)


## Every scene file under dir_path, but the addon's own and Godot's caches.
static func list_scenes(dir_path: String) -> PackedStringArray:
	var found := PackedStringArray()
	var dir := DirAccess.open(dir_path)
	if dir == null:
		return found
	for name in dir.get_files():
		if name.ends_with(".tscn") or name.ends_with(".scn"):
			found.append(dir_path.path_join(name))
	for name in dir.get_directories():
		var sub := dir_path.path_join(name)
		if name.begins_with(".") or sub == "res://addons/nightplay":
			continue
		found.append_array(list_scenes(sub))
	return found
