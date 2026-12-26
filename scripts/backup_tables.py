r"""Copy the tables that cannot be rebuilt to local files.

    .venv\Scripts\python.exe scripts\backup_tables.py

The trades table is the lab's whole record - every verdict, and the reason
behind every decision about real money, is computed from it - and until
2026-12-26 it existed in exactly one place: a free-plan Supabase project with
no backups. One mistaken statement in the SQL editor, a paused or deleted
project, or a lost login would have erased it. MT5 can give back the live
account's deals, but not which strategy or signal a trade came from, its
initial risk, or anything at all about the demo lab.

Read-only against Supabase. Writes backups/<UTC date>/<table>.jsonl (one JSON
object per line) and a manifest with row counts checked against the server's
own count. backups/ is gitignored: it holds account data. Run it weekly, and
copy the folder off the machine it was made on.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.config import Settings                # noqa: E402
from engine.supabase_client import SupabaseClient  # noqa: E402

PAGE = 1000
# table -> extra filter. Signals: only the ones that fired - trades and AI
# reviews point at those, and the rest are pruned after 60 days anyway.
TABLES: dict[str, dict[str, str]] = {
    "trades": {},
    "ai_reviews": {},
    "signals": {"fired": "eq.true"},
    "accounts": {},
    "strategies": {},
    "strategy_accounts": {},
}


def fetch_all(supabase: SupabaseClient, table: str, filters: dict[str, str]) -> list[dict]:
    rows: list[dict] = []
    while True:
        page = supabase.select(
            table, {**filters, "select": "*", "order": "id.asc", "limit": str(PAGE), "offset": str(len(rows))}
        )
        rows.extend(page)
        if len(page) < PAGE:
            return rows


def main() -> int:
    supabase = SupabaseClient(Settings())
    stamp = datetime.now(timezone.utc)
    folder = ROOT / "backups" / stamp.strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)

    manifest: dict = {"taken_at_utc": stamp.isoformat(timespec="seconds"), "tables": {}}
    ok = True
    for table, filters in TABLES.items():
        rows = fetch_all(supabase, table, filters)
        expected = supabase.count(table, filters)
        complete = len(rows) == expected
        ok = ok and complete
        path = folder / f"{table}.jsonl"
        path.write_text("".join(json.dumps(row, default=str) + "\n" for row in rows), encoding="utf-8")
        manifest["tables"][table] = {"rows": len(rows), "server_count": expected, "complete": complete}
        print(f"  {table:20} {len(rows):>6} rows  {'ok' if complete else f'INCOMPLETE - server has {expected}'}")

    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"\nwritten to {folder}")
    if not ok:
        print("at least one table did not match the server's count - run it again")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
