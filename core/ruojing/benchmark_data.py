"""Locate benchmark inputs in a checkout, desktop bundle, or installed wheel."""
from importlib.metadata import distribution
from pathlib import Path


def benchmark_directory():
    base = Path(__file__).resolve().parents[1]
    for folder in (base / "benchmarks", base / "share/ruojing/benchmarks"):
        if (folder / "web-v1.json").is_file():
            return folder
    package = distribution("ruojing-core")
    for file in package.files or ():
        if file.as_posix().endswith("share/ruojing/benchmarks/web-v1.json"):
            return Path(package.locate_file(file)).resolve().parent
    raise FileNotFoundError("安装包缺少评测题集，请重新安装 ruojing-core")
