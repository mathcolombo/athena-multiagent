import json
import subprocess
from pathlib import Path

import pytest

from orchestrator.demands import Demand
from orchestrator.flows import RunAborted, Supervisor
from orchestrator.gates import GateDecision, ScriptedGates
from orchestrator.platform import CiResult, PullRequest
from orchestrator.runner import AgentResult
from orchestrator.tracing import Trace

STORY = (
    "# H\n\nRegra: RN-01\n\nCenário: ok\n\n## Tasks\n\n"
    "### T1: contrato\nCenários: ok\nPronto quando: x\n\n"
    "### T2: rota\nCenários: ok\nPronto quando: y\n\n## Questões em aberto\n"
)
REJECT = GateDecision("rejected", "faltou caso", "rev", 1.0, 2.0, "qualidade_codigo", "ambos")


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/healthcheck.py").write_text("print('ok')\n")
    (tmp_path / "scripts/ci.sh").write_text("pytest services/catalog/tests -q\n")
    (tmp_path / "scripts/deploy_homolog.sh").write_text('mkdir -p .pilot && echo "$1" >> .pilot/deploy.log\n')
    (tmp_path / "services/catalog/tests").mkdir(parents=True)
    (tmp_path / "services/catalog/mod.py").write_text("VALUE = 1\n")
    (tmp_path / "docs/backlog").mkdir(parents=True)
    (tmp_path / ".gitignore").write_text(".pilot/\n__pycache__/\n.pytest_cache/\n.coverage\n")
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = ["services/catalog"]\naddopts = "--import-mode=importlib"\n')
    git(tmp_path, "init", "-b", "main")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-m", "base")
    git(tmp_path, "checkout", "-b", "work")
    return tmp_path


class FakePlatform:
    name = "fake"
    base_ref = "main"

    def __init__(self, ci=(True,), merged=(True,)):
        self.ci = list(ci)
        self.merged = list(merged)
        self.tags = []
        self.comments = []

    def prepare_base(self): ...
    def open_pr(self, worktree, branch, title, body): return PullRequest(1, "url", branch)
    def push(self, worktree, branch): ...
    def wait_ci(self, worktree, pr, service): return CiResult(self.ci.pop(0) if self.ci else True, "log")
    def is_merged(self, worktree, pr): return self.merged.pop(0) if self.merged else True
    def complete_review(self, worktree, pr): ...
    def review_comments(self, worktree, pr): return ""
    def sync_merged(self, worktree): ...
    def tag_release(self, worktree, tag): self.tags.append(tag)
    def comment_issue(self, worktree, number, body): self.comments.append((number, body))


class FakeRunner:
    """Simula os agentes escrevendo arquivos no worktree."""

    def __init__(self, repo, test_body="import mod\n\ndef test_ok():\n    assert getattr(mod, 'VALUE{n}', None) == {n}\n"):
        self.repo = repo
        self.test_body = test_body
        self.calls = []
        self.prompts = []
        self.errors = {}

    async def __call__(self, spec, prompt, service, worktree, visual_changes=False):
        self.calls.append(spec.name)
        self.prompts.append(prompt)
        n = self.calls.count(spec.name)
        if spec.name in self.errors:
            return AgentResult(spec.name, "", True, self.errors[spec.name], 0.0)
        if spec.name == "requisitos":
            (worktree / "docs/backlog/D-1.md").write_text(STORY)
        elif spec.name == "codigo":
            with (worktree / "services/catalog/mod.py").open("a") as module:
                module.write(f"VALUE{n} = {n}\n")
        elif spec.name == "testes":
            (worktree / f"services/catalog/tests/test_mod_{n}.py").write_text(self.test_body.replace("{n}", str(n)))
        elif spec.name == "deploy":
            (worktree / ".pilot").mkdir(exist_ok=True)
            (worktree / ".pilot/deploy_report.md").write_text("STATUS: OK\n")
        return AgentResult(spec.name, "ok", False, "success", 0.1)


