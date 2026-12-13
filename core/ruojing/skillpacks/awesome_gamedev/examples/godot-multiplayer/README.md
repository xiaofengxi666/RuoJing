# Godot 本机双端拾取回归

客户端连续两次请求拾取同一件道具，主机只计数一次。断开重连后，客户端应收到这件道具的当前状态。主机与客户端运行在同一 Godot 进程中，各自使用独立的 `SceneMultiplayer`，通过 `127.0.0.1` 上由系统分配的 UDP 端口通信。

## 在若境运行

在「技能广场 → 游戏开发精选」启用「Godot 联机多人」。Godot 工程师可用 `use_skill` 加载 `gamedev-godot-multiplayer`，以 `examples/godot-multiplayer/` 开头的路径读取每个示例文件。

在独立的 Godot 试玩工程根目录放入 `project.godot`、`loopback.tscn`、`loopback.gd`、`lens.tscn`、`lens.gd` 和 `ruojing-playtest.json`。运行 `engine_validate`，在报告中查看每一步实际读到的属性。桌面原生工程可复用此 ENet 路线。浏览器联机需使用 WebSocket 或 WebRTC，并在浏览器中验证。

## 路线中的观测

| 操作 | 验收依据 |
| --- | --- |
| 启动工程 | 两端都观察到对方上线。主机放入的 `Lens` 由 `MultiplayerSpawner` 复制到客户端，初始 `collected` 为 0。 |
| 按一次空格 | 客户端向主机发送无参数的 `request_pickup`。主机读到的 RPC 发送者与实际客户端一致，随后两端的 `collected` 都变为 1。 |
| 再按一次空格 | 主机的 `duplicate_requests` 变为 1，证明第二个请求也已到达。两端的拾取计数均为 1。 |
| 按 Esc | 主机识别到离开的客户端，客户端收到断线信号，客户端子树中的旧副本被移除。 |
| 按 Enter | 客户端重新连入仍在运行的主机。`MultiplayerSynchronizer` 在新副本生成时传来当前的 `collected = 1`。 |

迁移到游戏时，保持两端的相对节点路径和 RPC 声明一致。若玩法要求角色靠近道具，主机还需根据发送者对应的角色位置判定拾取距离。本路线覆盖本机单进程回环。跨设备互通、丢包或延迟条件需要各自的试玩记录。
