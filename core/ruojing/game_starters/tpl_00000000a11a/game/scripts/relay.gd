extends StaticBody3D

signal activated(relay: Node3D)

@export var terminal_name := "TERMINAL 01"
var is_active := false

@onready var terminal: MeshInstance3D = $Terminal

func _ready() -> void:
	var material := StandardMaterial3D.new()
	material.albedo_color = Color("#203c44")
	material.metallic = 0.72
	material.roughness = 0.35
	material.emission_enabled = true
	material.emission = Color("#24bfd0")
	terminal.material_override = material

func activate() -> bool:
	if is_active:
		return false
	is_active = true
	var material := terminal.material_override as StandardMaterial3D
	material.albedo_color = Color("#75c67b")
	material.emission = Color("#6ce28a")
	activated.emit(self)
	return true
