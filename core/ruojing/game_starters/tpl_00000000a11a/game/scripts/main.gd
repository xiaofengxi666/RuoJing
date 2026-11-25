extends Node3D

const PLAYER_SCENE := preload("res://scenes/player.tscn")
const ENEMY_SCENE := preload("res://scenes/enemy.tscn")
const RELAY_SCENE := preload("res://scenes/relay.tscn")
const Relay := preload("res://scripts/relay.gd")
const GUIDANCE_DIRECTIONS: Array[String] = ["↑", "↗", "→", "↘", "↓", "↙", "←", "↖"]

@export var relay_positions: Array[Vector3] = [Vector3(0, 0, 7), Vector3(0, 0, -13), Vector3(0, 0, -32)]

var state := "title"
var player: Variant
var extraction: StaticBody3D
var relays: Array[Relay] = []
var active_relays := 0
var live_enemies := 0
var confirmed_kills := 0
var message_token := 0
var mission_started_at := 0

var hud: Control
var overlay: PanelContainer
var overlay_title: Label
var overlay_body: Label
var overlay_button: Button
var objective_label: Label
var guidance_label: Label
var health_label: Label
var ammo_label: Label
var message_label: Label
var hit_label: Label
var interaction_label: Label
var interaction_progress_bar: ProgressBar
var crosshair_label: Label

func _ready() -> void:
	build_environment()
	build_level()
	spawn_player()
	spawn_relays()
	build_hud()
	update_hud()
	show_overlay("雨港：静海撤离", "跟随方位提示找到终端，靠近并对准它，按住 E 直到同步完成。\n清除增援后，前往北侧信标撤离。\n\nWASD 移动　鼠标左键开火　右键瞄准　R 装填", "开始部署")
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE

func _unhandled_input(event: InputEvent) -> void:
	if event.is_action_pressed("ui_cancel"):
		if state == "playing":
			pause_mission()
		elif state == "paused":
			resume_mission()

func _process(_delta: float) -> void:
	if state == "playing":
		update_objective()

func build_environment() -> void:
	var world := WorldEnvironment.new()
	var environment := Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = Color("#101c27")
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color("#71818c")
	environment.ambient_light_energy = 0.62
	environment.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	environment.fog_enabled = true
	environment.fog_light_color = Color("#273944")
	environment.fog_density = 0.012
	world.environment = environment
	add_child(world)

	var moon := DirectionalLight3D.new()
	moon.rotation_degrees = Vector3(-48, -28, 0)
	moon.light_color = Color("#9db4c0")
	moon.light_energy = 0.8
	moon.shadow_enabled = true
	add_child(moon)
	add_rain()

func add_rain() -> void:
	var rain := GPUParticles3D.new()
	rain.amount = 520
	rain.lifetime = 1.0
	rain.position = Vector3(0, 10, -10)
	rain.visibility_aabb = AABB(Vector3(-25, -12, -48), Vector3(50, 28, 82))
	var process := ParticleProcessMaterial.new()
	process.direction = Vector3(0.03, -1, 0)
	process.initial_velocity_min = 17.0
	process.initial_velocity_max = 24.0
	process.gravity = Vector3(0, -8, 0)
	process.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
	process.emission_box_extents = Vector3(24, 12, 40)
	rain.process_material = process
	var streak := QuadMesh.new()
	streak.size = Vector2(0.018, 0.38)
	var material := StandardMaterial3D.new()
	material.albedo_color = Color(0.52, 0.77, 0.85, 0.65)
	material.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	streak.material = material
	rain.draw_pass_1 = streak
	add_child(rain)

