"""Per-request user price snapshots and currency-separated estimates, never a spending gate."""
from copy import deepcopy
from decimal import Decimal


def price_snapshot(config, model):
    endpoint = str(config.get("base_url") or "").rstrip("/")
    return next((deepcopy(row) for row in config.get("model_prices", ())
                 if row["model"] == model and row["base_url"].rstrip("/") == endpoint), None)


def estimate_call(call):
    rates = call.get("pricing")
    if not rates:
        return {"amount": None, "currency": None, "reason": "price_missing"}
    currency = rates["currency"]
    def unknown(reason):
        return {"amount": None, "currency": currency, "reason": reason}
    if (call.get("network_attempts") or 0) > 1:
        return unknown("request_unconfirmed")  # Earlier network attempts have no usage receipt.
    if call.get("status") != "completed":
        if call.get("http_status") and call.get("prompt_tokens") == call.get("completion_tokens") == 0:
            return {"amount": 0.0, "currency": currency, "reason": None}  # 服务端明确拒绝，未处理请求
        return unknown("request_unconfirmed")
    prompt, output = call.get("prompt_tokens"), call.get("completion_tokens")
    if any(type(value) is not int or value < 0 for value in (prompt, output)):
        return unknown("usage_missing")
    counts = {}
    for key, rate in (("cached_tokens", "cache_read"), ("cache_creation_tokens", "cache_write")):
        value = call.get(key)
        if value is None:
            if rates.get(rate) is not None:
                return unknown("cache_usage_missing")
            value = 0
        if type(value) is not int or value < 0:
            return unknown("usage_invalid")
        counts[rate] = value
    normal = prompt - sum(counts.values())
    if normal < 0:
        return unknown("usage_invalid")
    counts.update(input=normal, output=output)
    if any(count and rates.get(kind) is None for kind, count in counts.items()):
        return unknown("cache_price_missing")
    breakdown = {kind: float(Decimal(count) * Decimal(str(rates.get(kind) or 0)) / 1_000_000)
                 for kind, count in counts.items()}
    amount = sum(Decimal(str(value)) for value in breakdown.values())
    return {"amount": float(amount), "currency": currency, "reason": None, "breakdown": breakdown}


def cost_bucket():
    return {"currencies": {}, "unpriced_calls": 0, "reasons": {}}


def add_cost(target, call):
    estimate = estimate_call(call)
    if estimate["amount"] is None:
        target["unpriced_calls"] += 1
        reason = estimate["reason"]
        target["reasons"][reason] = target["reasons"].get(reason, 0) + 1
        return
    row = target["currencies"].setdefault(estimate["currency"], {"amount": 0, "calls": 0})
    row["amount"] = float(Decimal(str(row["amount"])) + Decimal(str(estimate["amount"])))
    row["calls"] += 1


def summarize_calls(calls):
    """Derive a currency-separated estimate from the frozen request records."""
    summary = cost_bucket()
    for call in calls:
        add_cost(summary, call)
    return summary
