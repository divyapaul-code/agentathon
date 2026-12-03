"""Open the SQL Modernization workflow in Agent Framework DevUI (local web page).

DevUI draws the workflow graph and highlights each step live while it runs, with
every step's input and output. Each run calls the real sql- agents (costs tokens).

Usage:
  python src/devui.py                 # then open http://localhost:8080
  python src/devui.py --port 8090 --reviewers performance

In DevUI, pick "sql-modernization" and enter one of:
  performance | security | maintainability    (the sample procedures in data/)
  or a path to a .sql file, e.g. data/sp_performance.sql
Reports are also saved under out/<timestamp>/.
"""
import argparse
from datetime import datetime
from pathlib import Path

from agent_framework import Executor, WorkflowContext, handler

from config import REPO_ROOT
from run_pipeline import REVIEWER_AGENTS, Usage, number_lines, section
from workflow import Job, Runtime, build_workflow

SAMPLES = {k: REPO_ROOT / "data" / f"sp_{k}.sql" for k in REVIEWER_AGENTS}
SCHEMA = REPO_ROOT / "data" / "schema.sql"


class IntakeExecutor(Executor):
    """Turns the text typed in DevUI into a Job and starts a fresh output folder."""

    def __init__(self, rt: Runtime, reviewers: list, out_dir: Path) -> None:
        super().__init__(id="intake")
        self.rt, self.reviewers, self.out_dir = rt, reviewers, out_dir

    @handler
    async def run(self, procedure: str, ctx: WorkflowContext[Job]) -> None:
        text = procedure.strip()
        sp_path = SAMPLES.get(text.lower()) or (REPO_ROOT / text)
        if not sp_path.is_file():
            raise ValueError(f"Unknown procedure '{text}'. Use performance, security, "
                             "maintainability or a path to a .sql file in the repo.")
        # fresh counters and folder for each DevUI run
        self.rt.usage = Usage()
        self.rt.skipped = {}
        self.rt.run_dir = self.out_dir / datetime.now().strftime("%Y%m%d-%H%M%S")
        self.rt.run_dir.mkdir(parents=True, exist_ok=True)
        base_input = (section("Schema", SCHEMA.read_text(encoding="utf-8")) + "\n"
                      + section("Procedure (with line numbers)",
                                number_lines(sp_path.read_text(encoding="utf-8"))))
        print(f"DevUI run: {sp_path.name} -> {self.rt.run_dir}")
        await ctx.send_message(Job(sp_name=sp_path.name, reviewers=self.reviewers,
                                   base_input=base_input))


def make_workflow(client, max_tokens: int, reviewers: list, out_dir: Path):
    rt = Runtime(client=client, max_tokens=max_tokens, usage=Usage(), run_dir=out_dir,
                 markdown_output=True)
    return build_workflow(reviewers, rt, intake=IntakeExecutor(rt, reviewers, out_dir))


def main() -> None:
    p = argparse.ArgumentParser(description="Serve the workflow in Agent Framework DevUI.")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--reviewers", default="performance,security,maintainability")
    p.add_argument("--out", default="out")
    args = p.parse_args()
    reviewers = [r.strip() for r in args.reviewers.split(",") if r.strip()]
    if not reviewers or any(r not in REVIEWER_AGENTS for r in reviewers):
        p.error(f"Choose reviewers from {', '.join(REVIEWER_AGENTS)}.")

    from agent_framework.devui import serve
    from azure.ai.projects import AIProjectClient
    from azure.identity import DefaultAzureCredential

    from config import load_config

    cfg = load_config()
    credential = DefaultAzureCredential()
    project = AIProjectClient(endpoint=cfg.project_endpoint, credential=credential)
    workflow = make_workflow(project.get_openai_client(), cfg.max_output_tokens, reviewers,
                             Path(args.out))
    print(f"DevUI: open http://localhost:{args.port}  (Ctrl+C to stop)")
    # Loopback only, so no auth token is needed; Codespaces forwards the port to you.
    serve(entities=[workflow], host="127.0.0.1", port=args.port, auth_enabled=False)


if __name__ == "__main__":
    main()
