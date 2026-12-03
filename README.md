# SQL Modernization multi-agent system (Microsoft Foundry)

Reviews a legacy SQL Server stored procedure and proposes a modernized version.
Six Foundry prompt agents produce evidence-based findings, a proposed rewrite and a
verification report. A human must approve every rewrite: nothing here connects to a
database or runs SQL.

Built for the Microsoft Agent-a-Thon (Level 3 "Architect"). All data is synthetic.

## Flow

```mermaid
flowchart LR
    IN[SP + schema<br/>line-numbered] --> A[sql-analyzer]
    A --> P[sql-performance]
    A --> S[sql-security]
    A --> M[sql-maintainability]
    STD[(standards.md<br/>vector store<br/>sql-standards)] -. File Search .-> P
    STD -. File Search .-> S
    STD -. File Search .-> M
    P --> SY[sql-synthesizer]
    S --> SY
    M --> SY
    SY --> V[sql-verifier]
    V -- FAIL, one retry --> SY
    V -- PASS / final --> R[report.md<br/>human approval required]
```

File Search over `data/standards.md` is the RAG step. The three reviewers run in parallel.

| Agent | Tools | Job |
|---|---|---|
| `sql-analyzer` | none | JSON summary: purpose, parameters, outputs, tables, business rules, dependencies |
| `sql-performance` | File Search | Cursors, non-sargable filters, `SELECT *`, per-row logic, implicit conversions |
| `sql-security` | File Search | Dynamic SQL, injection, `EXEC(@sql)`, privilege elevation, sensitive columns, secrets |
| `sql-maintainability` | File Search | Deprecated syntax, error handling, transactions, magic numbers, naming, debug output |
| `sql-synthesizer` | none | Merge and de-duplicate findings, propose rewritten T-SQL, list open questions |
| `sql-verifier` | none | `PASS`/`FAIL`, behaviour differences, what a human must test |

## Repository layout

```
src/config.py         env config (never prints values)
src/agents.py         creates/reuses vector store and six agent versions (idempotent)
src/run_pipeline.py   runs one procedure end to end (plain asyncio)
src/workflow.py       same flow as a Microsoft Agent Framework workflow
src/devui.py          opens the workflow in Agent Framework DevUI (visual, live)
data/schema.sql       synthetic AdventureWorks-style schema
data/sp_*.sql         three legacy procedures with planted issues
data/standards.md     T-SQL standards with rule IDs (includes decoy rules)
eval/answer_key.json  planted issues for later evaluation (never given to agents)
docs/architecture.md  architecture notes
docs/workflow.md      workflow diagram generated from the code
```

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
az login
```

Create `.env` in the repo root (it is gitignored) or export the variables:

| Variable | Required | Meaning |
|---|---|---|
| `PROJECT_ENDPOINT` | yes | Foundry project endpoint |
| `MODEL_DEPLOYMENT` | yes | Model deployment name (a mini model is cheapest for testing) |
| `MAX_OUTPUT_TOKENS` | no | Output cap per call, default 4000 |

`src/config.py` loads `.env` itself if the variables are not already set.

## Run

```bash
python src/agents.py
python src/run_pipeline.py --sp data/sp_performance.sql --schema data/schema.sql --out out/
python src/run_pipeline.py --sp data/sp_security.sql --schema data/schema.sql --reviewers security
```

### As a workflow (Microsoft Agent Framework)

The azure-ai-projects SDK says Foundry portal workflows were retired on 1 December 2026
and points to Microsoft Agent Framework. `src/workflow.py` builds the same flow with
`WorkflowBuilder`: fan-out to the reviewers, fan-in to the synthesizer, and a conditional
verifier -> synthesizer edge for the single retry. Each step calls the existing `sql-` agents.

```bash
python src/workflow.py --sp data/sp_performance.sql --schema data/schema.sql --reviewers performance
python src/workflow.py --diagram docs/workflow.md   # regenerate the diagram, no Azure calls
```

### Visual walkthrough (DevUI)

```bash
python src/devui.py      # then open http://localhost:8080 (Codespaces forwards the port)
```

Pick `sql-modernization`, click **Configure & Run**, enter `performance`, `security`,
`maintainability` or a path to a `.sql` file. DevUI highlights each step live, shows the
parallel reviewers, the retry (`Run #2`), each step's output and the final report.
Each run calls the real agents and costs tokens.

Outputs go to `out/<timestamp>/`: each agent's raw output plus `report.md`.

## Cost notes

- Every call passes `max_output_tokens` (default 4000) and fails clearly if the cap is hit.
- One run = 1 analyzer + up to 3 reviewers + synthesizer + verifier, plus at most one
  synthesizer/verifier retry: 6 to 8 calls. Token usage is printed per call and per run.
- No Azure AI Search, Web Search, Code Interpreter or hosted compute. The vector store
  is created once and reused.

## Status

Phase 1: code and data. Monitoring, evaluation and the portal workflow are Phase 2.
