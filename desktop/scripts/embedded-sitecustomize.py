"""Use Windows extended paths for imports in the isolated embedded interpreter."""
import os
import sys


def _import_path(path):
    if not os.path.isabs(path) or path.startswith(("\\\\?\\", "\\\\.\\")):
        return path
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


sys.path[:] = [_import_path(path) for path in sys.path]
