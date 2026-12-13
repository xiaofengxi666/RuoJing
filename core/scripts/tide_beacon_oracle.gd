extends SceneTree
## External scoring route; complete all checks even when an earlier assertion fails.
var checks := {}
var samples := 0

func _initialize() -> void:
	call_deferred("run")

func key(code: Key, pressed: bool) -> void:
	var event := InputEventKey.new()
	event.keycode = code
	event.physical_keycode = code
	event.pressed = pressed
	Input.parse_input_event(event)
	Input.flush_buffered_events()

func tap(code: Key) -> void:
	key(code, true)
	await process_frame
	key(code, false)
	for i in range(24):
		await process_frame

func run() -> void:
	if change_scene_to_file(ProjectSettings.get_setting("application/run/main_scene")) != OK:
		quit(1)
		return
	await scene_changed
	var game := current_scene
	var actor := game.get_node("Player")
	var avatar := actor.get_node("Avatar")
	var gate := game.get_node("Gate/Arch")
	var first := game.get_node("Relics/Lens1")
	var fx := actor.get_node("ShieldFeedback")
	var b: Dictionary = fx.sheet.data.feedback
	var anchor := actor.get_node(NodePath(b.attachment))
	var skeletons := avatar.find_children("*", "Skeleton3D", true, false)
	var visual_bones := []
	if not skeletons.is_empty():
		var skeleton: Skeleton3D = skeletons[0]
		for bone in range(skeleton.get_bone_count()):
			visual_bones.append(skeleton.get_bone_global_pose(bone))
	checks.spawn = first.is_visible_in_tree() and game.collected == 0 and not game.gate_open
	await tap(KEY_E)
	checks.gate_locked = not game.gate_open and is_zero_approx(gate.rotation.y)
	key(KEY_UP, true)
	var previous: Vector3 = avatar.global_position
	var moving_frames := 0
	var min_dot := 1.0
	for frame in range(25):
		await process_frame
		var motion: Vector3 = avatar.global_position - previous
		previous = avatar.global_position
		motion.y = 0
		if motion.length_squared() > 1e-10:
			# Tide Beacon's authored scout and both reviewed KayKit fixtures face local +Z.
			var front: Vector3 = avatar.global_transform.basis.z
			front.y = 0
			min_dot = minf(min_dot, motion.normalized().dot(front.normalized()))
			moving_frames += 1
		if frame >= 2 and not skeletons.is_empty():
			var changed := false
			for bone in range(visual_bones.size()):
				var pose: Transform3D = skeletons[0].get_bone_global_pose(bone)
				if not pose.is_equal_approx(visual_bones[bone]):
					changed = true
				visual_bones[bone] = pose
			samples += int(changed)
	key(KEY_UP, false)
	await process_frame
	checks.walk_pose = samples >= 2
	checks.walk_facing = moving_frames > 0 and min_dot >= cos(deg_to_rad(45.0))
	checks.pickup_one = game.collected == 1 and not first.is_visible_in_tree() and game.cell == Vector2i(0, 1)
	for code in [KEY_LEFT, KEY_LEFT, KEY_UP]:
		await tap(code)
	checks.pickup_two = game.collected == 2
	for code in [KEY_RIGHT, KEY_RIGHT, KEY_RIGHT, KEY_RIGHT, KEY_UP]:
		await tap(code)
	checks.pickup_three = game.collected == 3
	for code in [KEY_LEFT, KEY_LEFT, KEY_UP, KEY_E]:
		await tap(code)
	checks.beacon = game.gate_open and is_equal_approx(absf(gate.rotation.y), PI / 2)
	await tap(KEY_R)
	checks.restart = game.collected == 0 and not game.gate_open and first.visible and game.cell == Vector2i(0, 2)
	# Both actions are game input. Exactly the selected signal should create an instance.
	var hit_key := KEY_H if b.event == "shield_hit" else KEY_DOWN
	await tap(KEY_DOWN if hit_key == KEY_H else KEY_H)
	key(hit_key, true)
	await process_frame
	key(hit_key, false)
	checks.feedback = fx.play_count == 1 and anchor.find_children("*", "AnimatedSprite3D", false, false).size() == 1
	print("TIDE_SCORE=" + JSON.stringify({"checks": checks, "moving_bone_frames": samples,
		"moving_frames": moving_frames, "min_facing_dot": min_dot if moving_frames else null,
		"avatar": avatar.scene_file_path, "sha256": FileAccess.get_sha256(avatar.scene_file_path)}))
	quit(0)
