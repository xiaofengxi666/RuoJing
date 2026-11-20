"""Unreal Engine 5 C++ projects compiled with Build.bat and packaged with RunUAT BuildCookRun."""
import json
import re
import sys
from pathlib import Path

from ..config import find_executable
from .base import BuildResult, Engine, error_lines, run_process, write_if_missing

CANDIDATES = ["C:/Program Files/Epic Games/UE_5*/Engine/Binaries/Win64/UnrealEditor-Cmd.exe",
              "D:/Epic Games/UE_5*/Engine/Binaries/Win64/UnrealEditor-Cmd.exe",
              "D:/UnrealEngine*/Engine/Binaries/Win64/UnrealEditor-Cmd.exe"]


def _portable_candidates() -> list[str]:
    if sys.platform != "win32":
        return []
    from ctypes import windll
    from string import ascii_uppercase
    kernel = windll.kernel32
    drives = kernel.GetLogicalDrives()
    return [f"{letter}:/{layout}/Engine/Binaries/Win64/UnrealEditor-Cmd.exe"
            for index, letter in enumerate(ascii_uppercase) if drives & (1 << index) and kernel.GetDriveTypeW(f"{letter}:\\") == 3
            for layout in ("UE/UE_5*", "UE/UE5*/UE_5*")]


def _editor_hint(path: Path) -> Path:
    if not path.is_dir():
        return path
    editor = path / "UnrealEditor-Cmd.exe"
    return editor if editor.is_file() else path / "Engine/Binaries/Win64/UnrealEditor-Cmd.exe"


def _module(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]", "", name)
    return cleaned if cleaned[:1].isalpha() else "RuoJing" + cleaned


class UnrealEngine(Engine):
    id = "unreal"
    name = "Unreal Engine 5"
    guide_file = "unreal.md"
    asset_root = "Content/Imported"

    def executable(self) -> str | None:
        configured = self.settings.get("engines.unreal_path", "")
        return find_executable(configured, "UE_EDITOR_CMD", ["UnrealEditor-Cmd"], CANDIDATES + _portable_candidates(),
                               resolve_hint=_editor_hint)

    def engine_root(self) -> Path | None:
        exe = self.executable()
        return Path(exe).parents[3] if exe else None

    def availability(self) -> tuple[bool, str]:
        exe = self.executable()
        return (True, exe) if exe else (False, "未找到 Unreal Engine 5（需安装 UE5 与 Visual Studio C++ 工具链），可生成工程但无法构建")

    def _name(self, game_dir: Path, project: dict | None = None) -> str:
        existing = next(game_dir.glob("*.uproject"), None)
        return existing.stem if existing else _module(project["name"] if project else "RuoJingGame")

    def scaffold(self, game_dir: Path, project: dict) -> None:
        name = self._name(game_dir, project)
        write_if_missing(game_dir / f"{name}.uproject", json.dumps(
            {"FileVersion": 3, "EngineAssociation": "5.4", "Category": "", "Description": project.get("description", ""),
             "Modules": [{"Name": name, "Type": "Runtime", "LoadingPhase": "Default"}]}, indent=2))
        src = game_dir / "Source"
        for target, kind in ((name, "Game"), (name + "Editor", "Editor")):
            write_if_missing(src / f"{target}.Target.cs", f"""using UnrealBuildTool;

public class {target}Target : TargetRules
{{
    public {target}Target(TargetInfo Target) : base(Target)
    {{
        Type = TargetType.{kind};
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
        ExtraModuleNames.Add("{name}");
    }}
}}
""")
        write_if_missing(src / name / f"{name}.Build.cs", f"""using UnrealBuildTool;

public class {name} : ModuleRules
{{
    public {name}(ReadOnlyTargetRules Target) : base(Target)
    {{
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PublicDependencyModuleNames.AddRange(new[] {{ "Core", "CoreUObject", "Engine", "InputCore", "EnhancedInput" }});
    }}
}}
""")
        write_if_missing(src / name / f"{name}.cpp", f'#include "Modules/ModuleManager.h"\n\n'
                                                     f'IMPLEMENT_PRIMARY_GAME_MODULE(FDefaultGameModuleImpl, {name}, "{name}");\n')
        write_if_missing(src / name / f"{name}GameMode.h", f"""#pragma once

#include "CoreMinimal.h"
#include "GameFramework/GameModeBase.h"
#include "{name}GameMode.generated.h"

UCLASS()
class A{name}GameMode : public AGameModeBase
{{
    GENERATED_BODY()
public:
    virtual void BeginPlay() override;
}};
""")
        write_if_missing(src / name / f"{name}GameMode.cpp", f"""#include "{name}GameMode.h"

void A{name}GameMode::BeginPlay()
{{
    Super::BeginPlay();
    UE_LOG(LogTemp, Display, TEXT("[RuoJing] {name} started"));
}}
""")
        write_if_missing(game_dir / "Config/DefaultEngine.ini",
                         f"[/Script/EngineSettings.GameMapsSettings]\nGlobalDefaultGameMode=/Script/{name}.{name}GameMode\n")
        write_if_missing(game_dir / ".gitignore", "Binaries/\nIntermediate/\nSaved/\nDerivedDataCache/\nbuild/\n")
        (game_dir / self.asset_root).mkdir(parents=True, exist_ok=True)

    def _batch_file(self, name: str) -> Path | None:
        root = self.engine_root()
        suffix = ".bat" if sys.platform == "win32" else ".sh"
        path = root / "Engine/Build/BatchFiles" / (name + suffix) if root else None
        return path if path and path.is_file() else None

    async def validate(self, game_dir: Path) -> BuildResult:
        build = self._batch_file("Build")
        if not build:
            return BuildResult(False, "validate", self.availability()[1])
        name = self._name(game_dir)
        code, log = await run_process([str(build), f"{name}Editor", "Win64", "Development",
                                       f"-Project={game_dir / (name + '.uproject')}", "-WaitMutex"], timeout=3600)
        errors = error_lines(log)
        return BuildResult(code == 0, "validate", ("\n".join(errors) + "\n\n" if errors else "") + log[-4000:])

    async def export(self, game_dir: Path, target: str | None = None) -> BuildResult:
        uat = self._batch_file("RunUAT")
        if not uat:
            return BuildResult(False, "export", self.availability()[1])
        name = self._name(game_dir)
        out = game_dir / "build" / "windows"
        code, log = await run_process([str(uat), "BuildCookRun", f"-project={game_dir / (name + '.uproject')}",
                                       "-noP4", "-platform=Win64", "-clientconfig=Development", "-build", "-cook",
                                       "-stage", "-pak", "-archive", f"-archivedirectory={out}", "-unattended"],
                                      timeout=7200)
        return BuildResult(code == 0, "export", log[-6000:], ["build/windows"] if code == 0 else [])
