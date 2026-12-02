"""Create (or reuse) the standards vector store and create the six sql- agent versions.

Idempotent: the vector store is looked up by id (.agents_state.json) or by name and
reused; each run adds a new version of every agent. Nothing is ever deleted.

Usage: python src/agents.py
"""
from __future__ import annotations

import json

from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import FileSearchTool, PromptAgentDefinition
from azure.identity import DefaultAzureCredential

from config import STANDARDS_FILE, STATE_FILE, VECTOR_STORE_NAME, load_config

# ---------------------------------------------------------------- prompts

COMMON_INPUT = (
    "The input contains the database schema and a T-SQL stored procedure with line "
    "numbers in the form 'NNNN: code'. Line numbers refer to the procedure only."
)

FINDINGS_SUFFIX = (
    "Always search the standards file before answering and cite the matching rule_id; "
    "use null if no rule applies. Only cite a rule whose scope matches the code. "
    "Do not invent issues: every finding must quote real code from the given line as evidence. "
    "Return only a JSON list (no prose, no code fences) of objects with keys: "
    "issue, severity (high|medium|low), line (integer), evidence, fix, rule_id. "
    "Return [] if there are no issues in your area."
)

PROMPTS = {
    "sql-analyzer": (
        "You are a senior SQL Server engineer. " + COMMON_INPUT + " "
        "Summarise the T-SQL procedure as a single JSON object (no prose, no code fences) "
        "with keys: purpose, parameters (name, type, meaning), outputs (each result set "
        "with its columns, plus return codes and side effects), tables (name and read/write), "
        "business_rules (list of plain statements), dependencies (other procedures, functions, "
        "temp tables). Describe only what the code does. Do not suggest changes."
    ),
    "sql-performance": (
        "You are a SQL Server performance reviewer. " + COMMON_INPUT + " "
        "Review only performance: cursors and row-by-row logic, non-sargable filters, "
        "SELECT *, set-based alternatives, per-row subqueries or scalar functions, implicit "
        "conversions between parameters and columns (check the schema for column types). "
        + FINDINGS_SUFFIX
    ),
    "sql-security": (
        "You are a SQL Server security reviewer. " + COMMON_INPUT + " "
        "Review only security: dynamic SQL, SQL injection, EXEC(@sql) instead of "
        "sp_executesql, privilege elevation (EXECUTE AS), sensitive columns returned "
        "without need, hard-coded secrets. " + FINDINGS_SUFFIX
    ),
    "sql-maintainability": (
        "You are a SQL Server maintainability reviewer. " + COMMON_INPUT + " "
        "Review only maintainability: deprecated syntax, error handling (@@ERROR, RAISERROR, "
        "TRY/CATCH), transactions and XACT_ABORT, SET NOCOUNT, old-style joins, magic numbers, "
        "naming conventions, PRINT debug output. " + FINDINGS_SUFFIX
    ),
    "sql-synthesizer": (
        "You are a lead SQL Server engineer. You receive the schema, the original procedure "
        "with line numbers, the analyzer summary and JSON findings from performance, security "
        "and maintainability reviewers. Merge the findings, remove duplicates and resolve "
        "conflicts (security beats performance when they conflict; explain the choice). "
        "Output Markdown with exactly these sections:\n"
        "## Findings\nA table: | # | Area | Severity | Line | Issue | Rule | Fix |\n"
        "## Proposed rewrite\nOne ```sql block with the complete rewritten procedure.\n"
        "## Changes and rationale\nShort bullets.\n"
        "## Open questions\nThings a human must decide.\n"
        "Preserve the parameters (names and meaning), the result sets (columns, order and "
        "meaning), return codes and business rules unless a finding requires a change; if so, "
        "say so explicitly in Open questions. If verifier comments are provided, fix every "
        "point they raise. The rewrite is a proposal only and has not been executed."
    ),
    "sql-verifier": (
        "You are an independent SQL Server reviewer. Compare the original procedure with "
        "the proposed rewrite and the analyzer summary of the original behaviour. "
        "The first line of your answer must be exactly PASS or FAIL. Use FAIL if the "
        "rewrite changes parameters, result sets, return codes or business rules without "
        "saying so, does not compile as T-SQL, or leaves a high-severity finding unfixed. "
        "Then, in Markdown: ## Behaviour differences (bullets, or 'None found'), "
        "## Remaining issues, ## What a human must test (concrete test cases). "
        "You cannot run SQL; reason from the code only."
    ),
}

REVIEWERS = {"sql-performance", "sql-security", "sql-maintainability"}
AGENT_NAMES = list(PROMPTS)


# ---------------------------------------------------------------- vector store

def _load_state() -> dict:
    if STATE_FILE.is_file():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def _save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _find_store_by_name(client, name: str):
    for store in client.vector_stores.list(limit=100, order="desc"):
        if store.name == name:
            return store
    return None


def get_or_create_vector_store(client) -> str:
    state = _load_state()
    store = None
    if state.get("vector_store_id"):
        try:
            store = client.vector_stores.retrieve(state["vector_store_id"])
        except Exception:  # noqa: BLE001 - stale id; fall back to lookup by name
            store = None
    if store is None:
        store = _find_store_by_name(client, VECTOR_STORE_NAME)

    if store is not None and store.file_counts.completed > 0:
        print(f"Reusing vector store '{VECTOR_STORE_NAME}' "
              f"({store.file_counts.completed} file(s) processed).")
    else:
        if store is None:
            store = client.vector_stores.create(name=VECTOR_STORE_NAME)
            print(f"Created vector store '{VECTOR_STORE_NAME}'.")
        print(f"Uploading {STANDARDS_FILE.name} and waiting for processing...")
        with open(STANDARDS_FILE, "rb") as f:
            vs_file = client.vector_stores.files.upload_and_poll(vector_store_id=store.id, file=f)
        if vs_file.status != "completed":
            raise SystemExit(f"Standards file processing ended with status '{vs_file.status}'.")
        print("Standards file processed.")

    state["vector_store_id"] = store.id
    _save_state(state)
    return store.id


# ---------------------------------------------------------------- agents

def create_agents(project: AIProjectClient, model: str, store_id: str) -> dict:
    versions = {}
    for name, instructions in PROMPTS.items():
        tools = [FileSearchTool(vector_store_ids=[store_id])] if name in REVIEWERS else []
        agent = project.agents.create_version(
            agent_name=name,
            definition=PromptAgentDefinition(model=model, instructions=instructions, tools=tools),
            description="SQL Modernization demo agent (synthetic data).",
        )
        versions[name] = agent.version
        print(f"  {agent.name:<22} version {agent.version}  tools: {'file_search' if tools else 'none'}")
    return versions


def main() -> None:
    cfg = load_config()
    with DefaultAzureCredential() as credential, \
            AIProjectClient(endpoint=cfg.project_endpoint, credential=credential) as project:
        client = project.get_openai_client()
        store_id = get_or_create_vector_store(client)
        print("Creating agent versions:")
        versions = create_agents(project, cfg.model_deployment, store_id)
    state = _load_state()
    state["agent_versions"] = versions
    _save_state(state)
    print("Done. State saved to .agents_state.json (gitignored).")


if __name__ == "__main__":
    main()
