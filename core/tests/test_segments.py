from ruojing.runtime.segments import SEGMENTS, segment_progress


def task(role, status, **extra):
    return dict(id=f"{role}-{status}", role=role, status=status, **extra)


def run(status, tasks, **extra):
    return dict(status=status, phase="tasks", tasks=tasks, **extra)


def statuses(progress):
    return {name: progress["segments"][name]["status"] for name in SEGMENTS}


def test_completed_team_run_passes_all_segments():
    progress = segment_progress(run("completed", [
        task("web_engineer", "completed"),
        task("qa", "completed", qa={"passed": True}),
    ]))
    assert statuses(progress) == dict(plan="passed", build="passed", verify="passed", deliver="passed")
    assert progress["passed"] == 4 and progress["furthest"] == "deliver"


def test_budget_stop_during_build_keeps_plan_and_marks_rest_unreached():
    progress = segment_progress(run("incomplete", [
        task("web_engineer", "incomplete"),
        task("qa", "pending"),
    ], pause_reason="run_token_budget"))
    assert statuses(progress) == dict(plan="passed", build="failed", verify="not_reached", deliver="not_reached")
    assert progress["passed"] == 1 and progress["furthest"] == "plan"
    assert progress["stop_reason"] == "run_token_budget"
    assert progress["segments"]["build"] == dict(status="failed", completed=0, total=1)


def test_verifier_must_report_pass_not_just_finish():
    progress = segment_progress(run("incomplete", [
        task("web_engineer", "completed"),
        task("qa", "completed", qa={"passed": False}),
    ]))
    assert statuses(progress)["verify"] == "failed"
    assert progress["passed"] == 2


def test_later_segment_cannot_pass_after_earlier_failure():
    progress = segment_progress(run("incomplete", [
        task("web_engineer", "failed"),
        task("playtester", "completed", experience={"passed": True}),
    ]))
    assert statuses(progress)["verify"] == "not_reached"
    assert progress["passed"] == 1


def test_superseded_and_optional_skipped_tasks_are_excluded():
    progress = segment_progress(run("completed", [
        task("web_engineer", "failed", superseded=True),
        task("web_engineer", "completed"),
        task("artist", "skipped", optional=True, termination_reason="capability_unavailable",
             requires_capabilities=["image"], fallback="本地素材"),
    ]))
    assert progress["segments"]["build"] == dict(status="passed", completed=1, total=1)
    assert statuses(progress)["verify"] == "not_applicable"
    assert progress["passed"] == 3


def test_run_without_tasks_fails_plan_once_finished():
    assert statuses(segment_progress(run("failed", [])))["plan"] == "failed"
    assert statuses(segment_progress(run("planning", [])))["plan"] == "not_reached"


def test_legacy_record_without_phase_stays_unknown():
    progress = segment_progress({"status": "completed", "tasks": []})
    assert progress["passed"] is None and progress["furthest"] is None
    assert all(value is None for value in progress["segments"].values())


def test_does_not_mutate_run():
    record = run("incomplete", [task("web_engineer", "running")])
    before = repr(record)
    segment_progress(record)
    assert repr(record) == before
