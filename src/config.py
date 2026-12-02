"""Configuration from environment variables.

Values are read from the process environment. If a `.env` file exists in the repo
root, its KEY=VALUE lines are loaded for keys that are not already set. Values are
never printed or logged.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
STATE_FILE = REPO_ROOT / ".agents_state.json"   # gitignored
STANDARDS_FILE = REPO_ROOT / "data" / "standards.md"
VECTOR_STORE_NAME = "sql-standards"
DEFAULT_MAX_OUTPUT_TOKENS = 4000


def _load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Config:
    project_endpoint: str
    model_deployment: str
    max_output_tokens: int

    def __repr__(self) -> str:  # never expose values
        return "Config(<hidden>)"


def load_config() -> Config:
    _load_dotenv(REPO_ROOT / ".env")
    missing = [k for k in ("PROJECT_ENDPOINT", "MODEL_DEPLOYMENT") if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing required environment variable(s): {', '.join(missing)}. "
                 "Set them in the shell or in .env at the repo root.")
    raw_max = os.environ.get("MAX_OUTPUT_TOKENS", str(DEFAULT_MAX_OUTPUT_TOKENS))
    try:
        max_tokens = int(raw_max)
        if max_tokens <= 0:
            raise ValueError
    except ValueError:
        sys.exit("MAX_OUTPUT_TOKENS must be a positive integer.")
    return Config(
        project_endpoint=os.environ["PROJECT_ENDPOINT"],
        model_deployment=os.environ["MODEL_DEPLOYMENT"],
        max_output_tokens=max_tokens,
    )
