from ruojing.runtime.failures import refresh
from ruojing.runtime.review import run_review_results, task_review_results


def test_peer_review_result_keeps_finding_linked_to_frozen_file_revision():
    task = dict(id="review_src", role="architect", status="completed",
        peer_review={"policy": {"id": "api", "reviewer_role": "architect"}},
        peer_review_report={"passed": False, "summary": "接口错误", "files": {"src/api.js": "rev-1"},
            "issues": [{"severity": "blocker", "path": "src/api.js", "line": 17,
                        "detail": "请求参数名称与生产者提交的接口契约不一致"}]})
    run = dict(id="run_review", tasks=[task])

    task["review_results"] = task_review_results(run, task)
    result = run_review_results(run)[0]
    finding = result["findings"][0]
    source = next(ref for ref in result["evidence_refs"] if ref["kind"] == "source_file")
    assert result["source"] == "peer_review" and result["decision"] == "failed"
    assert source["path"] == finding["path"] == "src/api.js"
    assert source["revision"] == "rev-1" and source["task_id"] == "review_src"
    assert source["id"] in finding["evidence_ref_ids"]


def test_missing_qa_report_is_unverified_and_failure_index_links_source_evidence():
    task = dict(id="qa_1", role="qa", status="incomplete", error="测试环境未启动",
        qa={"passed": False, "summary": "未通过", "revision": "rev-2", "issues": [
            {"severity": "major", "owner": "engineer", "path": "src/main.js", "line": 8,
             "detail": "重开时旧的计分状态仍然保留"}]})
    run = dict(id="run_qa", tasks=[task])
    task["review_results"] = task_review_results(run, task)
    evidence = refresh(run)
    issue = next(item for item in evidence["issues"] if item["kind"] == "acceptance")
    observation = issue["observations"][0]
    assert task["review_results"][0]["decision"] == "failed"
    assert observation["review_result_id"] == task["review_results"][0]["id"]
    assert any(ref["path"] == "src/main.js" and ref["revision"] == "rev-2"
               for ref in observation["evidence_refs"])

    missing = dict(id="qa_2", role="qa", status="incomplete", error="模型请求超时")
    unverified = task_review_results(run, missing)[0]
    assert unverified["decision"] == "unverified"
