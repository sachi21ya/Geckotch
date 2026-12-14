extends RefCounted
## The sounds a run started (ADR-0096): for each AudioStreamPlayer, 2D and 3D, which
## streams it started and how many times, from the start of the run. The sound itself is
## not looked at: a stream is its resource_path; one made in code has none, and is its class,
## with the names of what it is made of when it holds other streams (a randomizer of
## recorded steps, atobarai's Sfx). A player is its node path, a name Godot made up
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

var _players: Array = []  # the players seen; freed ones are dropped at the next poll
var _last: Dictionary = {}  # player instance id -> its playback's instance id
var _counts: Dictionary = {}  # player path -> {stream name -> starts}


func _init(tree: SceneTree) -> void:
	tree.node_added.connect(_added)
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
		if not node.is_inside_tree() or not bool(node.get("playing")):
			continue
		var playback: Object = node.call("get_stream_playback")
		if playback == null:
			continue
		var id := node.get_instance_id()
		if _last.get(id, 0) == playback.get_instance_id():
			continue
		_last[id] = playback.get_instance_id()
		var where := place(node)
		var streams: Dictionary = _counts.get(where, {})
		var name := stream_name(node.get("stream"))
		streams[name] = int(streams.get(name, 0)) + 1
		_counts[where] = streams
	_players = alive


## Player path -> {stream name -> starts}, both in order.
func counts() -> Dictionary:
	var out := {}
	var places := _counts.keys()
	places.sort()
	for where: String in places:
		var streams: Dictionary = _counts[where]
		var names := streams.keys()
		names.sort()
		var one := {}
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
	var resource := stream as Resource
	if resource != null and resource.resource_path != "":
		return resource.resource_path
	var parts: Array[String] = []
	if stream is AudioStreamRandomizer:
		var randomizer := stream as AudioStreamRandomizer
		for i in randomizer.streams_count:
			parts.append(stream_name(randomizer.get_stream(i)))
	elif stream is AudioStreamPlaylist:
		var playlist := stream as AudioStreamPlaylist
		for i in playlist.stream_count:
			parts.append(stream_name(playlist.get_list_stream(i)))
	var name := (stream as Object).get_class()
	if parts.is_empty():
		return name
	parts.sort()
	return "%s[%s]" % [name, ", ".join(parts)]


## A player's node path, with a made-up name's number left out.
static func place(node: Node) -> String:
	if _made_up == null:
		_made_up = RegEx.create_from_string("@([A-Za-z0-9_]+)@[0-9]+")
	return _made_up.sub(str(node.get_path()), "@$1", true)