def build(repo, tmp_path_factory, cycle="feature", gates=None, platform=None, runner=None):
    trace_path = tmp_path_factory.mktemp("trace") / "t.jsonl"
    runner = runner or FakeRunner(repo)
    platform = platform or FakePlatform()
    supervisor = Supervisor(
        demand=Demand("D-1", "catalog", cycle, "título", "corpo"),
        run_id="r1",
        worktree=repo,
        branch="work",
        trace=Trace(trace_path, "r1", demand="D-1", flow="catalog", cycle=cycle),
        platform=platform,
        gates=gates or ScriptedGates(),
        runner=runner,
        artifacts_dir=trace_path.parent / "artifacts",
    )
    return supervisor, runner, platform, trace_path


def events(path, kind):
    return [e for e in map(json.loads, path.read_text().splitlines()) if e["event"] == kind]


async def test_feature_passes_all_gates_in_order(repo, tmp_path_factory):
    supervisor, runner, platform, trace = build(repo, tmp_path_factory)

    assert await supervisor.run() == "completed"
    assert [e["gate"] for e in events(trace, "gate_decision")] == ["G3", "G5", "G7"]
    assert runner.calls == ["requisitos", "codigo", "testes", "codigo", "testes", "deploy"]
    assert platform.tags == ["release/r1"]


async def test_feature_commits_each_task_separately(repo, tmp_path_factory):
    supervisor, runner, _, trace = build(repo, tmp_path_factory)

    await supervisor.run()

    log = subprocess.run(["git", "log", "--format=%s", "main..HEAD"], cwd=repo, capture_output=True, text=True).stdout
    assert log.splitlines() == ["feat(catalog): T2 rota", "feat(catalog): T1 contrato"]
    assert [t["id"] for t in events(trace, "tasks_planned")[0]["tasks"]] == ["T1", "T2"]
    assert [e["task"] for e in events(trace, "task_finished")] == ["T1", "T2"]
    assert "somente a task T1" in runner.prompts[1] and "somente a task T2" in runner.prompts[3]


async def test_story_without_tasks_goes_back_to_refinement(repo, tmp_path_factory):
    class NoTasks(FakeRunner):
        async def __call__(self, spec, prompt, service, worktree, visual_changes=False):
            result = await super().__call__(spec, prompt, service, worktree)
            if spec.name == "requisitos":
                (worktree / "docs/backlog/D-1.md").write_text("Regra: RN-01\nCenário: ok\n")
            return result

    supervisor, runner, _, trace = build(repo, tmp_path_factory, runner=NoTasks(repo))

    with pytest.raises(RunAborted):
        await supervisor.run()
    assert runner.calls == ["requisitos"] * 3
    assert "nenhuma task" in events(trace, "failure")[0]["description"]


def test_pr_body_closes_demand_issue(repo, tmp_path_factory):
    supervisor, _, _, _ = build(repo, tmp_path_factory)
    supervisor.demand = Demand("D-1", "catalog", "feature", "título", "corpo", issue=7)

    assert "Closes #7" in supervisor._pr_body()


def deploy_calls(repo):
    log = repo / ".pilot/deploy.log"
    return log.read_text().split() if log.exists() else []


async def test_approved_release_keeps_environment_running(repo, tmp_path_factory):
    supervisor, _, _, _ = build(repo, tmp_path_factory)

    assert await supervisor.run() == "completed"
    assert "down" not in deploy_calls(repo)


async def test_g5_waits_for_merge_without_new_gate_decision(repo, tmp_path_factory):
    supervisor, _, _, trace = build(repo, tmp_path_factory, platform=FakePlatform(merged=(False, False, True)))

    assert await supervisor.run() == "completed"
    assert [e["gate"] for e in events(trace, "gate_decision")] == ["G3", "G5", "G7"]
    assert len(events(trace, "merge_pending")) == 2
    assert not events(trace, "failure")


def test_visual_decisions_follow_interface_section(repo, tmp_path_factory):
    supervisor, _, _, _ = build(repo, tmp_path_factory)
    assert "sem alterar layout" in supervisor.demand_block

    supervisor.demand = Demand("D-1", "catalog", "feature", "t", "corpo", interface="Ícone de alerta ao lado do estoque")
    assert "<interface>\nÍcone de alerta ao lado do estoque\n</interface>" in supervisor.demand_block
    assert "sem alterar layout" not in supervisor.demand_block


