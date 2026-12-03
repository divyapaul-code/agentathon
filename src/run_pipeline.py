"""Run one stored procedure through the sql- agents end to end.

Analyzer -> reviewers (parallel) -> Synthesizer -> Verifier
(-> one Synthesizer + Verifier retry if the Verifier does not say PASS).

Usage:
  python src/run_pipeline.py --sp data/sp_performance.sql --schema data/schema.sql --out out/
  python src/run_pipeline.py --sp data/sp_security.sql --schema data/schema.sql --reviewers security

Nothing here connects to a database. The rewrite in the report is a proposal only.
Run src/agents.py once first so the agents and the vector store exist.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import threading
from datetime import datetime
from pathlib import Path

from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential

from config import load_config

REVIEWER_AGENTS = {
    "performance": "sql-performance",
    "security": "sql-security",
    "maintainability": "sql-maintainability",
}


class PipelineError(RuntimeError):
    pass


class Usage:
    """Thread-safe per-call and total token counter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.calls: list[dict] = []

    def add(self, label: str, usage) -> None:
        row = {
            "call": label,
            "input": getattr(usage, "input_tokens", 0) or 0,
            "output": getattr(usage, "output_tokens", 0) or 0,
            "total": getattr(usage, "total_tokens", 0) or 0,
        }
        with self._lock:
            self.calls.append(row)
        print(f"  [{label}] tokens in={row['input']} out={row['output']} total={row['total']}")

    def totals(self) -> dict:
        return {k: sum(c[k] for c in self.calls) for k in ("input", "output", "total")}


def number_lines(sql: str) -> str:
    return "\n".join(f"{i:04d}: {line}" for i, line in enumerate(sql.splitlines(), start=1))


def call_agent(client, agent: str, text: str, max_tokens: int, usage: Usage, label: str) -> str:
    print(f"-> {label} ({agent})")
    r = client.responses.create(
        input=text,
        max_output_tokens=max_tokens,
        extra_body={"agent_reference": {"name": agent, "type": "agent_reference"}},
    )
    if r.usage is not None:
        usage.add(label, r.usage)
    if r.status != "completed":
        reason = getattr(r.incomplete_details, "reason", None) if r.incomplete_details else None
        err = getattr(r.error, "message", None) if r.error else None
        hint = " Raise MAX_OUTPUT_TOKENS and re-run." if reason == "max_output_tokens" else ""
        raise PipelineError(f"{label}: response status '{r.status}'"
                            f" (reason: {reason or err or 'unknown'}).{hint}")
    return r.output_text


def parse_json(text: str):
    """Parse model JSON output, tolerating ```json fences. Returns None on failure."""
    cleaned = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text.strip())
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        return None


def verdict(text: str) -> str:
    for line in text.splitlines():
        token = line.strip().strip("*#` ").upper()
        if token:
            return "PASS" if token.startswith("PASS") else "FAIL"
    return "FAIL"


def save(run_dir: Path, name: str, text: str) -> None:
    parsed = parse_json(text)
    if parsed is not None:
        (run_dir / f"{name}.json").write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    else:
        (run_dir / f"{name}.md").write_text(text, encoding="utf-8")


def section(title: str, body: str) -> str:
    return f"### {title}\n{body.strip()}\n"


async def run(args, cfg, client) -> int:
    sp_path, schema_path = Path(args.sp), Path(args.schema)
    sp_numbered = number_lines(sp_path.read_text(encoding="utf-8"))
    schema = schema_path.read_text(encoding="utf-8")
    base_input = section("Schema", schema) + "\n" + section("Procedure (with line numbers)", sp_numbered)

    run_dir = Path(args.out) / datetime.now().strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    usage = Usage()
    max_tokens = cfg.max_output_tokens

    # 1. Analyzer
    analysis = call_agent(client, "sql-analyzer", base_input, max_tokens, usage, "analyzer")
    save(run_dir, "01_analyzer", analysis)
    review_input = base_input + "\n" + section("Analyzer summary", analysis)

    # 2. Reviewers in parallel
    async def review(key: str) -> tuple[str, str | None]:
        try:
            out = await asyncio.to_thread(call_agent, client, REVIEWER_AGENTS[key], review_input,
                                          max_tokens, usage, key)
        except Exception as exc:  # noqa: BLE001 - skip this reviewer, keep the others
            skipped[key] = reviewer_error(key, exc, run_dir)
            return key, None
        return key, out

    skipped: dict = {}
    results = await asyncio.gather(*(review(k) for k in args.reviewers))
    findings = {}
    for key, out in results:
        if out is None:
            continue
        save(run_dir, f"02_{key}", out)
        parsed = parse_json(out)
        if parsed is None:
            print(f"  warning: {key} output is not valid JSON; passing raw text on.")
        findings[key] = parsed if parsed is not None else out

    if not findings:
        raise PipelineError("All reviewers failed: " + "; ".join(skipped.values()))
    synth_input = (review_input + "\n"
                   + section("Reviewer findings (JSON)", json.dumps(findings, indent=2))
                   + skipped_note(skipped))

    # 3. Synthesizer -> Verifier, at most one retry
    attempts = 2
    for attempt in range(1, attempts + 1):
        synthesis = call_agent(client, "sql-synthesizer", synth_input, max_tokens, usage,
                               f"synthesizer#{attempt}")
        save(run_dir, f"03_synthesizer_{attempt}", synthesis)
        verify_input = (base_input + "\n" + section("Analyzer summary of original behaviour", analysis)
                        + "\n" + section("Proposed rewrite and findings", synthesis))
        verification = call_agent(client, "sql-verifier", verify_input, max_tokens, usage,
                                  f"verifier#{attempt}")
        save(run_dir, f"04_verifier_{attempt}", verification)
        result = verdict(verification)
        print(f"  verifier verdict: {result}")
        if result == "PASS" or attempt == attempts:
            break
        synth_input = (synth_input + "\n"
                       + section("Previous synthesis (rejected)", synthesis) + "\n"
                       + section("Verifier comments to address", verification))

    # 4. Report
    totals = usage.totals()
    report = build_report(sp_path.name, args.reviewers, result, attempt, synthesis, verification,
                          usage, skipped)
    (run_dir / "report.md").write_text(report, encoding="utf-8")
    (run_dir / "usage.json").write_text(json.dumps({"calls": usage.calls, "totals": totals},
                                                   indent=2), encoding="utf-8")

    print(f"\nTotal tokens: input={totals['input']} output={totals['output']} total={totals['total']}")
    print(f"Verdict: {result}. Report: {run_dir / 'report.md'}")
    return 0 if result == "PASS" else 2


