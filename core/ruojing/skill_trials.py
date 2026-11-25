"""Durable results for the independent arms of a Skill evaluation."""
import hashlib
import json

from .benchmark_snapshot import file_hash
from .paths import filesystem_path
from .storage import _write_json


class TrialCalls:
    """Each dispatch is durable before the provider can receive it."""
    def __init__(self, directory):
        self.path = directory / "calls.json"
        self.calls = []
        _write_json(self.path, self.calls)

    def start(self, call):
        self.calls.append({**call, "status": "pending"})
        _write_json(self.path, self.calls)

    def finish(self, call):
        self.calls[call["request_number"] - 1] = dict(call)
        _write_json(self.path, self.calls)


def prior_usage(output, key):
    attempt, calls = 1, []
    while (folder := trial_directory(output, key, attempt)).exists():
        # A missing journal can also be a damaged previous attempt. Never assume zero spend.
        path = filesystem_path(folder / "calls.json")
        if path.is_file():
            previous = json.loads(path.read_text("utf-8"))
            for index, call in enumerate(previous, 1):
                if call.get("request_number") != index:
                    raise ValueError("题组请求记录不连续")
                calls.append({**call, "attempt": attempt})
        else:
            calls.append(dict(attempt=attempt, status="pending"))
        attempt += 1
    known = all(call.get("status") in {"completed", "rejected"} and all(
        type(call.get(k)) is int and call[k] >= 0 for k in ("prompt_tokens", "completion_tokens")) for call in calls)
    return attempt, calls, sum(c["prompt_tokens"] + c["completion_tokens"] for c in calls) if known else None


def trial_totals(row, prior_calls, prior_tokens):
    """Keep the last run's detailed metrics intact and account for all attempts separately."""
    requests = row.get("model_requests")
    if type(requests) is not int or any(c["status"] == "pending" for c in prior_calls):
        requests = None
    else:
        requests += len(prior_calls)
    usage = row.get("usage", {})
    tokens = None
    if prior_tokens is not None and row.get("usage_complete") and all(
            type(usage.get(k)) is int and usage[k] >= 0 for k in ("prompt_tokens", "completion_tokens")):
        tokens = prior_tokens + usage["prompt_tokens"] + usage["completion_tokens"]
    return dict(model_requests=requests, total_tokens=tokens)


def artifact_digest(directory):
    """Bind the result to its isolated project, reports and screenshots, including filenames."""
    root = filesystem_path(directory)
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError("评测产物包含目录外引用，无法冻结")
        if path.is_file():
            digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
            digest.update(bytes.fromhex(file_hash(path)))
    return digest.hexdigest()


def trial_directory(output, key, attempt):
    case, repetition, arm = key
    return output / (f"{case}-{repetition}-{arm}" + (f"-attempt-{attempt}" if attempt > 1 else ""))


def receipt_path(output, key):
    case, repetition, arm = key
    return output / "checkpoints" / f"{case}-{repetition}-{arm}.json"


def commit_trial(output, key, attempt, plan_sha, row):
    directory = trial_directory(output, key, attempt)
    _write_json(directory / "result.json", row)
    # Install the receipt last. A crash before the cumulative report is written
    # can still recover this completed trial without another model call.
    _write_json(receipt_path(output, key), dict(plan_sha=plan_sha, attempt=attempt,
                artifact_sha=artifact_digest(directory)))


def completed_trials(output, report, *, record_view=None):
    records = []
    previously_reported = {(row["case"], row["repetition"], row["arm"]): row for row in report["records"]}
    if len(previously_reported) != len(report["records"]) or not previously_reported.keys() <= set(map(tuple, report["expected"])):
        raise ValueError("已报告的题组重复或不在本轮计划中")
    for key in map(tuple, report["expected"]):
        path = receipt_path(output, key)
        if not path.is_file():
            if key in previously_reported:
                raise ValueError("已完成题组缺少完成凭据")
            continue
        receipt = json.loads(path.read_text("utf-8"))
        attempt = receipt.get("attempt")
        if receipt.get("plan_sha") != report["plan_sha"] or type(attempt) is not int or attempt < 1:
            raise ValueError("题组与本轮实验条件不符")
        directory = trial_directory(output, key, attempt)
        if artifact_digest(directory) != receipt.get("artifact_sha"):
            raise ValueError("已完成题组的工程或验收产物已改变")
        row = json.loads(filesystem_path(directory / "result.json").read_text("utf-8"))
        if (row.get("case"), row.get("repetition"), row.get("arm")) != key:
            raise ValueError("题组明细与完成凭据不符")
        if record_view is not None:
            row = record_view(row)
        if key in previously_reported and row != previously_reported[key]:
            raise ValueError("题组明细与完成凭据不符")
        records.append(row)
    return records
