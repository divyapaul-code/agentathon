"""SQL Modernization as a Microsoft Agent Framework workflow.

Replaces the Foundry portal workflow (retired 1 Dec 2026 per the azure-ai-projects SDK).
Each step is a workflow executor that calls an existing Foundry prompt agent (sql-*)
created by src/agents.py:

    analyzer --fan-out--> performance | security | maintainability --fan-in--> synthesizer
    synthesizer --> verifier --(FAIL, at most one retry)--> synthesizer
    verifier --(PASS or retry used)--> output report

Usage:
  python src/workflow.py --sp data/sp_performance.sql --schema data/schema.sql --out out/
  python src/workflow.py --sp data/sp_security.sql --schema data/schema.sql --reviewers security
  python src/workflow.py --diagram docs/workflow.md     # write the Mermaid diagram only, no Azure calls

Nothing here connects to a database. The rewrite in the report is a proposal only.
"""
import argparse
import asyncio
import json
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent_framework import Executor, WorkflowBuilder, WorkflowContext, WorkflowViz, handler

from run_pipeline import (REVIEWER_AGENTS, PipelineError, Usage, build_report, call_agent,
                          number_lines, parse_json, reviewer_error, save, section,
                          skipped_note, verdict)

MAX_ATTEMPTS = 2  # first synthesis + one retry


# ---------------------------------------------------------------- messages

@dataclass
class Runtime:
    """Per-run resources shared by the executors (not sent in messages: messages are copied)."""
    client: object
    max_tokens: int
    usage: Usage
    run_dir: Path
    markdown_output: bool = False  # DevUI: yield the report text instead of FinalReport
    skipped: dict = field(default_factory=dict)  # reviewer -> error, for reviewers that failed


@dataclass
class Job:
    """Plain run data, carried through every message."""
    sp_name: str
    reviewers: list
    base_input: str
    analysis: str = ""


@dataclass
class ReviewRequest:
    job: Job
    review_input: str


@dataclass
class ReviewResult:
    job: Job
    reviewer: str
    findings: object  # parsed JSON list, or raw text if the agent returned invalid JSON
    error: str | None = None  # set when the reviewer failed and was skipped


@dataclass
class SynthesisResult:
    job: Job
    synth_input: str
    synthesis: str
    attempt: int


@dataclass
class RetryRequest:
    job: Job
    synth_input: str
    attempt: int


@dataclass
class FinalReport:
    verdict: str
    attempts: int
    report_path: str
    totals: dict = field(default_factory=dict)


async def ask(rt: Runtime, agent: str, text: str, label: str) -> str:
    """Call a Foundry agent without blocking the event loop (lets reviewers run in parallel)."""
    return await asyncio.to_thread(call_agent, rt.client, agent, text, rt.max_tokens, rt.usage, label)


# ---------------------------------------------------------------- executors

class AnalyzerExecutor(Executor):
    def __init__(self, rt: Runtime) -> None:
        super().__init__(id="sql-analyzer")
        self.rt = rt

    @handler
    async def run(self, job: Job, ctx: WorkflowContext[ReviewRequest]) -> None:
        job.analysis = await ask(self.rt, "sql-analyzer", job.base_input, "analyzer")
        save(self.rt.run_dir, "01_analyzer", job.analysis)
        review_input = job.base_input + "\n" + section("Analyzer summary", job.analysis)
        await ctx.send_message(ReviewRequest(job=job, review_input=review_input))


class ReviewerExecutor(Executor):
    def __init__(self, rt: Runtime, key: str) -> None:
        super().__init__(id=REVIEWER_AGENTS[key])
        self.rt = rt
        self.key = key

    @handler
    async def run(self, req: ReviewRequest, ctx: WorkflowContext[ReviewResult]) -> None:
        try:
            out = await ask(self.rt, REVIEWER_AGENTS[self.key], req.review_input, self.key)
        except Exception as exc:  # noqa: BLE001 - skip this reviewer, keep the others
            error = reviewer_error(self.key, exc, self.rt.run_dir)
            await ctx.send_message(ReviewResult(job=req.job, reviewer=self.key, findings=None,
                                                error=error))
            return
        save(self.rt.run_dir, f"02_{self.key}", out)
        parsed = parse_json(out)
        if parsed is None:
            print(f"  warning: {self.key} output is not valid JSON; passing raw text on.")
        await ctx.send_message(ReviewResult(job=req.job, reviewer=self.key,
                                            findings=parsed if parsed is not None else out))


