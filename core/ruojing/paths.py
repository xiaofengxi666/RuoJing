"""Filesystem-only Windows extended paths, without changing stored or displayed locations."""
import os
import re
from pathlib import Path, PurePosixPath, PureWindowsPath


def portable_path_parts(name: str, *, context: str = "") -> list[str]:
    """Validate a slash-delimited relative path before resolving it on the host."""
    if not isinstance(name, str) or len(name) > 2000 or re.search(r'[\\:<>"|?*\x00-\x1f]', name):
        raise ValueError(f"{context}无效的文件名")
    parts = name.split("/")
    if any(part in {"", ".", ".."} or part.endswith((".", " ")) or PureWindowsPath(part).is_reserved()
           for part in parts):
        raise ValueError(f"{context}无效的文件路径")
    return parts


def host_path(value: str) -> Path:
    path = Path(value.strip().strip('"')).expanduser()
    if "\x00" in value or not path.is_absolute():
        raise ValueError("主机工具要求有效的绝对路径")
    if os.name == "nt" and (str(path).startswith(("\\\\.\\", "\\\\?\\")) or any(":" in part for part in path.parts[1:])):
        raise ValueError("主机工具不支持设备路径或替代数据流")
    return path.resolve()


def protected_host_file(path: Path, *stores: Path) -> bool:
    if sensitive_project_file(path.name) and path.name.lower() not in {".env.example", ".env.sample", ".env.template"}:
        return True
    library = Path(__file__).resolve().parent
    protected_dirs = [store.parent / "harnesses" for store in stores] + [library / "roles"]
    protected_files = [item for store in stores for item in (store, store.with_suffix(".tmp"))]
    protected_files.extend([library / "lifecycle.json", library / "runtime" / "hooks.py"])
    for candidate in {Path(os.path.abspath(path)), path.resolve()}:
        if any(candidate.is_relative_to(folder.resolve()) for folder in protected_dirs):
            return True
        for protected in protected_files:
            if candidate == protected.resolve():
                return True
            try:
                if candidate.samefile(protected):
                    return True
            except (FileNotFoundError, NotADirectoryError):
                pass
    return False


def sensitive_project_file(name: str) -> bool:
    path = PurePosixPath(name)
    return (any(part.lower().startswith(".env") for part in path.parts)
            or path.name.lower() in {"credentials.json", "secrets.json", "id_rsa", "id_ed25519"}
            or path.suffix.lower() in {".pem", ".key", ".p12", ".pfx", ".keystore"})


def filesystem_path(path: Path) -> Path:
    """Use the Windows long-path namespace at I/O boundaries, including UNC shares.

    Callers still validate project containment before conversion. This changes neither
    filenames nor permissions and does not require a machine-wide registry setting.
    """
    path = Path(path)
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith("\\\\?\\"):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)
