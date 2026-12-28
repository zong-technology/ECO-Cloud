"""Offline checks for release inputs, import direction and persisted timestamps."""
import ast
import graphlib
import importlib.util
import re
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from backend import common
from backend.clock import utc_now
from backend.deskbox import bridge
from backend.eco import schemas
from home_node import records

ROOT = Path(__file__).resolve().parents[1]


class CloudQuality(unittest.TestCase):
    def test_runtime_imports_have_no_cycle(self):
        modules = {}
        for directory in ("backend", "home_node"):
            for path in (ROOT / directory).rglob("*.py"):
                name = ".".join(path.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__")
                modules[name] = path
        graph = graphlib.TopologicalSorter()
        for name, path in modules.items():
            package = name if path.name == "__init__.py" else name.rpartition(".")[0]
            imports = set()
            for node in ast.walk(ast.parse(path.read_bytes())):
                if isinstance(node, ast.Import):
                    imports.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    base = importlib.util.resolve_name("." * node.level + (node.module or ""), package)
                    imports.add(base)
                    imports.update(base + "." + alias.name for alias in node.names)
            graph.add(name, *(imports & modules.keys()))
        self.assertEqual(set(graph.static_order()), modules.keys())

    def test_direct_requirements_match_hashed_locks(self):
        def pins(name):
            text = (ROOT / name).read_text()
            pairs = re.findall(r"^([\w.-]+)(?:\[.*?\])?==([^\s]+)", text, re.M)
            self.assertEqual(len(pairs), len(re.findall(r"^[^#\s]", text, re.M)))
            return {key.lower(): value for key, value in pairs}

        direct = pins("requirements.in")
        direct["psycopg-binary"] = direct["psycopg"]
        for name in ("requirements.lock", "requirements-dev.lock"):
            locked = pins(name)
            self.assertTrue(locked)
            if name == "requirements.lock":
                self.assertLessEqual(direct.items(), locked.items())
            lines = (ROOT / name).read_text().splitlines()
            body = "\n".join(line for line in lines if not line.startswith("#"))
            for entry in re.split(r"\n(?=[a-zA-Z])", body):
                self.assertRegex(entry, r"--hash=sha256:[a-f0-9]{64}\b")

    def test_release_excludes_generated_inputs_but_keeps_runtime_and_evidence(self):
        with patch.object(sys, "path", [str(ROOT / "scripts"), *sys.path]):
            from scripts.release import source_allowed
        for name in ("tmp/.coverage.123", ".ruff_cache/data", "a.whl", ".ENV", "node.db-wal",
                     "node.sqlite3-shm", "old.sqlite-journal", "local-agent/out.pdb", "copy.tar.gz"):
            self.assertFalse(source_allowed(name), name)
        for name in (".env.cloud.example", "apps/dist/index.html", "docs/evidence/history.log",
                     "requirements.lock", "packages/sdk-typescript/dist/index.js"):
            self.assertTrue(source_allowed(name), name)

    def test_utc_clock_preserves_wire_precision(self):
        self.assertIs(utc_now().tzinfo, UTC)
        self.assertIs(schemas.now().tzinfo, UTC)
        self.assertRegex(common.now(), r"\.\d{3}\+00:00$")
        self.assertRegex(records.now(), r"\.\d{6}\+00:00$")


class ReportClock(unittest.IsolatedAsyncioTestCase):
    async def test_offset_timestamp_does_not_stop_utc_report_early(self):
        item = {"id": "t", "kind": "tasks", "user_id": "u", "project_id": "p", "revision": 1,
                "created_at": "2026-02-01T00:00:00Z", "updated_at": "2026-01-31T23:00:00-02:00", "data": {}}

        async def page(request, user, kind, project_id, op, **options):
            if kind == "events":
                return {"items": [], "total": 0}
            return {"items": [dict(item, id=str(options["offset"]))], "total": 2}

        overview = bridge.Summary(project_id="p", name="synthetic", stage="", tasks=2, done=0, open=2, doing=0,
                                  events=0, issues=0, files=0, tags=0, instruments=0, validation=0, task_completion=0)
        with patch.object(bridge, "require", AsyncMock()), patch.object(bridge, "operate", page), \
                patch.object(bridge, "summary", AsyncMock(return_value=overview)):
            report = await bridge.report("p", None, day=datetime(2026, 2, 1, tzinfo=UTC).date())
        self.assertEqual([row.id for row in report.tasks], ["0", "1"])