class SynthesizerExecutor(Executor):
    def __init__(self, rt: Runtime) -> None:
        super().__init__(id="sql-synthesizer")
        self.rt = rt

    async def _synthesize(self, job: Job, synth_input: str, attempt: int,
                          ctx: WorkflowContext[SynthesisResult]) -> None:
        synthesis = await ask(self.rt, "sql-synthesizer", synth_input, f"synthesizer#{attempt}")
        save(self.rt.run_dir, f"03_synthesizer_{attempt}", synthesis)
        await ctx.send_message(SynthesisResult(job=job, synth_input=synth_input,
                                               synthesis=synthesis, attempt=attempt))

    @handler
    async def merge(self, results: list[ReviewResult], ctx: WorkflowContext[SynthesisResult]) -> None:
        job = results[0].job
        self.rt.skipped = {r.reviewer: r.error for r in results if r.error}
        findings = {r.reviewer: r.findings for r in results if not r.error}
        if not findings:
            raise PipelineError("All reviewers failed: " + "; ".join(self.rt.skipped.values()))
        synth_input = (job.base_input + "\n" + section("Analyzer summary", job.analysis) + "\n"
                       + section("Reviewer findings (JSON)", json.dumps(findings, indent=2))
                       + skipped_note(self.rt.skipped))
        await self._synthesize(job, synth_input, 1, ctx)

    @handler
    async def retry(self, req: RetryRequest, ctx: WorkflowContext[SynthesisResult]) -> None:
        await self._synthesize(req.job, req.synth_input, req.attempt, ctx)


class VerifierExecutor(Executor):
    def __init__(self, rt: Runtime) -> None:
        super().__init__(id="sql-verifier")
        self.rt = rt

    @handler
    async def run(self, res: SynthesisResult,
                  ctx: WorkflowContext[RetryRequest, FinalReport | str]) -> None:
        job = res.job
        verify_input = (job.base_input + "\n"
                        + section("Analyzer summary of original behaviour", job.analysis) + "\n"
                        + section("Proposed rewrite and findings", res.synthesis))
        verification = await ask(self.rt, "sql-verifier", verify_input, f"verifier#{res.attempt}")
        save(self.rt.run_dir, f"04_verifier_{res.attempt}", verification)
        result = verdict(verification)
        print(f"  verifier verdict: {result}")

        if result != "PASS" and res.attempt < MAX_ATTEMPTS:
            synth_input = (res.synth_input + "\n"
                           + section("Previous synthesis (rejected)", res.synthesis) + "\n"
                           + section("Verifier comments to address", verification))
            await ctx.send_message(RetryRequest(job=job, synth_input=synth_input,
                                                attempt=res.attempt + 1))
            return

        report = build_report(job.sp_name, job.reviewers, result, res.attempt,
                              res.synthesis, verification, self.rt.usage, self.rt.skipped)
        path = self.rt.run_dir / "report.md"
        path.write_text(report, encoding="utf-8")
        totals = self.rt.usage.totals()
        (self.rt.run_dir / "usage.json").write_text(
            json.dumps({"calls": self.rt.usage.calls, "totals": totals}, indent=2), encoding="utf-8")
        if self.rt.markdown_output:
            await ctx.yield_output(report)
            return
        await ctx.yield_output(FinalReport(verdict=result, attempts=res.attempt,
                                           report_path=str(path), totals=totals))


# ---------------------------------------------------------------- build + run