func build_level() -> void:
	add_box("Wet dock", Vector3(0, -0.55, -11), Vector3(42, 1, 82), Color("#26363b"), true, 0.22)
	add_box("West quay", Vector3(-20.7, 0.3, -11), Vector3(1, 1.6, 82), Color("#38464a"))
	add_box("East quay", Vector3(20.7, 0.3, -11), Vector3(1, 1.6, 82), Color("#38464a"))
	add_box("North barrier", Vector3(0, 0.6, -52), Vector3(42, 2.2, 1), Color("#35454a"))

	var container_data := [
		[Vector3(-7.0, 1.25, 8.0), Vector3(5.0, 2.5, 7.0), Color("#496a72")],
		[Vector3(8.0, 1.25, 3.0), Vector3(5.0, 2.5, 8.0), Color("#9b5c45")],
		[Vector3(-9.0, 1.6, -7.0), Vector3(6.5, 3.2, 8.0), Color("#526c62")],
		[Vector3(8.0, 1.25, -12.0), Vector3(5.0, 2.5, 8.0), Color("#64727b")],
		[Vector3(-7.5, 1.25, -23.5), Vector3(5.0, 2.5, 7.0), Color("#98654c")],
		[Vector3(8.5, 1.6, -30.0), Vector3(6.0, 3.2, 9.0), Color("#496a72")],
		[Vector3(-12.0, 1.25, -39.0), Vector3(5.0, 2.5, 8.0), Color("#526c62")],
		[Vector3(11.0, 1.25, -42.0), Vector3(5.0, 2.5, 7.0), Color("#9b5c45")]
	]
	for data in container_data:
		add_box("Cargo stack", data[0], data[1], data[2])
		add_container_ribs(data[0], data[1])

	add_crane(Vector3(-14, 0, -2), Color("#c16b44"))
	add_crane(Vector3(14, 0, -28), Color("#b77b4b"))
	build_extraction()

func add_box(label: String, center: Vector3, size: Vector3, tint: Color, solid := true, roughness := 0.58) -> MeshInstance3D:
	var root: Node3D
	if solid:
		var body := StaticBody3D.new()
		body.name = label
		body.position = center
		add_child(body)
		var collision := CollisionShape3D.new()
		var shape := BoxShape3D.new()
		shape.size = size
		collision.shape = shape
		body.add_child(collision)
		root = body
	else:
		var visual := Node3D.new()
		visual.position = center
		add_child(visual)
		root = visual
	var mesh_instance := MeshInstance3D.new()
	var mesh := BoxMesh.new()
	mesh.size = size
	mesh_instance.mesh = mesh
	var material := StandardMaterial3D.new()
	material.albedo_color = tint
	material.metallic = 0.42
	material.roughness = roughness
	mesh_instance.material_override = material
	root.add_child(mesh_instance)
	return mesh_instance

func add_container_ribs(center: Vector3, size: Vector3) -> void:
	for side in [-1.0, 1.0]:
		for index in range(1, 7):
			var z_offset := -size.z * 0.5 + size.z * float(index) / 7.0
			add_box("Container rib", center + Vector3(side * (size.x * 0.5 + 0.035), 0, z_offset),
				Vector3(0.08, size.y * 0.88, 0.07), Color("#aec0b9"), false)

func add_crane(origin: Vector3, tint: Color) -> void:
	add_box("Crane post", origin + Vector3(-2.7, 5.3, 0), Vector3(0.42, 10.6, 0.42), tint, false)
	add_box("Crane post", origin + Vector3(2.7, 5.3, 0), Vector3(0.42, 10.6, 0.42), tint, false)
	add_box("Crane beam", origin + Vector3(0, 10.4, 0), Vector3(6.2, 0.42, 0.55), tint, false)
	add_box("Crane brace", origin + Vector3(0, 6.0, 0), Vector3(0.25, 8.4, 0.25), tint, false)

func spawn_player() -> void:
	player = PLAYER_SCENE.instantiate()
	player.position = Vector3(0, 0, 19)
	add_child(player)

func spawn_relays() -> void:
	for index in range(relay_positions.size()):
		var relay := RELAY_SCENE.instantiate() as Relay
		relay.position = relay_positions[index]
		relay.terminal_name = "终端 %02d" % (index + 1)
		relay.add_to_group("relays")
		relay.activated.connect(_on_relay_activated)
		add_child(relay)
		relays.append(relay)
		add_relay_light(relay.position)

