extends RefCounted
## Overlap checks for the space invariant (ADR-0016, item 4).
##
## Games without wall collision (one trial game moves people by its own maths) get static
## colliders built from their meshes, on a physics layer only NightPlay uses. The game's
## own bodies never see them: nothing collides with layer 20 unless it asks to.
##
## The colliders are the mesh surfaces (trimesh), so a person counts as inside a wall
## when the sphere meets a wall's face. A sphere wholly inside a wall thicker than
## twice the radius is not seen; a room built as one mesh is not a solid block.

const LAYER := 1 << 19  # physics layer 20
const META := "nightplay_colliders"


static func overlap(people: Array, radius: float) -> String:
	for i in people.size():
		for j in range(i + 1, people.size()):
			var a: Dictionary = people[i]
			var b: Dictionary = people[j]
			var distance := (a["pos"] as Vector3).distance_to(b["pos"] as Vector3)
			if distance < radius * 2.0:
				return "%s and %s overlap (%.2f m apart, at least %.2f m needed)" % [
					a["name"], b["name"], distance, radius * 2.0]
	return ""


static func inside_walls(root: Node3D, people: Array, radius: float, filter: Callable) -> String:
	if not root.has_meta(META):
		_build(root, filter)
		return ""  # the new bodies join the physics world on the next step
	var space_state := root.get_world_3d().direct_space_state
	var sphere := SphereShape3D.new()
	sphere.radius = radius
	var query := PhysicsShapeQueryParameters3D.new()
	query.shape = sphere
	query.collision_mask = LAYER
	query.collide_with_areas = false
	for person: Dictionary in people:
		var pos: Vector3 = person["pos"]
		query.transform = Transform3D(Basis(), pos + Vector3(0.0, 1.0, 0.0))
		var hits := space_state.intersect_shape(query, 1)
		if not hits.is_empty():
			var body: Object = hits[0]["collider"]
			var wall := String(body.get_meta("nightplay_mesh", "")) if body != null else ""
			return "%s is inside a wall (%s) at %s" % [person["name"], wall, pos]
	return ""


static func _build(root: Node3D, filter: Callable) -> void:
	root.set_meta(META, true)
	for node in root.find_children("*", "MeshInstance3D", true, false):
		var mesh_node := node as MeshInstance3D
		if mesh_node.mesh == null or not mesh_node.is_visible_in_tree():
			continue
		if filter.is_valid() and not (filter.call(mesh_node) is bool and filter.call(mesh_node)):
			continue
		var shape := mesh_node.mesh.create_trimesh_shape()
		if shape == null:
			continue
		# A person inside the wall meets its faces from behind.
		shape.backface_collision = true
		var body := StaticBody3D.new()
		body.name = "NightPlayCollider"
		body.collision_layer = LAYER
		body.collision_mask = 0
		body.set_meta("nightplay_mesh", String(mesh_node.name))
		var collision := CollisionShape3D.new()
		collision.shape = shape
		body.add_child(collision)
		mesh_node.add_child(body)
