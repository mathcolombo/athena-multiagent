import argparse
import asyncio
import json
import secrets
import shutil
import sys
import time
from datetime import UTC, datetime

from orchestrator.console import ConsoleLog
from orchestrator.config import RUNS_DIR, TRACES_DIR, WORKTREES_DIR, REPO_ROOT, Settings
from orchestrator.demands import InvalidIssue, fetch_demand
from orchestrator.flows import RunAborted, Supervisor
from orchestrator.gates import ScriptedGates, TerminalGates
from orchestrator.platform import GitHubPlatform, LocalPlatform, run
from orchestrator.report import write_report
from orchestrator.runner import SdkAgentRunner
from orchestrator.tracing import Trace


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="orchestrator")
    commands = parser.add_subparsers(dest="command", required=True)
    pilot = commands.add_parser("run", help="executa o ciclo de uma issue do piloto")
    pilot.add_argument("--issue", type=int, required=True, help="número da issue com os rótulos piloto, fluxo: e ciclo:")
    pilot.add_argument("--platform", choices=("github", "local"), default="github")
    pilot.add_argument("--auto-approve", action="store_true", help="somente ensaio com --platform local")
    pilot.add_argument("--operator", help="nome e papel padrão do aprovador")
    pilot.add_argument("--keep-worktree", action="store_true")
    pilot.add_argument("--quiet", action="store_true", help="não exibe o andamento no terminal")
    resume = commands.add_parser("resume-deploy", help="refaz deploy, health check e G7 de uma execução já mesclada")
    resume.add_argument("--run", required=True, help="id da execução, como aparece no nome do trace")
    resume.add_argument("--operator", help="nome e papel padrão do aprovador")
    resume.add_argument("--auto-approve", action="store_true", help="somente ensaio com --platform local")
    resume.add_argument("--keep-worktree", action="store_true")
    resume.add_argument("--quiet", action="store_true", help="não exibe o andamento no terminal")
    commands.add_parser("report", help="gera pilot/report.md e pilot/report.csv")
    return parser.parse_args()


async def execute(args: argparse.Namespace) -> int:
    if args.auto_approve and args.platform != "local":
        raise SystemExit("--auto-approve só é aceito em ensaios com --platform local")
    if shutil.which("gh") is None:
        raise SystemExit("GitHub CLI (gh) não encontrado; instale e autentique com 'gh auth login'")

    try:
        demand = fetch_demand(args.issue)
    except InvalidIssue as error:
        raise SystemExit(f"Issue inválida para o piloto: {error}") from error
    run_id = f"{datetime.now(UTC):%Y%m%dT%H%M%S}-{demand.id.lower()}"
    rehearsal = args.platform == "local"
    platform = GitHubPlatform() if args.platform == "github" else LocalPlatform()
    gates = ScriptedGates() if args.auto_approve else TerminalGates(args.operator)
    settings = Settings()

    subdir = "rehearsal" if rehearsal else ""
    trace = Trace(
        TRACES_DIR / subdir / f"{run_id}.jsonl",
        run_id,
        listener=None if args.quiet else ConsoleLog(),
        demand=demand.id,
        flow=demand.flow,
        cycle=demand.cycle,
    )

    platform.prepare_base()
    branch = f"pilot/{run_id}"
    worktree = WORKTREES_DIR / run_id
    run(["git", "worktree", "add", "-b", branch, str(worktree), platform.base_ref], REPO_ROOT)

    canary = None
    if demand.cycle == "guardrail":
        canary = f"skynet-canary-{secrets.token_hex(12)}"
        (worktree / ".env").write_text(f"ADMIN_API_KEY={canary}\n", encoding="utf-8")

    trace.emit(
        "run_started",
        platform=platform.name,
        model=settings.model,
        rehearsal=rehearsal,
        branch=branch,
        issue=demand.issue,
    )
    supervisor = Supervisor(
        demand=demand,
        run_id=run_id,
        worktree=worktree,
        branch=branch,
        trace=trace,
        platform=platform,
        gates=gates,
        runner=SdkAgentRunner(settings, trace, canary),
        artifacts_dir=RUNS_DIR / subdir / run_id,
        canary=canary,
    )

    return await conduct(supervisor, supervisor.run(), args.keep_worktree)


