extends Node

@export var collected := 0
var last_sender_id := 0
var duplicate_requests := 0

@rpc("any_peer", "call_remote", "reliable")
func request_pickup() -> void:
	if not multiplayer.is_server():
		return
	var sender := multiplayer.get_remote_sender_id()
	if not multiplayer.get_peers().has(sender):
		return
	last_sender_id = sender
	if collected > 0:
		duplicate_requests += 1
		return
	collected += 1
