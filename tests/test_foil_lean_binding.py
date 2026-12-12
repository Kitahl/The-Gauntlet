"""Actual token-lean adapter subprocesses. Full LeanContext only when present.

The subset runner exercises the source-derived projection and the adapter,
not the complete vendored worker. Full checkout runs never silently skip the
actual LeanContext module: use --subset explicitly for the detached run.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent
SUBSET = "--subset" in sys.argv
if SUBSET:
    sys.argv.remove("--subset")
sys.path[:0] = [str(SOURCE), str(SOURCE / "tools")]
from egrt_store import RuntimeStore  # noqa: E402
from egrt_types import ObligationKind, Verdict  # noqa: E402
from mind_runtime import EXACT_EQUALITY_VERIFIER, run_bound_equality  # noqa: E402
from soul_runtime import add_obligation, release_gate, start_task  # noqa: E402

from gauntlet_host import foil_bridge  # noqa: E402

if not SUBSET:
    from gauntlet_host.lean_context import LeanContext, LeanContextError


class LeanBinding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="foil-lean-")
        cls.root = Path(cls.tmp.name)
        shutil.copytree(
            SOURCE / "tools", cls.root / "tools", ignore=shutil.ignore_patterns("__pycache__")
        )
        shutil.copytree(
            SOURCE / "gauntlet_host",
            cls.root / "gauntlet_host",
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        cls.store = RuntimeStore(cls.root)
        cls.task = start_task(
            cls.root, "synthetic token-lean review", metadata={"exact_evidence_required": True}
        )
        cls.obs = []
        for i in range(3):
            data = json.dumps({"left": f"{i}+1", "right": str(i + 1)}).encode()
            target = f"case-{i}.json"
            (cls.root / target).write_bytes(data)
            cls.obs.append(
                add_obligation(
                    cls.root,
                    cls.task.task_id,
                    ObligationKind.PROOF,
                    f"({i}+1) == ({i + 1})",
                    metadata={
                        "exact_evidence": {
                            "target": target,
                            "artifact_revision": hashlib.sha256(data).hexdigest(),
                            "verifier": EXACT_EQUALITY_VERIFIER,
                            "check_epoch": "epoch-1",
                        },
                        "private_unrelated_metadata": "DO_NOT_TRANSMIT",
                    },
                )
            )
        cls.engineering = add_obligation(
            cls.root, cls.task.task_id, ObligationKind.ENGINEERING, "run exact native test"
        )
        cls.nonbearing = add_obligation(
            cls.root, cls.task.task_id, ObligationKind.PROOF, "optional", load_bearing=False
        )
        run_bound_equality(
            cls.root, task_id=cls.task.task_id, obligation_id=cls.obs[0].obligation_id
        )
        cls.doc = cls.adapter("lean-prefetch")
        cls.route = cls.doc["foil_route"]
        cls.status = cls.doc["compact_status"]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def adapter(cls, action, *args, tools=()):
        env = {**os.environ, "GAUNTLET_TASK_ID": cls.task.task_id, "PYTHONPATH": str(cls.root)}
        snapshot = foil_bridge.capability_snapshot(list(tools))
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                str(cls.root / "gauntlet_host/module_cli.py"),
                "--root",
                str(cls.root),
                action,
                *args,
            ],
            input=json.dumps(snapshot),
            text=True,
            capture_output=True,
            env=env,
            timeout=20,
        )
        if p.returncode:
            raise AssertionError(p.stdout + p.stderr)
        return json.loads(p.stdout)

    def test_actual_parent_prefetch_keeps_exact_pending_ids(self):
        route = foil_bridge.validate_advisory_route(self.task.task_id, self.route)
        checks = foil_bridge.lean_obligation_checks(route, self.status)
        self.assertEqual(
            {r["obligation_id"] for r in checks},
            {o.obligation_id for o in self.obs[1:]} | {self.engineering.obligation_id},
        )
        self.assertNotIn(self.obs[0].obligation_id, {r["obligation_id"] for r in checks})
        self.assertNotIn(self.nonbearing.obligation_id, {r["obligation_id"] for r in checks})
        states = {r["obligation_id"]: r["state"] for r in checks}
        self.assertEqual(states[self.engineering.obligation_id], "CAPABILITY_MISSING")
        self.assertTrue(all(states[o.obligation_id] == "CHECK_NEEDED" for o in self.obs[1:]))
        self.assertFalse(any(route["authority"].values()))
        self.assertEqual(release_gate(self.root, self.task.task_id)[0], Verdict.UNKNOWN)

    def test_exact_scope_is_available_only_in_detail(self):
        o = self.obs[1]
        detail = self.adapter("obligation-get", "--obligation-id", o.obligation_id)["obligation"]
        scope = detail["exact_evidence"]
        self.assertEqual(scope["verifier"], EXACT_EQUALITY_VERIFIER)
        self.assertEqual(scope["target"], "case-1.json")
        self.assertEqual(
            scope["artifact_revision"],
            hashlib.sha256((self.root / "case-1.json").read_bytes()).hexdigest(),
        )
        self.assertEqual(scope["check_epoch"], "epoch-1")
        self.assertEqual(scope["status"], "REGISTERED_REQUIREMENT_ONLY")
        self.assertNotIn("DO_NOT_TRANSMIT", json.dumps(detail))
        self.assertNotIn("case-1.json", json.dumps(self.doc))
        self.assertNotIn("case-1.json", json.dumps(self.adapter("task-status")))
        self.assertNotIn("DO_NOT_TRANSMIT", json.dumps(self.doc))

    def test_missing_row_even_when_internal_count_is_adjusted(self):
        route = copy.deepcopy(self.route)
        route["obligation_checks"].pop()
        route["trace"]["load_bearing_uncertainty_count"] -= 1
        with self.assertRaises(foil_bridge.FoilRouteBridgeError):
            foil_bridge.lean_obligation_checks(route, self.status)

    def test_duplicate_canonical_ids(self):
        status = copy.deepcopy(self.status)
        status["obligations"].append(status["obligations"][0])
        with self.assertRaises(foil_bridge.FoilRouteBridgeError):
            foil_bridge.lean_obligation_checks(self.route, status)

    def test_stale_task_revision(self):
        route = copy.deepcopy(self.route)
        route["task_content_hash"] = "0" * 64
        with self.assertRaises(foil_bridge.FoilRouteBridgeError):
            foil_bridge.lean_obligation_checks(route, self.status)

    def test_wrong_task(self):
        route = copy.deepcopy(self.route)
        route["task_id"] = "different-task"
        with self.assertRaises(foil_bridge.FoilRouteBridgeError):
            foil_bridge.lean_obligation_checks(route, self.status)

    def test_missing_legacy_advice_refused_by_lean_projection(self):
        route = copy.deepcopy(self.route)
        route.pop("obligation_checks")
        with self.assertRaises(foil_bridge.FoilRouteBridgeError):
            foil_bridge.lean_obligation_checks(route, self.status)

    def test_alias_and_duplicate_schema_not_authority(self):
        tools = [
            {"function": {"name": "terminal", "parameters": {"type": "object"}}},
            {"function": {"name": "terminal", "parameters": {"type": "string"}}},
            {"function": {"name": "clean_text", "parameters": {"type": "object"}}},
        ]
        route = self.adapter("lean-prefetch", tools=tools)["foil_route"]
        self.assertNotIn("CODE_EXECUTION", route["capability_snapshot"]["available"])
        self.assertNotIn("FORMAL_PROOF", route["capability_snapshot"]["available"])
        self.assertFalse(route["execution_authorized"])

    def test_read_only_projection_no_receipts_written(self):
        def state():
            return {
                str(p.relative_to(self.store.base)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.store.base.rglob("*.json")
            }

        before = state()
        self.adapter("lean-prefetch")
        self.adapter("task-status")
        self.adapter("obligation-get", "--obligation-id", self.obs[1].obligation_id)
        self.assertEqual(state(), before)

    @unittest.skipIf(
        SUBSET, "requires full published LeanContext source; not qualified in detached subset"
    )
    def test_actual_worker_context_injection(self):
        ctx = LeanContext(
            task_id=self.task.task_id,
            active_manifest_revision="gauntlet-runtime.v2",
            active_manifest_hash="0" * 64,
            foil_route=self.route,
            compact_status=self.status,
            route_record_path="synthetic",
        )
        capsule = ctx.route_capsule()
        checks = capsule["obligation_checks"]
        expanded = [
            {"obligation_id": ident, **checks["profiles"][index]} for ident, index in checks["rows"]
        ]
        self.assertEqual(expanded, self.route["obligation_checks"])
        injected = ctx.inject("solve this")
        for ident, _ in checks["rows"]:
            self.assertIn(ident, injected)
        self.assertIn("tool availability is not permission", injected)
        from unittest.mock import patch

        import gauntlet_host.lean_context as mod

        with patch.object(mod, "MAX_ROUTE_CAPSULE_CHARS", 10):
            with self.assertRaises(LeanContextError) as e:
                ctx.inject("solve this")
            self.assertEqual(e.exception.code, "FOIL_ROUTE_CAPSULE_TOO_LARGE")

    @unittest.skipIf(SUBSET, "requires full published LeanContext source")
    def test_original_32_obligation_budget_and_metadata_roundtrip(self):
        from gauntlet_host.lean_context import prefetch_lean_context, status_tool_definitions
        from gauntlet_host.tool_surface import compile_live_tool_surface

        with tempfile.TemporaryDirectory(prefix="foil-32-") as tmp:
            base = Path(tmp)
            root = base / "fixture"
            root.mkdir()
            shutil.copytree(
                SOURCE / "tools", root / "tools", ignore=shutil.ignore_patterns("__pycache__")
            )
            shutil.copytree(
                SOURCE / "gauntlet_host",
                root / "gauntlet_host",
                ignore=shutil.ignore_patterns("__pycache__"),
            )
            (root / ".gauntlet.json").write_text(
                json.dumps({"state_dir": ".egrt/state", "runtime": {"enabled": True}})
            )
            task_id = "task-token-lean"
            rows = [
                {
                    "obligation_id": f"obl-token-{index:02d}",
                    "kind": "DISCOVERY",
                    "claim": f"exact claim must stay out of compact status {index}",
                    "load_bearing": True,
                    "required_module": "space",
                    "metadata": {},
                }
                for index in range(32)
            ]

            def h(value):
                return hashlib.sha256(
                    json.dumps(
                        value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
                    ).encode()
                ).hexdigest()

            task = {
                "schema": "egrt.runtime.v1",
                "task_id": task_id,
                "goal_hash": h("lean fixture"),
                "active": True,
                "released": False,
                "obligations": rows,
                "metadata": {},
            }
            task["content_hash"] = h(task)
            tasks = root / ".egrt/state/runtime/tasks"
            tasks.mkdir(parents=True)
            (tasks / f"{task_id}.json").write_text(
                json.dumps(task, indent=2, sort_keys=True) + "\n"
            )

            def state():
                return {
                    str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in (root / ".egrt").rglob("*")
                    if p.is_file()
                }

            before = state()
            context = prefetch_lean_context(
                task_id=task_id, repository_root=root, runtime_home=base / "runtime"
            )
            self.assertEqual(before, state())
            metrics = context.capsule_metrics()
            self.assertLessEqual(metrics["route_chars"], 2048)
            self.assertLessEqual(metrics["status_chars"], 4096)
            session = "gauntlet-session-test-binding"
            metadata = context.to_metadata(session_binding_id=session)
            restored = LeanContext.from_metadata(
                task_id, metadata, session_binding_id=session, profile_name="gauntlet-lean.v1"
            )
            self.assertEqual(restored.route_capsule(), context.route_capsule())
            checks = restored.route_capsule()["obligation_checks"]
            expanded = [
                {"obligation_id": ident, **checks["profiles"][index]}
                for ident, index in checks["rows"]
            ]
            self.assertEqual(expanded, context.foil_route["obligation_checks"])
            self.assertEqual(
                {r["obligation_id"] for r in expanded}, {r["obligation_id"] for r in rows}
            )
            self.assertEqual(len(expanded), 32)
            prompt = restored.inject("work the current task")
            for row in rows:
                self.assertIn(row["obligation_id"], prompt)
            self.assertNotIn("exact claim must stay out", prompt)
            self.assertTrue(Path(context.route_record_path).is_file())
            self.assertEqual(
                json.loads(Path(context.route_record_path).read_text()), context.foil_route
            )
            surface = compile_live_tool_surface(
                restored.tool_surface_plan,
                status_tool_definitions(),
                requested_toolsets=["gauntlet"],
            )
            self.assertFalse(surface.silent_widening_performed)
            self.assertEqual(before, state())
            print("32-obligation metrics:", json.dumps(metrics, sort_keys=True))


if __name__ == "__main__":
    unittest.main(verbosity=2)
