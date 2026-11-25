extends SceneTree

var routes: Array[Dictionary] = []
var checks: Array[Dictionary] = []

func _initialize() -> void:
	call_deferred("run")

func frames(count: int) -> void:
	for i in range(count):
		await physics_frame
		await process_frame

func press(code: Key) -> void:
	for down in [true, false]:
		var event := InputEventKey.new()
		event.keycode = code
		event.physical_keycode = code
		event.pressed = down
		Input.parse_input_event(event)
		Input.flush_buffered_events()

func check(label: String, actual: Variant, expected: Variant) -> void:
	checks.append({"name": label, "actual": actual, "expected": expected, "passed": actual == expected})

func play(route: String) -> void:
	checks = []
	DisplayServer.window_set_size(Vector2i(1280, 720))
	await frames(4)
	var scene_path: String = ProjectSettings.get_setting("application/run/main_scene")
	if change_scene_to_file(scene_path) != OK:
		check("load main scene", false, true)
	else:
		await scene_changed
		await frames(2)
		var game: Variant = current_scene
		check("title visible", game.title_panel.is_visible_in_tree(), true)
		press(KEY_ENTER)
		await frames(2)
		check("start from title", str(game.screen), "fight")
		if route == "ordinary pause":
			press(KEY_ESCAPE)
			await frames(4)
			check("ordinary pause panel", game.pause_panel.is_visible_in_tree(), true)
			press(KEY_ESCAPE)
			await frames(4)
			check("ordinary resume", str(game.screen), "fight")
		else:
			for i in range(1800):
				if game.screen != &"fight":
					break
				await frames(1)
			check("KO from play", str(game.screen), "finishing")
			check("defeated player's health", game.player.hp, 0)
			if route != "uninterrupted KO":
				if route == "focus during KO":
					root.propagate_notification(NOTIFICATION_APPLICATION_FOCUS_OUT)
				else:
					DisplayServer.window_set_size(Vector2i(600, 800))
				await frames(3)
				if route == "portrait during KO":
					var size := DisplayServer.window_get_size()
					check("portrait window", size.x < size.y, true)
				check("KO pause panel", game.pause_panel.is_visible_in_tree(), true)
				var stopped_at: float = game.finish_time
				await frames(45)
				check("no result while paused", game.result_panel.is_visible_in_tree(), false)
				check("KO clock frozen", is_equal_approx(stopped_at, game.finish_time), true)
				if route == "focus during KO":
					root.propagate_notification(NOTIFICATION_APPLICATION_FOCUS_IN)
				else:
					DisplayServer.window_set_size(Vector2i(1280, 720))
				await frames(8)
				check("wait for manual resume", game.pause_panel.is_visible_in_tree(), true)
				press(KEY_ESCAPE)
				await frames(1)
				check("resume unfinished KO", str(game.screen), "finishing")
			await frames(45)
			check("loss screen", game.result_panel.is_visible_in_tree() and "LOSE" in game.result_label.text, true)
			press(KEY_R)
			await frames(2)
			check("retry at full health", game.screen == &"fight" and game.player.hp == 100, true)
	var passed := checks.all(func(item): return item.passed)
	routes.append({"name": route, "passed": passed, "checks": checks})

func run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 1:
		quit(2)
		return
	root.unfocusable = true
	for route in ["ordinary pause", "uninterrupted KO", "focus during KO", "portrait during KO"]:
		await play(route)
	var output := FileAccess.open(args[0], FileAccess.WRITE)
	if not output:
		quit(2)
		return
	output.store_string(JSON.stringify({"version": Engine.get_version_info().string, "display": DisplayServer.get_name(), "routes": routes}, "  "))
	output.close()
	quit(0 if routes.all(func(route): return route.passed) else 1)
