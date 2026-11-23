extends Node2D

var player := Node2D.new()
var status := Label.new()

func _ready() -> void:
	player.name = "Player"
	add_child(player)
	var square := ColorRect.new()
	square.size = Vector2(24, 24)
	square.position.y = 48
	player.add_child(square)
	status.name = "Status"
	add_child(status)
	status.text = "PLAY"

func _input(event: InputEvent) -> void:
	if not event is InputEventKey or not event.pressed or event.echo:
		return
	if event.keycode == KEY_R:
		player.position.x = 0
		status.text = "PLAY"
		return
	if event.keycode == KEY_P and status.text != "WON":
		status.text = "PLAY" if status.text == "PAUSED" else "PAUSED"
		return
	if status.text != "PLAY":
		return
	if event.keycode == KEY_RIGHT:
		player.position.x = minf(96, player.position.x + 32)
	elif event.keycode == KEY_LEFT:
		player.position.x = maxf(0, player.position.x - 32)
	if player.position.x == 96:
		status.text = "WON"
