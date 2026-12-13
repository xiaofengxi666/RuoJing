extends SceneTree
## Run against an imported Tide Beacon project. Optional evidence is written by a real renderer.
var failures: Array[String] = []
var evidence := OS.get_environment("RUOJING_SHIELD_EVIDENCE")

func _initialize() -> void:
	call_deferred("run")

func check(condition: bool, label: String) -> void:
	if not condition:
		failures.append(label)

func frames(n: int) -> void:
	for i in range(n):
		await process_frame

func capture(label: String) -> void:
	if evidence.is_empty():
		return
	await RenderingServer.frame_post_draw
	var img := root.get_texture().get_image()
	check(img.save_png(evidence.path_join(label + ".png")) == OK, "save " + label)

func run() -> void:
	if change_scene_to_file(ProjectSettings.get_setting("application/run/main_scene")) != OK:
		quit(1)
		return
	await scene_changed
	var actor := current_scene.get_node("Player")
	var fx := actor.get_node("ShieldFeedback")
	var camera := root.get_camera_3d()
	var binding: Dictionary = fx.sheet.data.feedback
	var anchor := actor.get_node(NodePath(binding.attachment))
	var selected := StringName(binding.event)
	var other := &"wave_blocked" if selected == &"shield_hit" else &"shield_hit"
	camera.h_offset = 0.08
	camera.v_offset = -0.03
	var resting := Vector2(camera.h_offset, camera.v_offset)
	var audio_enabled: bool = binding.sound != "silent"
	var recording := AudioEffectRecord.new()
	if not evidence.is_empty():
		AudioServer.add_bus_effect(0, recording)
		recording.set_recording_active(true)
	await frames(12)
	await capture("rest")
	actor.emit_signal(other)
	check(fx.play_count == 0, "unbound event")
	actor.emit_signal(selected)
	var sprites := anchor.find_children("*", "AnimatedSprite3D", false, false)
	var voices := anchor.find_children("*", "AudioStreamPlayer", true, false)
	check(fx.play_count == 1 and sprites.size() == 1, "single hit at selected marker")
	check(voices.size() == int(audio_enabled), "single voice at selected marker")
	if not voices.is_empty():
		check(voices[0].volume_db == binding.volume_db and voices[0].playing, "chosen volume")
	var peak_offset := 0.0
	for i in range(5):
		await process_frame
		peak_offset = maxf(peak_offset, resting.distance_to(Vector2(camera.h_offset, camera.v_offset)))
	check(not sprites.is_empty() and sprites[0].frame > 0, "atlas advances")
	await capture("hit")
	for i in range(18):
		await process_frame
		peak_offset = maxf(peak_offset, resting.distance_to(Vector2(camera.h_offset, camera.v_offset)))
	check((peak_offset > 0.001) == (binding.camera_shake > 0), "shake setting")
	check(resting.is_equal_approx(Vector2(camera.h_offset, camera.v_offset)), "camera restored")
	if not evidence.is_empty():
		recording.set_recording_active(false)
		var mix := recording.get_recording()
		check(mix != null and mix.save_to_wav(evidence.path_join("hit.wav")) == OK, "save master mix")
	actor.emit_signal(selected)
	actor.emit_signal(selected)
	check(fx.play_count == 3 and anchor.find_children("*", "AnimatedSprite3D", false, false).size() >= 2, "overlapping hits")
	check(anchor.find_children("*", "AudioStreamPlayer", true, false).size() >= 2 * int(audio_enabled), "overlapping voices")
	await frames(170)
	check(anchor.get_child_count() == 0 and resting.is_equal_approx(Vector2(camera.h_offset, camera.v_offset)), "cleanup")
	print("SHIELD_PROBE=" + JSON.stringify({"failures": failures, "hits": fx.play_count, "single_hit_sprites": sprites.size(),
		"single_hit_voices": voices.size(), "peak_offset_m": peak_offset, "binding": binding,
		"model_sha256": FileAccess.get_sha256(actor.get_node("Avatar").scene_file_path)}))
	quit(int(not failures.is_empty()))
