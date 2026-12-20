extends RefCounted
## The sounds a run started (ADR-0096): for each AudioStreamPlayer, 2D and 3D, which
## streams it started and how many times, from the start of the run. The sound itself is
## not looked at: a stream is its resource_path; one made in code has none, and is its class,
## with the names of what it is made of when it holds other streams (a randomizer of
## recorded steps, as a trial game's Sfx node does). A player is its node path, a name Godot made up
## (@AudioStreamPlayer@123, a player made for one sound) without its number, so the players
## a game makes again for each sound are one, the same in every run.
##
## Godot says nothing when a sound starts, and a run holds the audio driver (ADR-0023), so
## no `finished` comes either. Every player that enters the tree is kept, and each frame
## (`poll`) the playback it has now is looked at: play() makes a new one each time, so a
## new one is one start, also of a sound started again while it plays. Two starts of one
## player within one frame count once.

static var current: RefCounted  # the probe's, for np.sounds()
static var _made_up: RegEx  # a name Godot gave: @Class@123

# Every declaration has its type written out: the sweep copies this file into the game, which
# may make any warning an error (ADR-0153).
var _players: Array = []  # the players seen; freed ones are dropped at the next poll
var _last: Dictionary = {}  # player instance id -> its playback's instance id
var _counts: Dictionary = {}  # player path -> {stream name -> starts}


func _init(tree: SceneTree) -> void:
	if tree.node_added.connect(_added) != OK:
		push_error("NightPlay: cannot follow the nodes added")
	var stack: Array[Node] = [tree.root]
	while not stack.is_empty():
		var node: Node = stack.pop_back()
		_added(node)
		stack.append_array(node.get_children())


func _added(node: Node) -> void:
	if node is AudioStreamPlayer or node is AudioStreamPlayer2D or node is AudioStreamPlayer3D:
		_players.append(node)


## Looks at every player once; called at the end of each frame.
func poll() -> void:
	var alive: Array = []
	for player: Variant in _players:
		if not is_instance_valid(player):
			continue
		alive.append(player)
		var node: Node = player
		if not node.is_inside_tree():
			continue
		var playing: bool = node.get("playing")
		if not playing:
			continue
		var playback: Object = node.call("get_stream_playback")
		if playback == null:
			continue
		var id: int = node.get_instance_id()
		var last: int = _last.get(id, 0)
		if last == playback.get_instance_id():
			continue
		_last[id] = playback.get_instance_id()
		var where: String = place(node)
		var streams: Dictionary = _counts.get(where, {})
		var name: String = stream_name(node.get("stream"))
		var starts: int = streams.get(name, 0)
		streams[name] = starts + 1
		_counts[where] = streams
	_players = alive


## Player path -> {stream name -> starts}, both in order.
func counts() -> Dictionary:
	var out: Dictionary = {}
	var places: Array = _counts.keys()
	places.sort()
	for where: String in places:
		var streams: Dictionary = _counts[where]
		var names: Array = streams.keys()
		names.sort()
		var one: Dictionary = {}
		for name: String in names:
			one[name] = streams[name]
		out[where] = one
	return out


## Starts again from nothing (the sweep, at each scene or script).
func clear() -> void:
	_counts.clear()


static func stream_name(stream: Variant) -> String:
	if stream == null:
		return "none"
	var object: Object = stream
	var resource: Resource = object as Resource
	if resource != null and resource.resource_path != "":
		return resource.resource_path
	var parts: Array[String] = []
	if object is AudioStreamRandomizer:
		var randomizer: AudioStreamRandomizer = object as AudioStreamRandomizer
		for i: int in randomizer.streams_count:
			parts.append(stream_name(randomizer.get_stream(i)))
	elif object is AudioStreamPlaylist:
		var playlist: AudioStreamPlaylist = object as AudioStreamPlaylist
		for i: int in playlist.stream_count:
			parts.append(stream_name(playlist.get_list_stream(i)))
	var name: String = object.get_class()
	if parts.is_empty():
		return name
	parts.sort()
	return "%s[%s]" % [name, ", ".join(parts)]


## A player's node path, with a made-up name's number left out.
static func place(node: Node) -> String:
	if _made_up == null:
		_made_up = RegEx.create_from_string("@([A-Za-z0-9_]+)@[0-9]+")
	return _made_up.sub(str(node.get_path()), "@$1", true)
