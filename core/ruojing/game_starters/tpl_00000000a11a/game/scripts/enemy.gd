extends CharacterBody3D

signal defeated

@export var health := 3
@export var move_speed := 2.6

var target: CharacterBody3D
var game: Variant
var attack_cooldown := 0.0
var gravity := 18.0

@onready var body_mesh: MeshInstance3D = $Body
@onready var core_mesh: MeshInstance3D = $Core

func _ready() -> void:
	var shell := StandardMaterial3D.new()
	shell.albedo_color = Color("#29323a")
	shell.metallic = 0.82
	shell.roughness = 0.28
	body_mesh.material_override = shell
	var core := StandardMaterial3D.new()
	core.albedo_color = Color("#ef654f")
	core.emission_enabled = true
	core.emission = Color("#d34b42")
	core.emission_energy_multiplier = 2.0
	core_mesh.material_override = core

func _physics_process(delta: float) -> void:
	if not is_instance_valid(target) or game.get("state") != "playing":
		return
	var offset := target.global_position - global_position
	offset.y = 0.0
	if offset.length() > 0.1:
		var direction := offset.normalized()
		velocity.x = direction.x * move_speed
		velocity.z = direction.z * move_speed
		look_at(global_position + direction, Vector3.UP)
	velocity.y -= gravity * delta
	move_and_slide()
	attack_cooldown = maxf(attack_cooldown - delta, 0.0)
	if global_position.distance_to(target.global_position) < 1.6 and attack_cooldown == 0.0:
		attack_cooldown = 1.1
		game.call("damage_player", 12)

func take_damage(amount: int) -> void:
	health -= amount
	if health <= 0:
		defeated.emit()
		queue_free()