def reviewer_error(key: str, exc: Exception, run_dir: Path) -> str:
    """Log a failed reviewer and return a short error string. The run continues without it."""
    error = f"{key}: {type(exc).__name__}: {str(exc)[:300]}"
    print(f"  WARNING: reviewer skipped -> {error}")
    (run_dir / f"02_{key}_error.txt").write_text(error + "\n", encoding="utf-8")
    return error


def skipped_note(skipped: dict) -> str:
    if not skipped:
        return ""
    return "\n" + section("Reviewers skipped (failed)",
                          "These reviewers failed, so their area was NOT reviewed: "
                          + ", ".join(skipped) + ". List this coverage gap under Open questions.")


def build_report(sp_name: str, reviewers: list[str], result: str, attempts: int,
                 synthesis: str, verification: str, usage: Usage,
                 skipped: dict | None = None) -> str:
    totals = usage.totals()
    skipped = skipped or {}
    warning = ([f"> **Warning: reviewer(s) skipped after an error: {', '.join(skipped)}.** "
                "Their area was not reviewed. Errors: " + "; ".join(skipped.values()), ""]
               if skipped else [])
    return "\n".join([
        f"# SQL Modernization report: {sp_name}",
        "",
        f"- Generated: {datetime.now().isoformat(timespec='seconds')}",
        f"- Reviewers: {', '.join(reviewers)}",
        f"- Verifier verdict: **{result}** (attempts: {attempts})",
        f"- Tokens: input {totals['input']}, output {totals['output']}, total {totals['total']}",
        "",
        "> **Human approval required.** The rewrite below is *proposed*. It has not been "
        "executed against any database. A qualified engineer must review and test it before use.",
        "",
        *warning,
        "## Synthesis",
        "",
        synthesis.strip(),
        "",
        "## Verification",
        "",
        verification.strip(),
        "",
        "## Token usage",
        "",
        "| Call | Input | Output | Total |",
        "|---|---|---|---|",
        *[f"| {c['call']} | {c['input']} | {c['output']} | {c['total']} |" for c in usage.calls],
        f"| **total** | {totals['input']} | {totals['output']} | {totals['total']} |",
        "",
    ])


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Run the SQL Modernization agent pipeline on one procedure.")
    p.add_argument("--sp", required=True, help="Path to the stored procedure .sql file")
    p.add_argument("--schema", required=True, help="Path to the schema .sql file")
    p.add_argument("--out", default="out", help="Output folder (default: out/)")
    p.add_argument("--reviewers", default="performance,security,maintainability",
                   help="Comma-separated subset of: performance,security,maintainability")
    args = p.parse_args(argv)
    args.reviewers = [r.strip() for r in args.reviewers.split(",") if r.strip()]
    bad = [r for r in args.reviewers if r not in REVIEWER_AGENTS]
    if bad or not args.reviewers:
        p.error(f"Unknown or empty reviewers: {bad}. Choose from {', '.join(REVIEWER_AGENTS)}.")
    for path in (args.sp, args.schema):
        if not Path(path).is_file():
            p.error(f"File not found: {path}")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)
    cfg = load_config()
    with DefaultAzureCredential() as credential, \
            AIProjectClient(endpoint=cfg.project_endpoint, credential=credential) as project:
        client = project.get_openai_client()
        try:
            return asyncio.run(run(args, cfg, client))
        except PipelineError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1


if __name__ == "__main__":
    sys.exit(main())
