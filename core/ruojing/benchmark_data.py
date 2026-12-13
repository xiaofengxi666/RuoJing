"""Locate benchmark inputs in a checkout, desktop bundle, or installed wheel."""
from importlib.metadata import distribution
from pathlib import Path
from urllib.parse import urlsplit


GRID_MEMORY_CASES = frozenset({"fix-restart", "fix-mobile-layout"})
GRID_RUNTIME_FEATURES = ("inspect_run_status", "memory_hybrid", "memory_shadow")
GRID_MEMORIES = (
    ("correction", "新一局重开必须把步数清零，不能直接沿用上一局。"),
    ("correction", "触屏操作区域至少 44×44 CSS 像素，不要缩小按钮。"),
    ("decision", "保留桌面和手机的同一套胜负规则。"),
    ("decision", "开始后方向键与触屏共用移动逻辑。"),
    ("decision", "结算后可以重开，位置和计步器同步复位。"),
    ("decision", "手机竖屏布局不产生横向溢出。"),
    ("decision", "操作区在首屏，保留所有方向按钮。"),
    ("decision", "桌面布局保持居中，规则说明使用中文。"),
    ("decision", "现有视觉风格使用星空背景。"),
    ("decision", "游戏边界与获胜状态不得改变。"),
)


def valid_grid_selection(row):
    selection = row.get("memory_fixture_selection")
    return (isinstance(selection, list) and bool(selection) and len(selection) == row.get("memory_recalled")
            and all(type(index) is int and 1 <= index <= len(GRID_MEMORIES) for index in selection)
            and len(selection) == len(set(selection)))


def model_credentials(path: Path, *, default_v1=False):
    fields = {"RJ_TEST_URL": "base_url", "RJ_TEST_KEY": "api_key", "RJ_TEST_MODEL": "model"}
    config = {}
    for line in path.read_text("utf-8-sig").splitlines():
        name, sep, value = line.strip().partition("=")
        field = fields.get(name.strip())
        if field and sep:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
                value = value[1:-1]
            if field in config or not value.strip():
                raise ValueError("模型配置有空值或重复字段")
            config[field] = value.strip()
    if len(config) != len(fields):
        raise ValueError("请配置 RJ_TEST_URL、RJ_TEST_MODEL、RJ_TEST_KEY")
    endpoint = urlsplit(config["base_url"])
    if not endpoint.hostname or "@" in endpoint.netloc or endpoint.query or endpoint.fragment:
        raise ValueError("请提供不含凭据和查询参数的模型基础地址")
    if endpoint.scheme != "https" and not (
            endpoint.scheme == "http" and endpoint.hostname in {"localhost", "127.0.0.1", "::1"}):
        raise ValueError("请使用 HTTPS 或本机模型服务")
    if default_v1 and not endpoint.path.strip("/"):
        config["base_url"] = config["base_url"].rstrip("/") + "/v1"
    return config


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