func add_relay_light(at: Vector3) -> void:
	var light := OmniLight3D.new()
	light.position = at + Vector3(0, 3.5, 0)
	light.light_color = Color("#32c7d4")
	light.light_energy = 1.8
	light.omni_range = 8.0
	add_child(light)

func build_extraction() -> void:
	extraction = StaticBody3D.new()
	extraction.name = "ExtractionBeacon"
	extraction.position = Vector3(0, 0, -47)
	extraction.add_to_group("extraction")
	add_child(extraction)
	var shape := CollisionShape3D.new()
	var box := BoxShape3D.new()
	box.size = Vector3(1.8, 3.0, 1.2)
	shape.shape = box
	shape.position.y = 1.5
	extraction.add_child(shape)
	var beacon := MeshInstance3D.new()
	var mesh := CylinderMesh.new()
	mesh.top_radius = 0.45
	mesh.bottom_radius = 0.7
	mesh.height = 2.5
	beacon.mesh = mesh
	beacon.position.y = 1.25
	var material := StandardMaterial3D.new()
	material.albedo_color = Color("#45baa1")
	material.emission_enabled = true
	material.emission = Color("#43d8b6")
	material.emission_energy_multiplier = 2.2
	beacon.material_override = material
	extraction.add_child(beacon)
	var sign_mesh := MeshInstance3D.new()
	var sign := BoxMesh.new()
	sign.size = Vector3(2.8, 0.18, 0.25)
	sign_mesh.mesh = sign
	sign_mesh.position = Vector3(0, 2.8, 0)
	sign_mesh.material_override = material
	extraction.add_child(sign_mesh)

func build_hud() -> void:
	var layer := CanvasLayer.new()
	add_child(layer)
	hud = Control.new()
	hud.mouse_filter = Control.MOUSE_FILTER_IGNORE
	layer.add_child(hud)
	hud.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)

	var sector := make_label("DOCK 04   /   NIGHT SHIFT", 17, Color("#9dc3c5"))
	sector.position = Vector2(32, 24)
	hud.add_child(sector)
	guidance_label = make_label("", 17, Color("#8be0d4"))
	guidance_label.anchor_left = 0.5
	guidance_label.anchor_right = 0.5
	guidance_label.offset_left = -180
	guidance_label.offset_right = 180
	guidance_label.offset_top = 24
	guidance_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	hud.add_child(guidance_label)
	objective_label = make_label("", 18, Color("#e3f2eb"))
	objective_label.position = Vector2(32, 55)
	hud.add_child(objective_label)
	health_label = make_label("生命 100", 18, Color("#e3f2eb"))
	health_label.anchor_left = 1.0
	health_label.anchor_right = 1.0
	health_label.offset_left = -210
	health_label.offset_right = -32
	health_label.offset_top = 25
	hud.add_child(health_label)
	ammo_label = make_label("弹药 12 / 48", 18, Color("#e3f2eb"))
	ammo_label.anchor_left = 1.0
	ammo_label.anchor_right = 1.0
	ammo_label.offset_left = -210
	ammo_label.offset_right = -32
	ammo_label.offset_top = 54
	hud.add_child(ammo_label)

	var interaction_box := VBoxContainer.new()
	hud.add_child(interaction_box)
	interaction_box.mouse_filter = Control.MOUSE_FILTER_IGNORE
	interaction_box.set_anchors_and_offsets_preset(Control.PRESET_CENTER)
	interaction_box.offset_left = -110
	interaction_box.offset_right = 110
	interaction_box.offset_top = 28
	interaction_label = make_label("", 16, Color("#8be0d4"))
	interaction_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	interaction_box.add_child(interaction_label)
	interaction_progress_bar = ProgressBar.new()
	interaction_progress_bar.custom_minimum_size.y = 7
	interaction_progress_bar.max_value = 1.0
	interaction_progress_bar.step = 0.0
	interaction_progress_bar.show_percentage = false
	interaction_box.add_child(interaction_progress_bar)
	message_label = make_label("", 16, Color("#8be0d4"))
	hud.add_child(message_label)
	message_label.set_anchors_and_offsets_preset(Control.PRESET_CENTER_BOTTOM)
	message_label.offset_left = -210
	message_label.offset_right = 210
	message_label.offset_top = -92
	message_label.offset_bottom = -64
	message_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	var center := CenterContainer.new()
	hud.add_child(center)
	center.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	center.mouse_filter = Control.MOUSE_FILTER_IGNORE
	crosshair_label = make_label("+", 28, Color("#e0f1df"))
	center.add_child(crosshair_label)
	hit_label = make_label("×", 24, Color("#f6d78d"))
	hit_label.hide()
	center.add_child(hit_label)
	overlay = PanelContainer.new()
	overlay.custom_minimum_size = Vector2(500, 280)
	var style := StyleBoxFlat.new()
	style.bg_color = Color(0.035, 0.065, 0.086, 0.96)
	style.border_color = Color("#496a70")
	style.set_border_width_all(1)
	style.set_corner_radius_all(4)
	style.content_margin_left = 28
	style.content_margin_right = 28
	style.content_margin_top = 24
	style.content_margin_bottom = 24
	overlay.add_theme_stylebox_override("panel", style)
	center.add_child(overlay)
	var stack := VBoxContainer.new()
	stack.add_theme_constant_override("separation", 16)
	overlay.add_child(stack)
	overlay_title = make_label("HARBOR SIGNAL", 28, Color("#e7f1e9"))
	stack.add_child(overlay_title)
	overlay_body = make_label("", 16, Color("#b7c8c5"))
	overlay_body.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	overlay_body.custom_minimum_size = Vector2(440, 110)
	stack.add_child(overlay_body)
	overlay_button = Button.new()
	overlay_button.text = "开始部署"
	overlay_button.custom_minimum_size = Vector2(0, 48)
	overlay_button.pressed.connect(_on_overlay_action)
	stack.add_child(overlay_button)

