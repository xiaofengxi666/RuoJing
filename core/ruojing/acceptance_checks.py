"""Read-only acceptance checks against versioned files and verified browser reports."""
import json
import math
import re

from .paths import filesystem_path, portable_path_parts, sensitive_project_file
from .playtesting import PlayAssertion, expectation_holds, is_controlled_visual, scenario_key
from .preview import ordinary_file


FILE_METHODS = {"json_valid", "json_keys", "asset_refs_valid"}
MAX_JSON_BYTES = 1_048_576
MAX_JSON_DEPTH = 64
MAX_ASSET_REFS = 512


class CheckLimit(ValueError):
    pass


def check_path(path: str):
    path.encode("utf-8")
    parts = portable_path_parts(path, context="验收文件：")
    if any(part.startswith(".") for part in parts) or sensitive_project_file(path):
        raise ValueError("验收文件不能是隐藏或敏感文件")


def validate_assertion(expect: PlayAssertion):
    value = expect.value
    if expect.source == "state" and any(not key.strip() for key in expect.path.split(".")):
        raise ValueError("固定断言需要非空的状态字段路径")
    if (isinstance(value, str) and len(value) > 240) or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError("固定断言的值限 240 字符或有限数字")
    if expect.operator in {"changed", "unchanged"}:
        if value is not None:
            raise ValueError("变化断言不能指定 value")
    elif value is None:
        raise ValueError("固定断言需要明确的 value")
    elif expect.operator in {"greater_than", "less_than"} and type(value) not in (int, float):
        raise ValueError("大小比较需要数字 value")
    elif expect.operator == "contains" and not (isinstance(value, str) and value):
        raise ValueError("包含断言需要非空字符串")
    elif expect.source == "text" and not isinstance(value, str):
        raise ValueError("文本断言需要字符串 value")


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 对象有重复键")
    return result


def _finite_number(text):
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("JSON 不能包含非有限数字")
    return number


def _parse_json(data):
    if len(data) > MAX_JSON_BYTES:
        raise CheckLimit(f"超过 JSON 验收上限 {MAX_JSON_BYTES} 字节")
    text = data.decode("utf-8-sig")
    depth, quoted = 0, False
    for match in re.finditer(r'\\.|["{}\[\]]', text):
        token = match.group()
        if token == '"':
            quoted = not quoted
        elif not quoted and len(token) == 1:
            depth += 1 if token in "[{" else -1
            if depth > MAX_JSON_DEPTH:
                raise CheckLimit(f"JSON 嵌套超过 {MAX_JSON_DEPTH} 层")
    return json.loads(text, object_pairs_hook=_unique_object, parse_constant=_finite_number, parse_float=_finite_number)


def _asset_paths(document, field):
    nodes = [document]
    for key in field.split("."):
        children = []
        for node in nodes:
            if key == "*" and isinstance(node, (list, dict)) and node:
                if len(children) + len(node) > MAX_ASSET_REFS:
                    raise CheckLimit(f"资源引用超过 {MAX_ASSET_REFS} 项上限")
                children.extend(node.values() if isinstance(node, dict) else node)
            elif key != "*" and isinstance(node, dict) and key in node:
                children.append(node[key])
            else:
                raise ValueError(f"{field} 缺少字段 {key} 或集合为空")
        nodes = children
    for index, value in enumerate(nodes, 1):
        if not isinstance(value, str) or not value or len(value) > 240:
            raise ValueError(f"{field} 第 {index} 项不是有效资源路径")
        path = value.removeprefix("res://").removeprefix("./")
        try:
            check_path(path)
        except ValueError:
            raise ValueError(f"{field} 第 {index} 项不是工程内的相对路径") from None
        yield path