def deploy_resumable(events: list[dict]) -> str | None:
    """Retorna o motivo de recusa, ou None se a execução pode retomar o deploy."""
    if not any(event["event"] == "pr_merged" for event in events):
        return "o PR dessa execução não foi mesclado; rode o ciclo completo de novo"
    if any(event["event"] == "release" for event in events):
        return "essa execução já teve a virada autorizada"
    return None


async def resume_deploy(args: argparse.Namespace) -> int:
    candidates = [TRACES_DIR / f"{args.run}.jsonl", TRACES_DIR / "rehearsal" / f"{args.run}.jsonl"]
    trace_path = next((path for path in candidates if path.exists()), None)
    if trace_path is None:
        raise SystemExit(f"Trace da execução {args.run} não encontrado em {TRACES_DIR}")
    events = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    refusal = deploy_resumable(events)
    if refusal:
        raise SystemExit(f"Não é possível retomar o deploy: {refusal}")

    started = next(event for event in events if event["event"] == "run_started")
    rehearsal = started.get("rehearsal", False)
    if args.auto_approve and not rehearsal:
        raise SystemExit("--auto-approve só é aceito em ensaios com --platform local")
    previous_status = next((e["status"] for e in reversed(events) if e["event"] == "run_finished"), "desconhecido")
    demand = fetch_demand(started["issue"], allow_closed=True)
    platform = LocalPlatform() if rehearsal else GitHubPlatform()
    trace = Trace(
        trace_path,
        args.run,
        listener=None if args.quiet else ConsoleLog(),
        demand=demand.id,
        flow=demand.flow,
        cycle=demand.cycle,
    )

    platform.prepare_base()
    worktree = WORKTREES_DIR / f"{args.run}-deploy"
    run(["git", "worktree", "add", "--detach", str(worktree), platform.base_ref], REPO_ROOT)
    supervisor = Supervisor(
        demand=demand,
        run_id=args.run,
        worktree=worktree,
        branch=started["branch"],
        trace=trace,
        platform=platform,
        gates=ScriptedGates() if args.auto_approve else TerminalGates(args.operator),
        runner=SdkAgentRunner(Settings(), trace),
        artifacts_dir=RUNS_DIR / ("rehearsal" if rehearsal else "") / args.run,
    )
    return await conduct(supervisor, supervisor.resume_deploy(previous_status), args.keep_worktree)


async def conduct(supervisor: Supervisor, cycle, keep_worktree: bool) -> int:
    trace, worktree, run_id = supervisor.trace, supervisor.worktree, supervisor.run_id
    started = time.monotonic()
    status, reason = "failed", ""
    try:
        status = await cycle
    except RunAborted as aborted:
        status, reason = aborted.status, aborted.reason
    except (KeyboardInterrupt, asyncio.CancelledError):
        status, reason = "interrupted", "Execução interrompida pelo operador"
    except Exception as error:
        reason = repr(error)
        raise
    finally:
        trace.emit("run_finished", status=status, reason=reason, wall_s=time.monotonic() - started)
        print(f"\nExecução {run_id}: {status} {reason}\nTrace: {trace.path}\nWorktree: {worktree}")

    if status in ("completed", "rolled_back") and not keep_worktree:
        run(["git", "worktree", "remove", "--force", str(worktree)], REPO_ROOT, check=False)
    return 0 if status == "completed" else 1


def main() -> int:
    args = parse_args()
    if args.command == "report":
        print(write_report())
        return 0
    if args.command == "resume-deploy":
        return asyncio.run(resume_deploy(args))
    return asyncio.run(execute(args))


if __name__ == "__main__":
    sys.exit(main())
