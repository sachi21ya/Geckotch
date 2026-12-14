extends RefCounted
## Pointer input of the probe (G5b): "click:<target>" clicks where a target is now
## (ui.targets); "look:<dx>:<dy>" moves the mouse by that much, for mouse look.


static func send(name: String, api: RefCounted, viewport: Viewport) -> void:
	if name.begins_with("click:"):
		var at: Variant = api.target_position(name.substr(6))
		if at == null:
			return
		var move := InputEventMouseMotion.new()
		move.position = at
		move.global_position = at
		Input.parse_input_event(move)
		for pressed in [true, false]:
			var button := InputEventMouseButton.new()
			button.button_index = MOUSE_BUTTON_LEFT
			button.pressed = pressed
			button.position = at
			button.global_position = at
			Input.parse_input_event(button)
		return
	var parts := name.split(":")
	if parts.size() != 3:
		return
	var centre := Vector2(viewport.get_visible_rect().size) / 2.0
	var relative := Vector2(float(parts[1]), float(parts[2]))
	var motion := InputEventMouseMotion.new()
	motion.relative = relative
	motion.position = centre
	motion.global_position = centre
	Input.parse_input_event(motion)
	api.turn_view(relative.x, relative.y)