def _check_file(root, files, criterion):
    path = criterion["path"]
    if path not in files:
        return "failed", f"当前版本缺少文件：{path}", []
    evidence = [path]
    try:
        with filesystem_path(ordinary_file(root, path)).open("rb") as stream:
            document = _parse_json(stream.read(MAX_JSON_BYTES + 1))
        detail = "JSON 语法有效"
        if criterion["method"] == "json_keys":
            if not isinstance(document, dict):
                raise ValueError("JSON 顶层不是对象")
            missing = [key for key in criterion["keys"] if key not in document]
            if missing:
                raise ValueError("缺少顶层键：" + "、".join(missing)[:600])
            detail = f"已核对 {len(criterion['keys'])} 个顶层键"
        elif criterion["method"] == "asset_refs_valid":
            paths = list(_asset_paths(document, criterion["field"]))
            missing = [name for name in paths if name not in files]
            if missing:
                raise ValueError(f"{criterion['field']} 缺少 {len(missing)} 个资源引用：" + "、".join(missing[:3]))
            detail = f"{criterion['field']} 的 {len(paths)} 个资源引用均存在"
            evidence.extend(list(dict.fromkeys(paths))[:8])
        return "passed", f"{path}：{detail}", evidence
    except (OSError, RecursionError):
        return "unverified", f"{path} 无法读取或 JSON 嵌套过深", evidence
    except CheckLimit as error:
        return "unverified", f"{path}：{error}", evidence
    except UnicodeDecodeError:
        return "failed", f"{path} 不是有效的 UTF-8", evidence
    except json.JSONDecodeError as error:
        return "failed", f"{path}：JSON 语法错误（行 {error.lineno}，列 {error.colno}）", evidence
    except ValueError as error:
        return "failed", f"{path}：{error}"[:1200], evidence


def matches_assertion(expect, actual):
    if not actual or not expect.keys() <= actual.keys():
        return False
    return scenario_key(expect) == scenario_key({key: actual[key] for key in expect})


def check_playtest(criterion, devices, reports):
    """A frozen predicate must occur in both the scenario and its observed step."""
    identity, expect = criterion["id"], criterion["expect"]
    passed, failed, evidence = set(), set(), []
    for report in reports:
        device = report["device"]
        if device not in devices or is_controlled_visual(report):
            continue
        steps = (report.get("scenario") or {}).get("steps", [])
        for check in report["checks"]:
            if check.get("criterion_id") != identity or not matches_assertion(expect, check):
                continue
            index = check.get("step")
            if type(index) is not int or not 0 <= index < len(steps):
                continue
            declared = steps[index].get("expect") or {}
            if declared.get("criterion_id") != identity or not matches_assertion(expect, declared):
                continue
            if not report.get("report_url") or not report.get("screenshots") or "actual" not in check:
                continue
            evidence.append(report["report_url"])
            if (report["ok"] and check.get("passed") is True and
                    expectation_holds(expect["operator"], expect["value"], check["actual"], check.get("previous"),
                                      previous_null=check.get("source") == "state" and "previous" in check
                                      and check.get("previous_null") is True)):
                passed.add(device)
            else:
                failed.add(device)
    missing = set(devices) - passed
    if failed:
        status, detail = "failed", "固定试玩断言未通过：" + ", ".join(sorted(failed))
    elif missing:
        status, detail = "unverified", "缺少匹配固定断言的有效试玩证据：" + ", ".join(sorted(missing))
    else:
        status, detail = "passed", "固定试玩断言已通过：" + ", ".join(sorted(passed))
    return status, detail, list(dict.fromkeys(evidence))


def declarative_results(storage, pid, contract, revision, verified_reports):
    results = {}
    files = None
    for criterion in contract["criteria"]:
        if criterion["method"] in FILE_METHODS:
            if files is None:
                files = set(storage.revision_files(pid, authoring_only=False))
            status, detail, evidence = _check_file(storage.game_dir(pid), files, criterion)
        elif criterion.get("expect"):
            status, detail, evidence = check_playtest(criterion, contract["web_coverage"]["devices"], verified_reports)
        else:
            continue
        results[criterion["id"]] = dict(criterion, revision=revision, status=status, detail=detail, evidence=evidence)
    return results
