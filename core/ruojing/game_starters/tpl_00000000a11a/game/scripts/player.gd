extends CharacterBody3D

@export var walk_speed := 5.2
@export var sprint_speed := 8.0
@export var mouse_sensitivity := 0.0018
@export var magazine_size := 12

var health := 100
var ammo := 12
var reserve_ammo := 48
var fire_cooldown := 0.0
var reloading := false
var gravity := 18.0
var game: Variant
var camera_pitch := 0.0

@onready var camera: Camera3D = $Camera3D

func _ready() -> void:
	game = get_parent()
	ammo = magazine_size

func _unhandled_input(event: InputEvent) -> void:
	if game.get("state") != "playing":
		return
	if event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		rotate_y(-event.relative.x * mouse_sensitivity)
		camera_pitch = clampf(camera_pitch - event.relative.y * mouse_sensitivity, -1.25, 1.25)
		camera.rotation.x = camera_pitch
	elif event is InputEventMouseButton and event.pressed:
		if event.button_index == MOUSE_BUTTON_LEFT:
			shoot()
	elif event.is_action_pressed("interact"):
		interact()
	elif event.is_action_pressed("reload"):
		reload()

func _physics_process(delta: float) -> void:
	if game.get("state") != "playing":
		velocity = Vector3.ZERO
		return
	fire_cooldown = maxf(fire_cooldown - delta, 0.0)
	if Input.is_action_just_pressed("interact"):
		interact()
	if Input.is_action_just_pressed("reload"):
		reload()
	if Input.is_action_just_pressed("jump") and is_on_floor():
		velocity.y = 5.5
	var input := Input.get_vector("move_left", "move_right", "move_forward", "move_back")
	var direction := (transform.basis * Vector3(input.x, 0, input.y)).normalized()
	var speed := sprint_speed if Input.is_action_pressed("sprint") else walk_speed
	velocity.x = direction.x * speed
	velocity.z = direction.z * speed
	if not is_on_floor():
		velocity.y -= gravity * delta
	else:
		velocity.y = 0.0
	move_and_slide()
	if Input.is_mouse_button_pressed(MOUSE_BUTTON_LEFT):
		shoot()

func shoot() -> void:
	if game.get("state") != "playing" or reloading or fire_cooldown > 0.0:
		return
	if ammo <= 0:
		game.call("set_message", "弹匣已空 · 按 R 装填")
		return
	ammo -= 1
	fire_cooldown = 0.18
	game.call("update_hud")
	var origin := camera.global_position
	var finish := origin - camera.global_basis.z * 52.0
	var query := PhysicsRayQueryParameters3D.create(origin, finish)
	query.exclude = [self]
	query.collide_with_areas = true
	var hit := get_world_3d().direct_space_state.intersect_ray(query)
	if hit:
		var target: Object = hit.get("collider")
		if target is Node and target.is_in_group("enemies"):
			target.call("take_damage", 1)
			game.call("register_hit")
		else:
			game.call("show_impact", hit.get("position", finish))

func interact() -> void:
	if game.get("state") != "playing":
		return
	var origin := camera.global_position
	var finish := origin - camera.global_basis.z * 3.2
	var query := PhysicsRayQueryParameters3D.create(origin, finish)
	query.exclude = [self]
	var hit := get_world_3d().direct_space_state.intersect_ray(query)
	if hit:
		var target: Object = hit.get("collider")
		if target is Node and target.is_in_group("relays"):
			game.call("activate_relay", target)
		elif target is Node and target.is_in_group("extraction"):
			game.call("try_extract")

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
