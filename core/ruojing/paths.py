"""Filesystem-only Windows extended paths, without changing stored or displayed locations."""
import os
from pathlib import Path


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
