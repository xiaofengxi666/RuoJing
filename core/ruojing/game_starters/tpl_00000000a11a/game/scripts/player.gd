extends CharacterBody3D

const Relay := preload("res://scripts/relay.gd")

@export var walk_speed := 5.2
@export var sprint_speed := 8.0
@export var mouse_sensitivity := 0.0018
@export var magazine_size := 12
@export_range(30.0, 75.0, 1.0) var aim_fov := 54.0

var health := 100
var ammo := 12
var reserve_ammo := 48
var fire_cooldown := 0.0
var reloading := false
var gravity := 18.0
var game: Variant
var camera_pitch := 0.0
var aiming := false
var focused_relay: Relay
var sync_elapsed := 0.0

@onready var camera: Camera3D = $Camera3D
@onready var normal_fov := camera.fov

func _ready() -> void:
	game = get_parent()
	ammo = magazine_size

func _unhandled_input(event: InputEvent) -> void:
	if game.get("state") != "playing":
		return
	if event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		var sensitivity := mouse_sensitivity * camera.fov / normal_fov
		rotate_y(-event.relative.x * sensitivity)
		camera_pitch = clampf(camera_pitch - event.relative.y * sensitivity, -1.25, 1.25)
		camera.rotation.x = camera_pitch
	elif event is InputEventMouseButton and event.pressed:
		if event.button_index == MOUSE_BUTTON_LEFT:
			shoot()
	elif event.is_action_released("interact"):
		sync_elapsed = 0.0

func _physics_process(delta: float) -> void:
	if game.get("state") != "playing":
		velocity = Vector3.ZERO
		return
	fire_cooldown = maxf(fire_cooldown - delta, 0.0)
	if Input.is_action_just_pressed("reload"):
		reload()
	var holding_aim := Input.is_mouse_button_pressed(MOUSE_BUTTON_RIGHT)
	if holding_aim != aiming:
		aiming = holding_aim
		game.set_aiming(aiming)
	camera.fov = move_toward(camera.fov, aim_fov if aiming else normal_fov, 150.0 * delta)
	var input := Input.get_vector("move_left", "move_right", "move_forward", "move_back")
	var direction := (transform.basis * Vector3(input.x, 0, input.y)).normalized()
	var speed := sprint_speed if Input.is_action_pressed("sprint") else walk_speed
	velocity.x = direction.x * speed
	velocity.z = direction.z * speed
	if not is_on_floor():
		velocity.y -= gravity * delta
	elif Input.is_action_just_pressed("jump"):
		velocity.y = 5.5
	else:
		velocity.y = 0.0
	move_and_slide()
	update_interaction(delta)
	if Input.is_mouse_button_pressed(MOUSE_BUTTON_LEFT):
		shoot()

func cast_from_camera(distance: float, include_areas := false) -> Dictionary:
	var origin := camera.global_position
	var query := PhysicsRayQueryParameters3D.create(origin, origin - camera.global_basis.z * distance)
	query.exclude = [get_rid()]
	query.collide_with_areas = include_areas
	return get_world_3d().direct_space_state.intersect_ray(query)

func shoot() -> void:
	if game.get("state") != "playing" or reloading or fire_cooldown > 0.0:
		return
	if ammo <= 0:
		game.call("set_message", "弹匣已空 · 按 R 装填")
		return
	ammo -= 1
	fire_cooldown = 0.18
	game.call("update_hud")
	var hit := cast_from_camera(52.0, true)
	if hit:
		var target: Object = hit.get("collider")
		if target is Node and target.is_in_group("enemies"):
			target.call("take_damage", 1)
			game.call("register_hit")
		else:
			game.call("show_impact", hit.position)

func update_interaction(delta: float) -> void:
	var target := cast_from_camera(3.2).get("collider") as Node3D
	var holding := Input.is_action_pressed("interact")
	if target != focused_relay or not holding:
		sync_elapsed = 0.0
	focused_relay = target as Relay
	if focused_relay and not focused_relay.is_active:
		if holding:
			sync_elapsed += delta
		if sync_elapsed < focused_relay.sync_seconds:
			game.set_interaction_prompt("按住 E · 同步%s" % focused_relay.terminal_name,
				sync_elapsed / focused_relay.sync_seconds)
			return
		focused_relay.activate()
		sync_elapsed = 0.0
	elif target == game.extraction:
		game.try_extract(Input.is_action_just_pressed("interact"))
		return
	game.set_interaction_prompt("", 0.0)

func reset_controls() -> void:
	focused_relay = null
	sync_elapsed = 0.0
	aiming = false
	camera.fov = normal_fov
	game.set_aiming(false)
	game.set_interaction_prompt("", 0.0)

func reload() -> void:
	if reloading or ammo == magazine_size or reserve_ammo <= 0 or game.get("state") != "playing":
		return
	reloading = true
	game.call("set_message", "正在装填")
	await get_tree().create_timer(1.1).timeout
	if not is_inside_tree():
		return
	var amount := mini(magazine_size - ammo, reserve_ammo)
	ammo += amount
	reserve_ammo -= amount
	reloading = false
	game.call("update_hud")

func take_damage(amount: int) -> void:
	health = maxi(health - amount, 0)
	game.call("update_hud")
	if health == 0:
		game.call("fail_mission")