func make_label(text: String, size: int, tint: Color) -> Label:
	var label := Label.new()
	label.text = text
	label.add_theme_font_size_override("font_size", size)
	label.add_theme_color_override("font_color", tint)
	return label

func show_overlay(title: String, description: String, action: String) -> void:
	player.reset_controls()
	guidance_label.hide()
	overlay_title.text = title
	overlay_body.text = description
	overlay_button.text = action
	overlay.visible = true
	overlay_button.grab_focus()

func start_mission() -> void:
	state = "playing"
	mission_started_at = Time.get_ticks_msec()
	overlay.visible = false
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
	update_objective()

func pause_mission() -> void:
	state = "paused"
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
	show_overlay("行动暂停", "\n终端 %d / %d   ·   确认击毁 %d\n\n按 Esc 或点击按钮继续。" % [active_relays, relays.size(), confirmed_kills], "继续行动")

func resume_mission() -> void:
	state = "playing"
	overlay.visible = false
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

func complete_mission() -> void:
	state = "complete"
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
	var elapsed := float(Time.get_ticks_msec() - mission_started_at) / 1000.0
	show_overlay("线路恢复", "\n终端已恢复，港区信号重新上线。\n行动用时 %s   ·   确认击毁 %d" % [format_time(elapsed), confirmed_kills], "重新部署")

func fail_mission() -> void:
	state = "failed"
	Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
	show_overlay("行动中断", "\n队员失去行动能力。\n已恢复终端 %d / %d   ·   确认击毁 %d" % [active_relays, relays.size(), confirmed_kills], "重新部署")

func format_time(seconds: float) -> String:
	var minutes := int(seconds) / 60
	var remainder := int(seconds) % 60
	return "%02d:%02d" % [minutes, remainder]

func _on_overlay_action() -> void:
	if state == "title":
		start_mission()
	elif state == "paused":
		resume_mission()
	else:
		get_tree().reload_current_scene()

func _on_relay_activated(relay: Relay) -> void:
	active_relays += 1
	set_message("%s 已上线 · 敌方守卫正在靠近" % relay.terminal_name)
	spawn_wave(relay.global_position, active_relays)
	update_hud()