def build_workflow(reviewer_keys: list, rt: Runtime | None = None, intake: Executor | None = None):
    """Build the graph. `intake` is an optional first step (used by DevUI) that turns
    a simple text input into a Job and sends it to the analyzer."""
    analyzer = AnalyzerExecutor(rt)
    reviewers = [ReviewerExecutor(rt, k) for k in reviewer_keys]
    synthesizer = SynthesizerExecutor(rt)
    verifier = VerifierExecutor(rt)
    builder = WorkflowBuilder(
        name="sql-modernization",
        description="Analyzer -> parallel reviewers -> Synthesizer -> Verifier (one retry).",
        start_executor=intake or analyzer, output_from=[verifier], max_iterations=20)
    if intake is not None:
        builder.add_edge(intake, analyzer)
    return (
        builder
        .add_fan_out_edges(analyzer, reviewers)
        .add_fan_in_edges(reviewers, synthesizer)
        .add_edge(synthesizer, verifier)
        .add_edge(verifier, synthesizer, condition=lambda m: isinstance(m, RetryRequest))
        .build()
    )


def write_diagram(path: str, reviewer_keys: list) -> None:
    mermaid = WorkflowViz(build_workflow(reviewer_keys)).to_mermaid()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("# SQL Modernization workflow\n\nGenerated by `python src/workflow.py "
                          f"--diagram {path}`.\n\n```mermaid\n{mermaid}\n```\n", encoding="utf-8")
    print(f"Diagram written to {path}")


async def run_workflow(args, client, max_tokens: int) -> FinalReport:
    sp_path = Path(args.sp)
    base_input = (section("Schema", Path(args.schema).read_text(encoding="utf-8")) + "\n"
                  + section("Procedure (with line numbers)",
                            number_lines(sp_path.read_text(encoding="utf-8"))))
    run_dir = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    rt = Runtime(client=client, max_tokens=max_tokens, usage=Usage(), run_dir=run_dir)
    job = Job(sp_name=sp_path.name, reviewers=args.reviewers, base_input=base_input)

    result = await build_workflow(args.reviewers, rt).run(job)
    outputs = result.get_outputs()
    if not outputs:
        raise PipelineError(f"Workflow ended without a report (state: {result.get_final_state()}).")
    return outputs[-1]


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Run the SQL Modernization workflow (Agent Framework).")
    p.add_argument("--sp", help="Path to the stored procedure .sql file")
    p.add_argument("--schema", help="Path to the schema .sql file")
    p.add_argument("--out", default="out", help="Output folder (default: out/)")
    p.add_argument("--reviewers", default="performance,security,maintainability",
                   help="Comma-separated subset of: performance,security,maintainability")
    p.add_argument("--diagram", metavar="PATH", help="Write the Mermaid diagram to PATH and exit")
    args = p.parse_args(argv)
    args.reviewers = [r.strip() for r in args.reviewers.split(",") if r.strip()]
    bad = [r for r in args.reviewers if r not in REVIEWER_AGENTS]
    if bad or not args.reviewers:
        p.error(f"Unknown or empty reviewers: {bad}. Choose from {', '.join(REVIEWER_AGENTS)}.")
    if not args.diagram:
        for name in ("sp", "schema"):
            path = getattr(args, name)
            if not path or not Path(path).is_file():
                p.error(f"--{name} is required and must be an existing file")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    if args.diagram:
        write_diagram(args.diagram, args.reviewers)
        return 0

    from azure.ai.projects import AIProjectClient
    from azure.identity import DefaultAzureCredential

    from config import load_config

    cfg = load_config()
    with DefaultAzureCredential() as credential, \
            AIProjectClient(endpoint=cfg.project_endpoint, credential=credential) as project:
        client = project.get_openai_client()
        try:
            final = asyncio.run(run_workflow(args, client, cfg.max_output_tokens))
        except PipelineError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
    t = final.totals
    print(f"\nTotal tokens: input={t['input']} output={t['output']} total={t['total']}")
    print(f"Verdict: {final.verdict} (attempts: {final.attempts}). Report: {final.report_path}")
    return 0 if final.verdict == "PASS" else 2


if __name__ == "__main__":
    sys.exit(main())
