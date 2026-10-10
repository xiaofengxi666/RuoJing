"""Unity projects built in batch mode. Gameplay is bootstrapped from code so no scene YAML has to be authored."""
import json
from pathlib import Path

from ..config import find_executable
from .base import BuildResult, Engine, error_lines, run_process, write_if_missing

CANDIDATES = ["C:/Program Files/Unity/Hub/Editor/*/Editor/Unity.exe", "D:/Unity/*/Editor/Unity.exe",
              "/Applications/Unity/Hub/Editor/*/Unity.app/Contents/MacOS/Unity"]
TARGETS = {"windows": "BuildWindows", "web": "BuildWebGL", "android": "BuildAndroid"}

BOOTSTRAP = """using UnityEngine;

/// 若境入口：场景加载后由代码搭建游戏，无需手写场景文件。
public static class GameBootstrap
{
    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
    static void Boot()
    {
        if (Object.FindFirstObjectByType<Camera>() == null)
        {
            var cam = new GameObject("Main Camera").AddComponent<Camera>();
            cam.tag = "MainCamera";
            cam.transform.position = new Vector3(0, 3, -8);
            cam.transform.LookAt(Vector3.zero);
        }
        var light = new GameObject("Sun").AddComponent<Light>();
        light.type = LightType.Directional;
        light.transform.rotation = Quaternion.Euler(50, -30, 0);
        new GameObject("Game").AddComponent<GameMain>();
    }
}
"""

GAME_MAIN = """using UnityEngine;

public class GameMain : MonoBehaviour
{
    void Start()
    {
        var cube = GameObject.CreatePrimitive(PrimitiveType.Cube);
        cube.name = "Placeholder";
    }
}
"""

BUILD = """#if UNITY_EDITOR
using System.IO;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

/// 若境批处理构建入口：Unity -batchmode -executeMethod RuoJingBuild.BuildWindows
public static class RuoJingBuild
{
    const string ScenePath = "Assets/Scenes/Main.unity";

    static string[] Scenes()
    {
        if (!File.Exists(ScenePath))
        {
            Directory.CreateDirectory("Assets/Scenes");
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
            EditorSceneManager.SaveScene(scene, ScenePath);
        }
        return new[] { ScenePath };
    }

    static void Build(BuildTarget target, string path)
    {
        var report = BuildPipeline.BuildPlayer(Scenes(), path, target, BuildOptions.None);
        EditorApplication.Exit(report.summary.result == UnityEditor.Build.Reporting.BuildResult.Succeeded ? 0 : 1);
    }

    public static void Validate() { Scenes(); EditorApplication.Exit(0); }
    public static void BuildWindows() => Build(BuildTarget.StandaloneWindows64, "build/windows/Game.exe");
    public static void BuildWebGL() => Build(BuildTarget.WebGL, "build/web");
    public static void BuildAndroid() => Build(BuildTarget.Android, "build/android/game.apk");
}
#endif
"""


class UnityEngine(Engine):
    id = "unity"
    name = "Unity"
    guide_file = "unity.md"

    def executable(self) -> str | None:
        return find_executable(self.settings.get("engines.unity_path", ""), "UNITY_EDITOR", ["Unity"], CANDIDATES)

    def availability(self) -> tuple[bool, str]:
        exe = self.executable()
        return (True, exe) if exe else (False, "未找到 Unity 编辑器（Unity Hub 安装 2022.3+ / Unity 6），可生成工程但无法构建")

    def scaffold(self, game_dir: Path, project: dict) -> None:
        write_if_missing(game_dir / "Assets/Scripts/GameBootstrap.cs", BOOTSTRAP)
        write_if_missing(game_dir / "Assets/Scripts/GameMain.cs", GAME_MAIN)
        write_if_missing(game_dir / "Assets/Editor/RuoJingBuild.cs", BUILD)
        write_if_missing(game_dir / "Packages/manifest.json", json.dumps(
            {"dependencies": {"com.unity.ugui": "2.0.0", "com.unity.modules.physics": "1.0.0",
                              "com.unity.modules.physics2d": "1.0.0", "com.unity.modules.audio": "1.0.0"}}, indent=2))
        write_if_missing(game_dir / ".gitignore", "Library/\nTemp/\nLogs/\nobj/\nbuild/\nUserSettings/\n")
        (game_dir / "Assets/Art").mkdir(parents=True, exist_ok=True)

    asset_root = "Assets/Art"

    def preview_path(self, game_dir: Path) -> str | None:
        return "build/web/index.html" if (game_dir / "build/web/index.html").is_file() else None

    async def _batch(self, game_dir: Path, method: str, action: str, timeout: float) -> BuildResult:
        exe = self.executable()
        if not exe:
            return BuildResult(False, action, self.availability()[1])
        code, log = await run_process([exe, "-batchmode", "-nographics", "-quit", "-projectPath", str(game_dir),
                                       "-executeMethod", f"RuoJingBuild.{method}", "-logFile", "-"], timeout=timeout)
        errors = [line for line in error_lines(log) if "error CS" in line or "Error" in line]
        return BuildResult(code == 0, action, ("\n".join(errors) + "\n\n" if errors else "") + log[-4000:])

    async def validate(self, game_dir: Path) -> BuildResult:
        return await self._batch(game_dir, "Validate", "validate", 1200)

    async def export(self, game_dir: Path, target: str | None = None) -> BuildResult:
        result = await self._batch(game_dir, TARGETS.get(target or "windows", "BuildWindows"), "export", 3600)
        if result.ok:
            result.artifacts = ["build/"]
        return result