func spawn_wave(origin: Vector3, wave: int) -> void:
	var count := 3 if wave == relays.size() else 2
	for index in range(count):
		var enemy: Variant = ENEMY_SCENE.instantiate()
		enemy.position = origin + Vector3(-2.8 + float(index) * 2.8, 0, -4.2)
		enemy.target = player
		enemy.game = self
		enemy.defeated.connect(_on_enemy_defeated)
		add_child(enemy)
		live_enemies += 1

func _on_enemy_defeated() -> void:
	live_enemies = maxi(live_enemies - 1, 0)
	confirmed_kills += 1
	update_hud()
	set_message("目标已清除")

func damage_player(amount: int) -> void:
	if state == "playing":
		player.take_damage(amount)

func register_hit() -> void:
	hit_label.visible = true
	await get_tree().create_timer(0.12).timeout
	if is_instance_valid(hit_label):
		hit_label.visible = false

func show_impact(point: Vector3) -> void:
	var spark := MeshInstance3D.new()
	var sphere := SphereMesh.new()
	sphere.radius = 0.07
	sphere.height = 0.14
	spark.mesh = sphere
	spark.position = point
	var material := StandardMaterial3D.new()
	material.albedo_color = Color("#ffd17a")
	material.emission_enabled = true
	material.emission = Color("#ff9c4a")
	spark.material_override = material
	add_child(spark)
	get_tree().create_timer(0.08).timeout.connect(spark.queue_free)

func try_extract(requested: bool) -> void:
	if active_relays < relays.size():
		set_interaction_prompt("信标待机 · 还有 %d 座终端离线" % (relays.size() - active_relays), 0.0)
	elif live_enemies > 0:
		set_interaction_prompt("信标待机 · 剩余守卫机 %d" % live_enemies, 0.0)
	elif requested:
		complete_mission()
	else:
		set_interaction_prompt("按 E · 确认撤离", 0.0)

func set_message(text: String) -> void:
	message_token += 1
	var token := message_token
	message_label.text = text
	get_tree().create_timer(2.4).timeout.connect(func() -> void:
		if token == message_token and is_instance_valid(message_label):
			message_label.text = ""
	)

func set_interaction_prompt(text: String, progress: float) -> void:
	interaction_label.text = text
	interaction_label.visible = not text.is_empty()
	interaction_progress_bar.value = progress
	interaction_progress_bar.visible = progress > 0.0

func set_aiming(aimed: bool) -> void:
	crosshair_label.text = "·" if aimed else "+"
	crosshair_label.add_theme_font_size_override("font_size", 22 if aimed else 28)
	crosshair_label.add_theme_color_override("font_color", Color("#8be0d4") if aimed else Color("#e0f1df"))

func update_hud() -> void:
	if not is_instance_valid(player):
		return
	health_label.text = "生命 %d" % player.health
	ammo_label.text = "弹药 %d / %d" % [player.ammo, player.reserve_ammo]

func update_objective() -> void:
	var destination: Node3D = extraction
	var target_name := "撤离信标"
	if active_relays < relays.size():
		objective_label.text = "信号终端 %d / %d" % [active_relays, relays.size()]
		var nearest_distance := INF
		for relay in relays:
			var distance := relay.global_position.distance_squared_to(player.global_position)
			if not relay.is_active and distance < nearest_distance:
				nearest_distance = distance
				destination = relay
				target_name = relay.terminal_name
	elif live_enemies > 0:
		objective_label.text = "清除守卫机 %d" % live_enemies
		guidance_label.hide()
		return
	else:
		objective_label.text = "前往撤离信标"
	var offset: Vector3 = player.to_local(destination.global_position)
	var sector := roundi(atan2(offset.x, -offset.z) / (PI / 4.0))
	guidance_label.text = "%s  %s  ·  %.0f 米" % [GUIDANCE_DIRECTIONS[posmod(sector, 8)], target_name, offset.length()]
	guidance_label.show()
