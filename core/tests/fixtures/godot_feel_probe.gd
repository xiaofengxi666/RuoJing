extends SceneTree

var failures: Array[String] = []

func _initialize() -> void:
	call_deferred("run")

func check(ok: bool, label: String) -> void:
	if not ok:
		failures.append(label)

func press(code: Key, echo := false) -> void:
	var event := InputEventKey.new()
	event.keycode = code
	event.pressed = true
	event.echo = echo
	root.push_input(event)

func run() -> void:
	change_scene_to_file(ProjectSettings.get_setting("application/run/main_scene"))
	await scene_changed
	var actor := current_scene.get_node("Player")
	var fx := actor.get_node("ShieldFeedback")
	var camera := root.get_camera_3d()
	camera.h_offset = .07
	var baseline := Vector2(camera.h_offset, camera.v_offset)
	await process_frame
	press(KEY_H)
	press(KEY_H, true)
	check(actor.last_event == "shield_hit" and actor.events.size() == 1 and fx.play_count == 1, "one confirmed hit")
	var sprite := actor.get_node("Chest").get_child(0) as AnimatedSprite3D
	check(not sprite.is_playing(), "impact starts on held frame")
	var elapsed := 0.0
	var hold_seconds := 0.0
	while fx.is_processing() and elapsed < 1.0:
		await process_frame
		elapsed += current_scene.get_process_delta_time()
		if sprite.is_playing() and hold_seconds == 0:
			hold_seconds = elapsed
	var tick := current_scene.get_process_delta_time()
	check(absf(elapsed - .16) <= tick + .001, "shake duration")
	check(absf(hold_seconds - .04) <= tick + .001, "impact hold duration")
	press(KEY_H)
	await process_frame
	check(not baseline.is_equal_approx(Vector2(camera.h_offset, camera.v_offset)), "shake active")
	paused = true
	check(baseline.is_equal_approx(Vector2(camera.h_offset, camera.v_offset)), "pause restores camera")
	paused = false
	press(KEY_M)
	press(KEY_H)
	check(not fx.is_processing() and current_scene.hud.text.contains("成功挡浪"), "reduced motion hit remains readable")
	for child in actor.get_node("Chest").get_children():
		check(not child.visible, "reduced motion suppresses flash")
	press(KEY_UP)
	press(KEY_H)
	check(actor.last_event == "shield_missed" and fx.play_count == 3 and current_scene.hud.text.contains("举盾落空"), "miss stays quiet")
	check(actor.events[-1].seq > actor.events[-2].seq, "event ordering")
	print("FEEL_PROBE=" + JSON.stringify({"shake_s": elapsed, "hold_s": hold_seconds, "failures": failures}))
	quit(int(not failures.is_empty()))
