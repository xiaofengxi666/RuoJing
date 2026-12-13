extends Node

const LENS := preload("res://lens.tscn")

var host_api := SceneMultiplayer.new()
var client_api := SceneMultiplayer.new()
var host_peer := ENetMultiplayerPeer.new()
var client_id := 0
var host_saw_leave := false
var client_saw_leave := false

var joined: bool:
	get:
		return client_id > 1 and host_api.get_peers().has(client_id) and client_api.get_peers().has(1)

var sender_matches_client: bool:
	get:
		var lens := get_node_or_null("Host/Lens")
		return client_id > 1 and lens != null and lens.last_sender_id == client_id

var client_replica_removed: bool:
	get:
		return client_saw_leave and not has_node("Client/Lens")

func _ready() -> void:
	configure_world($Host, host_api)
	configure_world($Client, client_api)
	host_api.peer_disconnected.connect(func(id: int): host_saw_leave = (id == client_id))
	client_api.connected_to_server.connect(func(): client_id = client_api.get_unique_id())
	client_api.server_disconnected.connect(_on_server_disconnected)
	client_api.connection_failed.connect(func(): push_error("ENet 回环客户端连接失败"))

	host_peer.set_bind_ip("127.0.0.1")
	var err := host_peer.create_server(0, 1)
	if err != OK:
		push_error("ENet 回环主机创建失败：" + error_string(err))
		return
	host_api.multiplayer_peer = host_peer

	var lens := LENS.instantiate()
	lens.name = "Lens"
	$Host.add_child(lens, true)
	join_host()

func join_host() -> void:
	var peer := ENetMultiplayerPeer.new()
	var err := peer.create_client("127.0.0.1", host_peer.host.get_local_port())
	if err != OK:
		push_error("ENet 回环客户端创建失败：" + error_string(err))
		return
	client_id = 0
	host_saw_leave = false
	client_saw_leave = false
	client_api.multiplayer_peer = peer

func _on_server_disconnected() -> void:
	client_saw_leave = true
	client_api.multiplayer_peer = OfflineMultiplayerPeer.new()

func configure_world(world: Node, api: SceneMultiplayer) -> void:
	var tree := get_tree()
	var path := world.get_path()
	tree.set_multiplayer(api, path)
	world.tree_exiting.connect(tree.set_multiplayer.bind(null, path), CONNECT_ONE_SHOT)
	var spawner := MultiplayerSpawner.new()
	spawner.name = "Spawner"
	spawner.spawn_path = ^".."
	spawner.add_spawnable_scene(LENS.resource_path)
	world.add_child(spawner)

func _unhandled_key_input(event: InputEvent) -> void:
	if not (event is InputEventKey and event.pressed and not event.echo):
		return
	match event.keycode:
		KEY_SPACE:
			var lens := get_node_or_null("Client/Lens")
			if joined and lens:
				lens.request_pickup.rpc_id(1)
		KEY_ESCAPE:
			if joined:
				client_api.multiplayer_peer.disconnect_peer(1)
		KEY_ENTER:
			if client_replica_removed:
				join_host()

func _exit_tree() -> void:
	host_peer.close()
	if client_api.has_multiplayer_peer():
		client_api.multiplayer_peer.close()
