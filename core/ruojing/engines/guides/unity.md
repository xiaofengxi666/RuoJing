# Unity 工程规范（{dimension}）

脚手架：`Assets/Scripts/GameBootstrap.cs`（场景加载后自动执行，用代码搭建游戏）、`Assets/Scripts/GameMain.cs`、`Assets/Editor/RuoJingBuild.cs`（批处理构建入口，不要删除）、`Packages/manifest.json`。

- 不要手写 `.unity` 场景 YAML 和 `.meta` 文件；所有对象在 `GameMain` / 各 MonoBehaviour 中用代码创建（`new GameObject()`、`AddComponent<T>()`、`GameObject.CreatePrimitive`）。
- 使用旧输入系统 `Input.GetAxis("Horizontal")` / `Input.GetKeyDown(KeyCode.Space)` 以免依赖 Input System 包。
- 2D 使用 `SpriteRenderer`、`Rigidbody2D`、`BoxCollider2D`；3D 使用 `Rigidbody`、`CharacterController`。
- 运行时加载资源请把文件放在 `Assets/Resources/`，`Resources.Load<Texture2D>("name")`（不带扩展名）。导入的 glb 需要 glTFast 包（在 manifest 中添加 `com.unity.cloud.gltfast`）。
- C# 不可使用 Unity 不支持的语言特性；每个 MonoBehaviour 类名必须与文件名一致。
- 用 `engine_validate` 让 Unity 批处理编译，修复所有 `error CS` 报错。
