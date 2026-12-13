"""Read-only projections of native task accounting, independent of storage and transports."""


def task_steps(tasks):
    counts = [task.get("steps") for task in tasks if task.get("status") != "skipped" or task.get("started_at")]
    if not counts or any(type(value) is not int or value < 0 for value in counts):
        return None
    return sum(counts)


def status_snapshot(*, step, max_steps, phase, progress_calls, estimated, window, chars, char_budget,
                    usage, output, output_limit, remaining_seconds, budget, steps):
    budget_keys = ("limit", "used", "reserved", "remaining", "cost_weighted")
    return dict(step=step, max_steps=max_steps, remaining_steps=max(0, max_steps - step),
                phase=phase, progress_calls=progress_calls,
                context=dict(estimated_tokens=estimated, window_tokens=window or None,
                             used_percent=round(100 * estimated / window, 2) if window else None,
                             chars=chars, char_budget=char_budget),
                task=dict(prompt_tokens=usage["prompt_tokens"], completion_tokens=usage["completion_tokens"],
                          charged_output_tokens=output, output_limit=output_limit,
                          remaining_output_tokens=max(0, output_limit - output),
                          remaining_seconds=max(0, int(remaining_seconds))),
                run_budget={key: budget[key] for key in budget_keys if key in budget} if budget and budget["limit"] else None,
                plan=dict(total=len(steps), unfinished=sum(row["status"] != "completed" for row in steps),
                          blocked=sum(row["status"] == "blocked" for row in steps)))