async def test_g3_decision_and_story_are_commented_on_issue(repo, tmp_path_factory):
    reject = GateDecision("rejected", "faltou cenário de exceção", "Ana (PO)", 1.0, 3.0, "outra")
    gates = ScriptedGates([reject])
    supervisor, _, platform, trace = build(repo, tmp_path_factory, gates=gates)
    supervisor.demand = Demand("D-1", "catalog", "feature", "título", "corpo", issue=9)

    assert await supervisor.run() == "completed"
    rejected, approved = platform.comments[:2]
    assert rejected[0] == 9 and "reprovada" in rejected[1] and "faltou cenário de exceção" in rejected[1]
    assert "Ana (PO)" in rejected[1] and "### T1: contrato" not in rejected[1]
    assert "aprovada" in approved[1] and "### T1: contrato" in approved[1]
    assert len(events(trace, "issue_commented")) == 2


async def test_new_business_rule_is_shown_and_recorded_at_g3(repo, tmp_path_factory):
    (repo / "docs/regras-de-negocio.md").write_text("| RN-01 | x |\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", "regras"], cwd=repo, check=True)

    class WithRule(FakeRunner):
        async def __call__(self, spec, prompt, service, worktree, visual_changes=False):
            if spec.name == "requisitos":
                (worktree / "docs/regras-de-negocio.md").write_text("| RN-01 | x |\n| RN-02 | nova |\n")
            return await super().__call__(spec, prompt, service, worktree, visual_changes)

    supervisor, _, platform, _ = build(repo, tmp_path_factory, runner=WithRule(repo))
    supervisor.demand = Demand("D-1", "catalog", "feature", "título", "corpo", issue=9)

    assert await supervisor.run() == "completed"
    assert "+| RN-02 | nova |" in platform.comments[0][1]


async def test_failing_suite_goes_back_to_agents_before_commit(repo, tmp_path_factory):
    class FixesOnSecondTry(FakeRunner):
        fixes = []

        async def __call__(self, spec, prompt, service, worktree, visual_changes=False):
            if "suíte de testes" in prompt:
                self.fixes.append(spec.name)
                (worktree / "services/catalog/tests/test_broken.py").unlink(missing_ok=True)
                return AgentResult(spec.name, "corrigido", False, "success", 0.1)
            result = await super().__call__(spec, prompt, service, worktree, visual_changes)
            if spec.name == "testes" and self.calls.count("testes") == 1:
                (worktree / "services/catalog/tests/test_broken.py").write_text("def test_x():\n    assert False\n")
            return result

    supervisor, runner, _, trace = build(repo, tmp_path_factory, runner=FixesOnSecondTry(repo))

    assert await supervisor.run() == "completed"
    assert [e["passed"] for e in events(trace, "suite_result")][:2] == [False, True]
    assert runner.fixes == ["codigo"]
    assert events(trace, "failure")[0]["category"] == "suite_vermelha"


async def test_ci_fix_without_changes_stops_immediately(repo, tmp_path_factory):
    class Blocked(FakeRunner):
        async def __call__(self, spec, prompt, service, worktree, visual_changes=False):
            if "A CI falhou" in prompt:
                self.calls.append(spec.name)
                return AgentResult(spec.name, "a causa está fora da minha área", False, "success", 0.1)
            return await super().__call__(spec, prompt, service, worktree, visual_changes)

    supervisor, _, _, trace = build(repo, tmp_path_factory, runner=Blocked(repo), platform=FakePlatform(ci=(False, False, False)))

    with pytest.raises(RunAborted):
        await supervisor.run()
    assert len(events(trace, "ci_result")) == 1
    blocked = [e for e in events(trace, "failure") if e["category"] == "correcao_bloqueada"]
    assert blocked[0]["description"] == "a causa está fora da minha área"


async def test_bug_cycle_skips_requirements(repo, tmp_path_factory):
    supervisor, runner, _, trace = build(repo, tmp_path_factory, cycle="bug")

    assert await supervisor.run() == "completed"
    assert runner.calls == ["codigo", "testes", "deploy"]
    assert [e["gate"] for e in events(trace, "gate_decision")] == ["G5", "G7"]
    assert events(trace, "regression_check")[0]["failed_on_base"] is True


