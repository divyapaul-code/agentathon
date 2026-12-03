# Architecture (stub, to be expanded for the submission PDF)

## Problem
Modernizing legacy T-SQL is slow, risky and depends on a few experts. The system gives
consistent, evidence-based findings, a proposed rewrite and a verification report.
A human approves every change.

## Flow
1. **Input**: schema + stored procedure. The procedure gets line numbers (`NNNN: code`).
2. **sql-analyzer** summarises behaviour as JSON (parameters, outputs, tables, business rules).
3. **Reviewers in parallel** (`asyncio.gather` + `asyncio.to_thread`): `sql-performance`,
   `sql-security`, `sql-maintainability`. Each uses File Search over `standards.md` and returns
   JSON findings: `issue, severity, line, evidence, fix, rule_id`.
4. **sql-synthesizer** merges, de-duplicates, resolves conflicts and writes the proposed rewrite.
5. **sql-verifier** compares original and rewrite. First line `PASS`/`FAIL`. On `FAIL`, one
   retry of synthesizer + verifier with the verifier's comments.
6. **report.md** with findings, proposed T-SQL, verification and a human-approval notice.

## Agents and tools
| Agent | Tools | Output |
|---|---|---|
| sql-analyzer | none | JSON summary |
| sql-performance | File Search (`sql-standards`) | JSON findings |
| sql-security | File Search (`sql-standards`) | JSON findings |
| sql-maintainability | File Search (`sql-standards`) | JSON findings |
| sql-synthesizer | none | Markdown: findings table, rewrite, open questions |
| sql-verifier | none | PASS/FAIL + differences + human test list |

Agents are Foundry prompt agents created with `project.agents.create_version` and called
through the Responses API with an `agent_reference`.

## Grounding (RAG)
File Search over one vector store, `sql-standards`, holding `data/standards.md`. Rules have
IDs (`PERF-001` ...). Three decoy rules (partitioning, columnstore, Always Encrypted for card
numbers) do not apply to any sample and help measure false alarms. No Azure AI Search.

## Data
Synthetic only: an original AdventureWorks-style schema (5 tables) and three legacy procedures
with planted issues. `eval/answer_key.json` lists the planted issues with line numbers; it is
never given to an agent.

## Safety and cost
- No database connection; rewrites are "proposed" until a human tests them.
- `max_output_tokens` on every call; per-call and total token usage printed and saved.
- At most one verifier retry. No Web Search, Code Interpreter, AI Search or hosted compute.
- Config from environment variables; `.env` is gitignored.

## Phase 2 (planned, not built)
- Monitoring: tracing to Application Insights, filtered to `sql-` agents.
- Evaluation: recall, false alarms and rule-citation accuracy against the answer key;
  Foundry evaluators (groundedness, relevance); mini vs larger model for synthesizer/verifier.
- (Done early) Workflow: `src/workflow.py` uses Microsoft Agent Framework (`WorkflowBuilder`,
  fan-out/fan-in, conditional retry edge) because the SDK states Foundry portal workflows
  were retired on 1 Dec 2026. Diagram: `docs/workflow.md`.
