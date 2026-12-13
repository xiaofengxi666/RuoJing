extends Node

@export var sheet: JSON
@export var atlas: Texture2D

var play_count := 0
var _frames := SpriteFrames.new()
var _binding: Dictionary
var _anchor: Node3D
var _tone: AudioStreamWAV
var _camera: Camera3D
var _offset := Vector2.ZERO
var _shake_time := 0.0

func _ready() -> void:
	set_process(false)
	if not sheet or not atlas or not sheet.data is Dictionary:
		push_error("护盾反馈缺少图集或动画 JSON")
		return
	var meta: Dictionary = sheet.data
	_binding = meta.get("feedback", {})
	var actor := get_parent()
	_anchor = actor.get_node_or_null(NodePath(str(_binding.get("attachment", "")))) as Node3D
	var event := StringName(str(_binding.get("event", "")))
	if not _anchor or not actor.has_signal(event):
		push_error("护盾反馈的事件或角色挂点不存在")
		return
	var size := Vector2i(int(meta.frame_width), int(meta.frame_height))
	var columns := int(meta.columns)
	_frames.set_animation_loop(&"default", false)
	_frames.set_animation_speed(&"default", float(meta.fps))
	for index in range(int(meta.frames)):
		var tile := AtlasTexture.new()
		tile.atlas = atlas
		tile.region = Rect2(Vector2i(index % columns, floori(float(index) / columns)) * size, size)
		tile.filter_clip = true
		_frames.add_frame(&"default", tile)
	if _binding.sound != "silent":
		_tone = make_tone(_binding.sound)
	actor.connect(event, _on_hit)

func reduce_motion() -> bool:
	var actor := get_parent()
	return is_instance_valid(actor) and "reduced_motion" in actor and actor.reduced_motion

func _on_hit() -> void:
	var sprite := AnimatedSprite3D.new()
	sprite.sprite_frames = _frames
	sprite.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	sprite.no_depth_test = true
	sprite.pixel_size = 0.014
	sprite.centered = false
	var origin: Array = sheet.data.origin
	sprite.offset = Vector2(-float(origin[0]), -float(origin[1]))
	_anchor.add_child(sprite)
	sprite.animation_finished.connect(sprite.queue_free, CONNECT_ONE_SHOT)
	if reduce_motion():
		sprite.hide()
		sprite.play() # Keep audio lifetime and cleanup tied to the same clip.
	else:
		# Hold the impact pose for 40 ms without pausing gameplay or other effects.
		var impact := sprite.create_tween()
		impact.tween_interval(0.04)
		impact.tween_callback(func() -> void:
			sprite.play()
			sprite.frame = mini(1, _frames.get_frame_count(&"default") - 1))
	if _tone:
		var voice := AudioStreamPlayer.new()
		voice.stream = _tone
		voice.volume_db = _binding.volume_db
		sprite.add_child(voice)
		voice.finished.connect(voice.queue_free, CONNECT_ONE_SHOT)
		voice.play()
	play_count += 1
	if _binding.camera_shake > 0 and not reduce_motion():
		var active_camera := get_viewport().get_camera_3d()
		if _camera != active_camera:
			_set_offset(Vector2.ZERO)
			_camera = active_camera
		_shake_time = 0.16
		set_process(true)

func _process(delta: float) -> void:
	_shake_time = maxf(0, _shake_time - delta)
	var envelope := _shake_time / 0.16 * float(_binding.camera_shake)
	var phase := (0.16 - _shake_time) * 92.0
	_set_offset(Vector2(sin(phase), 0.55 * sin(phase * 1.5)) * envelope)
	if _shake_time == 0:
		set_process(false)

func _set_offset(next: Vector2) -> void:
	if is_instance_valid(_camera):
		_camera.h_offset += next.x - _offset.x
		_camera.v_offset += next.y - _offset.y
	_offset = next

func clear_motion() -> void:
	_shake_time = 0.0
	_set_offset(Vector2.ZERO)
	set_process(false)
	if is_instance_valid(_anchor) and reduce_motion():
		for sprite in _anchor.get_children():
			if sprite is AnimatedSprite3D and sprite.sprite_frames == _frames:
				sprite.hide()

func _notification(what: int) -> void:
	if what == NOTIFICATION_PAUSED or what == NOTIFICATION_APPLICATION_FOCUS_OUT:
		clear_motion()

func _exit_tree() -> void:
	_set_offset(Vector2.ZERO)

func make_tone(timbre: String) -> AudioStreamWAV:
	var stream := AudioStreamWAV.new()
	stream.format = AudioStreamWAV.FORMAT_16_BITS
	stream.mix_rate = 22050
	var samples := PackedByteArray()
	var count := int(0.28 * stream.mix_rate)
	samples.resize(count * 2)
	var frequency := 910.0 if timbre == "crystal" else 270.0
	for index in range(count):
		var t := float(index) / stream.mix_rate
		var phase := TAU * frequency * t
		var tail := exp(-18.0 * t) * minf(t * 600.0, 1) * clampf((0.28 - t) * 125, 0, 1)
		var sample := (sin(phase) + 0.38 * sin(phase * 2.73) + 0.17 * sin(phase * 4.16)) * tail
		samples.encode_s16(index * 2, roundi(sample * 18000))
	stream.data = samples
	return stream
