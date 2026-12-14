extends Node
## Started instead of the game's main scene ("godot --path <game> res://addons/nightplay/boot.tscn").
## Puts the probe at /root/NightPlay, then opens the game's own main scene. Nothing in
## project.godot names the addon, so no autoload can be left behind to ship (ADR-0014).

const Probe := preload("res://addons/nightplay/probe.gd")


func _ready() -> void:
	var probe := Probe.new()
	probe.name = "NightPlay"
	get_tree().root.add_child.call_deferred(probe)
	var main := String(ProjectSettings.get_setting("application/run/main_scene", ""))
	get_tree().change_scene_to_file.call_deferred(main)
