"""Filesystem-only Windows extended paths, without changing stored or displayed locations."""
import os
from pathlib import Path, PurePosixPath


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
