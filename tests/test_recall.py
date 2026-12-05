import json
import tempfile
import unittest
from pathlib import Path

from principal_engineer.memory.store import MemoryStore
from principal_engineer.tools.budgets import estimate_tokens

FACTS = [
    ("Unity version", "Project uses Unity 2022.3.14f1 LTS with URP.", "setup_fact", "game"),
    ("Asset root", "Art assets live in Assets/Art/Characters, never in Resources.", "setup_fact", "game"),
    ("Build command", "Build with scripts/build.ps1 -Target Win64; output in Builds/Win64.", "setup_fact", "game"),
    ("DB choice", "Chose SQLite over Postgres: single user, zero ops.", "decision", "api"),
    ("Auth decision", "Session cookies, not JWT, because the app is server rendered.", "decision", "api"),
    ("Flaky test", "test_upload fails on Windows when antivirus locks temp files; retry once.", "lesson", "api"),
    ("Naming style", "Owner prefers snake_case for Python and PascalCase for C# types.", "fact", "_global"),
    ("Deploy target", "Deploys go to Fly.io region fra via fly deploy --remote-only.", "setup_fact", "api"),
    ("Rate limit", "Upstream API allows 60 requests per minute per key.", "lesson", "api"),
    ("Linter", "ruff with line length 100; CI fails on any warning.", "setup_fact", "api"),
] + [(f"Filler note {i}", f"Unrelated filler entry number {i} about misc topic {i * 7}.", "fact", "api") for i in range(40)]

QUERIES = [
    ("unity version", "Unity version"),
    ("sqlite postgres", "DB choice"),
    ("antivirus temp files", "Flaky test"),
    ("fly deploy region", "Deploy target"),
    ("requests per minute", "Rate limit"),
    ("ruff line length", "Linter"),
]


class TestMemoryRecall(unittest.TestCase):
    def test_right_entry_ranks_first_and_stays_within_token_budget(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.db")
            for title, body, category, project in FACTS:
                store.add(title=title, body=body, category=category, project=project)
            misses = []
            for query, expected_title in QUERIES:
                hits = store.search(query, project=None, limit=5)
                self.assertLessEqual(len(hits), 5)
                self.assertLessEqual(estimate_tokens(json.dumps(hits)), 400, msg=query)
                if not hits or hits[0]["title"] != expected_title:
                    misses.append((query, [h["title"] for h in hits[:3]]))
            self.assertEqual(misses, [], msg="top-1 recall misses")


if __name__ == "__main__":
    unittest.main()
