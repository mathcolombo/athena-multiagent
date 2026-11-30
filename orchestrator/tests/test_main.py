from orchestrator.__main__ import deploy_resumable


def test_resume_requires_merged_pr_and_no_release():
    assert "não foi mesclado" in deploy_resumable([{"event": "run_started"}])
    assert deploy_resumable([{"event": "pr_merged"}, {"event": "rollback"}]) is None
    assert "já teve a virada" in deploy_resumable([{"event": "pr_merged"}, {"event": "release"}])
