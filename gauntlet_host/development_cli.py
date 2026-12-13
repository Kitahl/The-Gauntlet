"""Explicit development-only entry point. Never invoked by automatic routing."""

import argparse
import json
from pathlib import Path

from .development import Journal, require, sha, step
from .diagnose.decision import unique
from .research_dev import ResearchDev, git


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def command(argv):
    parser = argparse.ArgumentParser(prog="development")
    parser.add_argument("mode", choices=["init", "query", "step"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("--action")
    parser.add_argument("--decision", type=Path)
    parser.add_argument("--kit", type=Path)
    parser.add_argument("--tree", type=Path)
    parser.add_argument("--lean", type=Path)
    args = parser.parse_args(argv)
    root = args.directory.resolve(strict=True)
    case = load(root / "case.json")
    if args.mode != "query":
        require(sha((root / "freeze.json").read_bytes()) == case["baseline"], "baseline changed")
        frozen = load(root / "freeze.json")
        require(
            frozen["bastion"] == case["host"]
            and case["target"] == frozen["target"]
            and case["obligation"] == frozen["task"]
            and case["budget"]["actions"] <= frozen["caps_per_arm"]["actions"]
            and case["budget"]["seconds"] <= frozen["caps_per_arm"]["wall_seconds"]
            and frozen["caps_per_arm"]["tokens_including_retries"] == 0
            and frozen["blueprint_sha256"] == case["blueprint"],
            "freeze mismatch",
        )
        require(case["split"] != "holdout", "no held-out qualification in development")
        require(
            git(Path(__file__).resolve().parents[1], "merge-base", case["host"], "HEAD")
            .decode()
            .strip()
            == case["host"],
            "wrong Bastion base",
        )
    journal = Journal(root / "journal", case, create=args.mode == "init")
    rows = journal.query(args.action)
    if args.mode == "step":
        if not all([args.kit, args.tree, args.lean, args.decision]):
            parser.error("step requires --kit --tree --lean --decision")
        result = step(
            journal, ResearchDev(root, args.kit, args.tree, args.lean), load(args.decision)
        )
        print(json.dumps(result))
        return int(result["state"] == "UNKNOWN")
    for r in rows:
        body = r["body"]
        print(
            json.dumps(
                dict(
                    seq=r["seq"],
                    head=r["hash"],
                    kind=r["kind"],
                    action=r["action"],
                    decision=body.get("decision"),
                    argv=body.get("prepared", {}).get("argv"),
                    evidence=body.get("evidence"),
                    artifacts=body.get("artifacts", {}),
                )
            )
        )
    return 0
