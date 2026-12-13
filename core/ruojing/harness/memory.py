"""Deterministic recall weights and paired selection diagnostics."""
from collections import Counter


HISTORY_LIMIT = 128


def priority(confidence: float, confirmation_freshness: float, references: int) -> float:
    popularity = min(1.0, max(0, references) / 8)
    return 0.65 * confidence + 0.25 * confirmation_freshness + 0.10 * popularity


def reference_counts(history):
    counts = Counter()
    for references in history.values():
        counts.update(references.items())
    return counts


def has_sample(report):
    return (isinstance(report, dict) and report.get("version") == "hybrid-v1"
            and all(isinstance(report.get(key), list) for key in ("classic", "hybrid"))
            and bool(report["classic"] or report["hybrid"])
            and all(type(report.get(key)) is bool for key in ("reordered", "changed_set"))
            and type(report.get("correction_delta")) is int)


def compare(classic, hybrid, *, applied):
    def selection(rows):
        return [item["id"] for item in rows if item.get("scope") != "global"]

    baseline, candidate = selection(classic), selection(hybrid)
    return dict(version="hybrid-v1", applied=applied, classic=baseline, hybrid=candidate,
                reordered=baseline != candidate, changed_set=set(baseline) != set(candidate),
                common=len(set(baseline) & set(candidate)),
                correction_delta=sum(row["kind"] == "correction" and row.get("scope") != "global" for row in hybrid)
                - sum(row["kind"] == "correction" and row.get("scope") != "global" for row in classic))
