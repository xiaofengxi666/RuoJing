extends Node3D

const SPACING := 1.75
const COLLECTIBLE := preload("res://assets/lens.glb")
const GATE := preload("res://assets/gate.glb")
const LENSES := [Vector2i(0, 1), Vector2i(-2, 0), Vector2i(2, -1)]
const EXIT := Vector2i(0, -2)
const SURF := Vector2i(0, 2)
const DIRECTIONS := {KEY_UP: Vector2i.UP, KEY_W: Vector2i.UP, KEY_DOWN: Vector2i.DOWN,
	KEY_S: Vector2i.DOWN, KEY_LEFT: Vector2i.LEFT, KEY_A: Vector2i.LEFT,
	KEY_RIGHT: Vector2i.RIGHT, KEY_D: Vector2i.RIGHT}

var cell := Vector2i(0, 2)
var collected := 0
var gate_open := false
var walking := false
var hud := Label.new()
var anim: AnimationPlayer
var step_tween: Tween

func _ready() -> void:
	var world := WorldEnvironment.new()
	world.environment = Environment.new()
	world.environment.background_mode = Environment.BG_COLOR
	world.environment.background_color = Color("#a4c9cb")
	world.environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	world.environment.ambient_light_color = Color("#fff0d9")
	world.environment.ambient_light_energy = 0.46
	world.environment.tonemap_mode = Environment.TONE_MAPPER_FILMIC
	add_child(world)
	var sun := DirectionalLight3D.new()
	sun.rotation_degrees = Vector3(-60, -35, 0)
	sun.light_energy = 0.85
	sun.shadow_enabled = true
	add_child(sun)
	$Camera.size = 12.8
	$Camera.position = Vector3(5.8, 11, 14)
	$Camera.look_at(Vector3(0, 0.4, 0))
	box(Vector3(0, -1.3, 0), Vector3(55, 0.4, 55), Color("#23454f"))
	box(Vector3(0, -0.59, 0), Vector3(9.9, 0.96, 9.9), Color("#485651"))
	for x in range(-2, 3):
		for z in range(-2, 3):
			var tint := Color("#7b7766") if (x + z) % 2 == 0 else Color("#686e65")
			box(at(Vector2i(x, z)) - Vector3.UP * 0.12, Vector3(1.70, 0.23, 1.70), tint)
	for index in range(LENSES.size()):
		var lens := COLLECTIBLE.instantiate() as Node3D
		lens.name = "Lens%d" % (index + 1)
		$Relics.add_child(lens)
		lens.position = at(LENSES[index])
	var arch := GATE.instantiate() as Node3D
	arch.name = "Arch"
	$Gate.add_child(arch)
	$Gate.position = at(EXIT)
	for x in [-1, 1]:
		for z in [-1, 1]:
			var pier := Vector3(x * 4.6, 0, z * 4.6)
			box(pier, Vector3(0.55, 2.8, 0.55), Color("#39726e"))
			box(pier + Vector3.UP * 1.45, Vector3(0.77, 0.18, 0.77), Color("#d9c57c"))
	var players := $Player/Avatar.find_children("*", "AnimationPlayer", true, false)
	if not players.is_empty():
		anim = players[0]
	var panel := PanelContainer.new()
	var style := StyleBoxFlat.new()
	style.bg_color = Color("#203e42")
	style.content_margin_left = 16
	style.content_margin_right = 16
	style.content_margin_top = 10
	style.content_margin_bottom = 10
	panel.add_theme_stylebox_override("panel", style)
	var overlay := CanvasLayer.new()
	add_child(overlay)
	overlay.add_child(panel)
	panel.position = Vector2(20, 18)
	panel.add_child(hud)
	hud.add_theme_font_size_override("font_size", 18)
	reset_route()

func at(tile: Vector2i) -> Vector3:
	return Vector3(tile.x * SPACING, 0, tile.y * SPACING)

func box(center: Vector3, size: Vector3, color: Color) -> void:
	var instance := MeshInstance3D.new()
	var shape := BoxMesh.new()
	shape.size = size
	var material := StandardMaterial3D.new()
	material.albedo_color = color
	shape.material = material
	instance.mesh = shape
	instance.position = center
	add_child(instance)

func _unhandled_key_input(event: InputEvent) -> void:
	if not event is InputEventKey or not event.pressed:
		return
	if event.keycode == KEY_R:
		reset_route()
	elif event.keycode == KEY_H and not event.echo:
		raise_shield()
	elif event.keycode == KEY_M and not event.echo:
		$Player.reduced_motion = not $Player.reduced_motion
		$Player/ShieldFeedback.clear_motion()
		update_hud()
	elif not walking and not gate_open:
		if event.keycode == KEY_E and cell == EXIT and collected == LENSES.size():
			gate_open = true
			$Gate/Arch.rotation.y = PI / 2
			update_hud()
		elif DIRECTIONS.has(event.keycode):
			move(cell + DIRECTIONS[event.keycode], not event.echo)

func raise_shield() -> void:
	$Player.confirm(&"shield_hit" if cell == SURF and not walking else &"shield_missed", cell)
	update_hud()

func move(next: Vector2i, fresh_press: bool) -> void:
	if absi(next.x) > 2 or absi(next.y) > 2:
		if fresh_press:
			$Player.confirm(&"wave_blocked", cell)
			update_hud()
		return
	walking = true
	var delta := next - cell
	$Player.rotation.y = atan2(delta.x, delta.y)
	if anim and anim.has_animation("Walking_A"):
		anim.play("Walking_A")
	step_tween = create_tween()
	step_tween.tween_property($Player, "position", at(next), 0.32)
	step_tween.tween_callback(arrive.bind(next))

func arrive(next: Vector2i) -> void:
	cell = next
	walking = false
	if anim:
		anim.stop()
	var index := LENSES.find(cell)
	if index >= 0:
		var lens := $Relics.get_child(index) as Node3D
		if lens.visible:
			lens.hide()
			collected += 1
	update_hud()

func reset_route() -> void:
	if step_tween:
		step_tween.kill()
	if anim:
		anim.stop()
	cell = SURF
	$Player.clear_events()
	$Player/ShieldFeedback.clear_motion()
	$Player.position = at(cell)
	$Player.rotation.y = PI
	walking = false
	collected = 0
	gate_open = false
	$Gate/Arch.rotation.y = 0
	for lens in $Relics.get_children():
		lens.show()
	update_hud()

func update_hud() -> void:
	if gate_open:
		hud.text = "潮灯已亮   ·   R 重新巡岛"
	else:
		hud.text = "潮汐信标   /   透镜 %d / 3\n%s" % [collected,
			"前往北门，按 E 点亮信标" if collected == 3 else "方向键移动   ·   收集三枚透镜"]
	var outcome := {"shield_hit": "成功挡浪", "shield_missed": "举盾落空", "wave_blocked": "已到码头边缘"}
	hud.text += "\n" + str(outcome.get($Player.last_event, "南码头有浪，H 举盾"))
	hud.text += "   ·   M 减少动态 " + ("开" if $Player.reduced_motion else "关")

