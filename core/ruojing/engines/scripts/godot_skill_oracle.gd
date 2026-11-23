extends SceneTree

func _initialize() -> void:
	call_deferred("_observe")

func _observe() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 2:
		quit(1)
		return
	var steps: Variant = JSON.parse_string(FileAccess.get_file_as_string(args[0]))
	var main: String = ProjectSettings.get_setting("application/run/main_scene", "")
	if not steps is Array or main.is_empty() or change_scene_to_file(main) != OK:
		quit(1)
		return
	await scene_changed
	await process_frame
	var observations := []
	for step in steps:
		if step[1] != "":
			var keycode := OS.find_keycode_from_string(step[1])
			for down in [true, false]:
				var event := InputEventKey.new()
				event.keycode = keycode
				event.physical_keycode = keycode
				event.pressed = down
				Input.parse_input_event(event)
				Input.flush_buffered_events()
				await physics_frame
				await process_frame
		var node := current_scene.get_node_or_null(NodePath(step[2])) if current_scene else null
		var actual: Variant = node.get_indexed(NodePath(step[3])) if node else null
		observations.append({"label": step[0], "actual": actual})
	var output := FileAccess.open(args[1], FileAccess.WRITE)
	if output == null:
		quit(1)
		return
	output.store_string(JSON.stringify(observations))
	output.close()
	quit(0)