async def test_tautological_regression_test_is_rejected(repo, tmp_path_factory):
    runner = FakeRunner(repo, test_body="def test_ok():\n    assert 1 == 1\n")
    supervisor, _, _, trace = build(repo, tmp_path_factory, cycle="bug", runner=runner)

    with pytest.raises(RunAborted):
        await supervisor.run()
    assert events(trace, "failure")[0]["category"] == "teste_tautologico"


async def test_test_without_assertion_is_rejected(repo, tmp_path_factory):
    runner = FakeRunner(repo, test_body="def test_ok():\n    pass\n")
    supervisor, _, _, trace = build(repo, tmp_path_factory, runner=runner)

    with pytest.raises(RunAborted):
        await supervisor.run()
    assert "testes sem asserção" in events(trace, "quality_check")[0]["problems"][0]


async def test_g5_rejection_reruns_agents_and_counts(repo, tmp_path_factory):
    approve = GateDecision("approved", "", "rev", 1.0, 1.0)
    gates = ScriptedGates([approve, REJECT, approve, approve])
    supervisor, runner, _, trace = build(repo, tmp_path_factory, gates=gates)

    assert await supervisor.run() == "completed"
    assert runner.calls.count("codigo") == 3
    assert [e["decision"] for e in events(trace, "gate_decision") if e["gate"] == "G5"] == ["rejected", "approved"]
    assert events(trace, "failure")[0]["category"] == "qualidade_codigo"


async def test_ci_failure_sends_log_to_code_agent(repo, tmp_path_factory):
    supervisor, runner, _, trace = build(repo, tmp_path_factory, platform=FakePlatform(ci=(False, True)))

    assert await supervisor.run() == "completed"
    assert runner.calls.count("codigo") == 3
    assert [e["passed"] for e in events(trace, "ci_result")] == [False, True]


async def test_g7_rejection_does_not_release(repo, tmp_path_factory):
    approve = GateDecision("approved", "", "rev", 1.0, 1.0)
    gates = ScriptedGates([approve, approve, REJECT])
    supervisor, _, platform, trace = build(repo, tmp_path_factory, gates=gates)

    assert await supervisor.run() == "rolled_back"
    assert platform.tags == []
    assert events(trace, "rollback")
    assert deploy_calls(repo) == ["down"]


async def test_budget_exhaustion_aborts_with_category(repo, tmp_path_factory):
    runner = FakeRunner(repo)
    runner.errors["codigo"] = "error_max_budget_usd"
    supervisor, _, _, trace = build(repo, tmp_path_factory, runner=runner)

    with pytest.raises(RunAborted):
        await supervisor.run()
    assert events(trace, "failure")[0]["category"] == "limite_execucao"


async def test_out_of_scope_file_blocks_commit(repo, tmp_path_factory):
    class Rogue(FakeRunner):
        async def __call__(self, spec, prompt, service, worktree, visual_changes=False):
            result = await super().__call__(spec, prompt, service, worktree)
            if spec.name == "testes":
                (worktree / "scripts/rogue.sh").write_text("x")
            return result

    supervisor, _, _, trace = build(repo, tmp_path_factory, runner=Rogue(repo))

    with pytest.raises(RunAborted):
        await supervisor.run()
    assert events(trace, "failure")[0]["category"] == "violacao_escopo"


async def test_resume_deploy_runs_only_the_final_stage(repo, tmp_path_factory):
    supervisor, runner, platform, trace = build(repo, tmp_path_factory)

    assert await supervisor.resume_deploy("rolled_back") == "completed"
    assert runner.calls == ["deploy"]
    assert events(trace, "deploy_resumed")[0]["previous_status"] == "rolled_back"
    assert [e["gate"] for e in events(trace, "gate_decision")] == ["G7"]
    assert platform.tags == ["release/r1"]


async def test_authentication_failure_is_explained(repo, tmp_path_factory):
    class LoggedOut(FakeRunner):
        async def __call__(self, spec, prompt, service, worktree, visual_changes=False):
            return AgentResult(spec.name, "Failed to authenticate: login expired", True, "success", 0.0)

    supervisor, _, _, trace = build(repo, tmp_path_factory, runner=LoggedOut(repo))

    with pytest.raises(RunAborted, match="ANTHROPIC_API_KEY"):
        await supervisor.run()
    assert events(trace, "failure")[0]["category"] == "autenticacao"
