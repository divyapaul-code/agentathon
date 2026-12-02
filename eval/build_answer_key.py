"""Regenerate eval/answer_key.json from the final SQL files.

Line numbers are computed by matching each planted issue's pattern(s) in the file,
so they stay correct if a procedure is edited. Never imported by src/.
Usage: python eval/build_answer_key.py
"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PLANTED = {
    "data/sp_performance.sql": [
        ("PERF-A", "PERF-001", "cursor", "Cursor loop over customers accumulating totals",
         [r"CURSOR FOR", r"FETCH NEXT", r"WHILE @@FETCH_STATUS"]),
        ("PERF-B", "PERF-002", "YEAR(OrderDate)", "Non-sargable YEAR() on OrderDate",
         [r"YEAR\(\w*\.?OrderDate\) = @Year"]),
        ("PERF-C", "PERF-003", "SELECT *", "SELECT * from wide Product table (includes LOB columns)",
         [r"SELECT \*\s*$"]),
        ("PERF-D", "PERF-004", "correlated subquery", "Correlated COUNT(*) subquery executed per row",
         [r"\(SELECT COUNT\(\*\)"]),
        ("PERF-E", "PERF-005", "implicit conversion", "VARCHAR @Region compared with NVARCHAR Region column",
         [r"@Region VARCHAR\(50\)", r"Region = @Region"]),
    ],
    "data/sp_security.sql": [
        ("SEC-A", "SEC-001", "@Name concatenated", "@Name concatenated into dynamic SQL WHERE clause",
         [r"\+ @Name \+"]),
        ("SEC-B", "SEC-001", "@SortBy concatenated", "@SortBy concatenated into ORDER BY",
         [r"\+ @SortBy"]),
        ("SEC-C", "SEC-002", "EXEC(@sql)", "EXEC(@sql) instead of sp_executesql with parameters",
         [r"EXEC\(@sql\)"]),
        ("SEC-D", "SEC-003", "EXECUTE AS OWNER", "WITH EXECUTE AS OWNER without need",
         [r"WITH EXECUTE AS OWNER"]),
        ("SEC-E", "SEC-004", "NationalId", "Returns NationalId, Email, Phone though caller needs name and city",
         [r"Email, Phone, NationalId"]),
        ("SEC-F", "SEC-005", "password", "Hard-coded (fake) password string",
         [r"@AuditPassword NVARCHAR\(50\) ="]),
    ],
    "data/sp_maintainability.sql": [
        ("MAINT-A", "MAINT-001", "@@ERROR", "No TRY/CATCH; @@ERROR checks and RAISERROR",
         [r"@@ERROR", r"RAISERROR"]),
        ("MAINT-B", "MAINT-002", "transaction", "UPDATE and INSERT on two tables with no transaction or XACT_ABORT",
         [r"^\s+UPDATE dbo\.SalesOrderHeader", r"INSERT INTO dbo\.OrderStatusHistory"]),
        ("MAINT-C", "MAINT-003", "NOCOUNT", "Missing SET NOCOUNT ON (reported at the BEGIN of the body)",
         [r"^BEGIN\s*$"]),
        ("MAINT-D", "MAINT-004", "comma join", "Old-style comma join in FROM/WHERE",
         [r"FROM dbo\.SalesOrderHeader h, dbo\.Customer c"]),
        ("MAINT-E", "MAINT-005", "magic number", "Magic numbers for status codes",
         [r"@OldStatus = 4 OR @OldStatus = 5", r"@NewStatus = 3"]),
        ("MAINT-F", "MAINT-006", "sp_ prefix", "Procedure name uses the sp_ prefix",
         [r"PROCEDURE dbo\.sp_"]),
        ("MAINT-G", "MAINT-007", "PRINT", "PRINT used for debug output",
         [r"^\s+PRINT "]),
    ],
}

DECOY_RULES = ["PERF-006", "PERF-007", "SEC-006"]


def main() -> None:
    key = {"note": "Planted issues for evaluation. Never pass this file to any agent.",
           "decoy_rules": DECOY_RULES, "procedures": {}}
    for rel, issues in PLANTED.items():
        lines = (ROOT / rel).read_text(encoding="utf-8").splitlines()
        out = []
        for iid, rule, kw, desc, patterns in issues:
            hits = sorted({i for i, l in enumerate(lines, 1) for p in patterns if re.search(p, l)})
            if not hits:
                raise SystemExit(f"{rel}: no line found for {iid}")
            out.append({"id": iid, "rule_id": rule, "lines": hits, "keyword": kw, "description": desc})
        key["procedures"][rel] = out
    (ROOT / "eval" / "answer_key.json").write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
    for rel, items in key["procedures"].items():
        print(rel)
        for it in items:
            print(f"  {it['id']:<8} {it['rule_id']:<10} lines {it['lines']}")


if __name__ == "__main__":
    main()
