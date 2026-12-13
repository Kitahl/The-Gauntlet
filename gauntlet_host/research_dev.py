"""Offline paired V2 development adapter. Stage hash-pinned local kit inputs."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from .development import require, sha

CHECKS = ("study", "reopen", "handoff", "patch", "positive", "negative", "transfer")
STATIC = {
    "run-uanafcvg/result.json",
    "r02-u9ln1bbr/clg/clg-result.json",
    "v2-qualification/r08/tribunal_ref/causality.py",
    "v2-qualification/english-grading/Init-public.json.gz",
    "v2-qualification/init-bindings.json",
}


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], env=os.environ | {"GIT_NO_LAZY_FETCH": "1"}
    )


class ResearchDev:
    def __init__(self, root, kit, tree, lean):
        self.root = Path(root).resolve()
        self.kit = Path(kit).resolve()
        self.tree = Path(tree).resolve()
        self.lean = Path(lean).resolve()
        require(
            not self.root.is_relative_to(self.kit) and not self.root.is_relative_to(self.tree),
            "use external scratch",
        )
        self.stage = self.root / "local"

    def is_patch(self, action):
        return action == "patch"

    def inputs(self, case):
        raw = (self.kit / "kit.json").read_bytes()
        pin = case["inputs"]
        require(sha(raw) == pin["kit"], "kit changed")
        m = json.loads(raw)
        require(
            m["application_commit"] == case["target"]
            and sha(self.lean.read_bytes()) == m["lean_sha256"],
            "wrong toolchain",
        )
        roots = {
            s.split("/")[0]
            for s in m["sha256"]
            if s.count("/") == 1 and s.endswith("/public_research.py")
        }
        require(len(roots) == 1, "missing paired application root")
        self.folder = roots.pop()
        require(
            self.folder not in ("", ".", "..") and Path(self.folder).name == self.folder,
            "invalid kit root",
        )
        self.app = self.stage / self.folder
        paths = {}
        for name, h in m["sha256"].items():
            if (
                name.startswith(self.folder + "/")
                and name[len(self.folder) + 1 :] not in STATIC
                and not name.startswith(self.folder + "/v2-qualification/r08/tribunal_ref/")
                and not (name.count("/") == 1 and name.endswith((".py", ".lean")))
            ):
                continue
            require(
                not Path(name).is_absolute() and ".." not in Path(name).parts, "invalid kit path"
            )
            path = (self.kit / name).resolve()
            require(
                path.is_relative_to(self.kit) and sha(path.read_bytes()) == h,
                "changed kit file " + name,
            )
            paths[name] = h
        for name, h in pin["fixtures"].items():
            require(
                Path(name).name == name and sha((self.root / "fixtures" / name).read_bytes()) == h,
                "fixture changed",
            )
        return paths

    def prepare(self, case, action, previous, decision):
        require(action in CHECKS and case["entry"] == "research.ps1", "unsupported action")
        revision = git(self.tree, "rev-parse", "HEAD").decode().strip()
        require(
            revision == case["target"] and (self.tree / ".git").is_file(),
            "need pinned linked checkout",
        )
        require(
            git(self.tree, "branch", "--show-current").decode().strip().startswith("experiment/d-"),
            "isolated D branch required",
        )
        paths = self.inputs(case)
        seen = {r["action"]: r for r in previous.values()}
        patched = action in ("positive", "negative", "transfer")
        if action == "transfer" and case["split"] == "transfer":
            require(case["actions"] == ["transfer"], "transfer isolation")
            diff = sha(git(self.tree, "diff", "--binary", "--", self.folder))
            require(diff == case["inputs"]["accepted_diff"], "unmatched patch")
            exe = shutil.which("pwsh")
            require(exe, "PowerShell unavailable")
            prefix = [
                exe,
                "-NoProfile",
                "-NonInteractive",
                "-File",
                str(self.stage / "research.ps1"),
            ]
            return dict(
                action=action,
                argv=self.transfer_args(prefix, None, None),
                revision=revision,
                cwd=str(self.stage),
                files=paths,
                patch_hash=diff,
            )
        if action == "transfer":
            require(
                seen["positive"]["body"]["evidence"]["result"].get("checked")
                and seen["negative"]["body"]["evidence"]["result"].get("blocked"),
                "first qualify handoff",
            )
        if patched:
            require(seen["patch"]["body"]["evidence"]["result"].get("applied"), "missing patch")
        elif action != "patch":
            require(not git(self.tree, "status", "--porcelain", "--", self.folder), "target dirty")
        exe = shutil.which("pwsh")
        require(exe, "missing PowerShell")
        prefix = [exe, "-NoProfile", "-NonInteractive", "-File", str(self.stage / "research.ps1")]
        f = self.root / "fixtures"
        inputs = ["--problem", str(f / "initial.lean"), "--next-problem", str(f / "second.lean")]
        if action == "study":
            argv = (
                prefix
                + [
                    "--r02",
                    "--v2",
                    "--lean",
                    str(self.lean),
                    "--research-question",
                    str(f / "question.txt"),
                ]
                + inputs
            )
        elif action == "patch":
            return self.prepare_patch(case, seen, decision)
        else:
            study = seen["study"]["body"]["evidence"]
            require(study["state"] == "OBSERVED" and study["result"]["checked"], "no checked study")
            folder = self.app / study["result"]["folder"]
            require(folder.resolve().parent == self.app, "outside study")
            for name, h in seen["study"]["body"]["artifacts"].items():
                if name.startswith("study/"):
                    require(sha((folder / name[6:]).read_bytes()) == h, "study changed")
            argv = prefix + ["--reopen-run", str(folder)] + inputs
            if action in ("handoff", "positive", "negative"):
                require(seen["reopen"]["body"]["evidence"]["result"].get("consistent"), "no reopen")
                if action == "negative":
                    argv[argv.index(str(folder))] = str(self.stage / "invalid")
                argv += [
                    "--choose-successor",
                    "--lean",
                    str(self.lean),
                    "--revisions",
                    str(f / "other.lean"),
                    str(f / "follow.lean"),
                ]
            if action == "transfer":
                argv = self.transfer_args(prefix, folder, f)
        return dict(
            action=action,
            argv=argv,
            revision=revision,
            cwd=str(self.stage),
            files=paths,
            patch_hash=seen["patch"]["body"]["evidence"]["result"]["diff"] if patched else None,
        )

    def prepare_patch(self, case, seen, decision):
        for name, key in (("study", "checked"), ("reopen", "consistent"), ("handoff", "no_route")):
            row = seen[name]
            require(
                row["hash"] in decision["basis"]
                and row["body"]["evidence"]["result"].get(key) is True,
                "missing handoff evidence",
            )
        require(not git(self.tree, "status", "--porcelain"), "dirty checkout")
        patch = self.root / "proposal.patch"
        raw = patch.read_bytes()
        require(sha(raw) == decision["approved_diff"], "diff changed")
        changed = git(self.tree, "apply", "--numstat", str(patch)).decode().splitlines()
        require(
            sorted(s.split("\t")[-1] for s in changed)
            == [self.folder + "/public_research.py", self.folder + "/run.py"],
            "outside paired entry point",
        )
        return dict(
            argv=["git", "apply", "--whitespace=error", str(patch)],
            action="patch",
            revision=case["target"],
            cwd=str(self.tree),
            diff=sha(raw),
        )

    def apply_patch(self, p, seconds):
        raw = (self.root / "proposal.patch").read_bytes()
        require(
            sha(raw) == p["diff"] and not git(self.tree, "status", "--porcelain"), "stale patch"
        )
        proc = subprocess.run(
            p["argv"],
            cwd=self.tree,
            capture_output=True,
            timeout=seconds,
            env=os.environ | {"GIT_NO_LAZY_FETCH": "1"},
        )
        diff = git(self.tree, "diff", "--binary", "--", self.folder)
        return (
            "OBSERVED" if not proc.returncode else "UNKNOWN",
            dict(exit=proc.returncode, applied=bool(diff) and proc.returncode == 0, diff=sha(diff)),
            dict(proposal=raw, applied=diff, stdout=proc.stdout, stderr=proc.stderr),
        )

    def overlay(self, p):
        require(
            sha(git(self.tree, "diff", "--binary", "--", self.folder)) == p["patch_hash"],
            "patch mismatch",
        )
        for name in ("run.py", "public_research.py"):
            shutil.copyfile(self.tree / self.folder / name, self.app / name)

    def transfer_args(self, prefix, folder, f):
        # R01 has a different memory/search subsystem with an independent retraction control.
        return prefix + ["--lean", str(self.lean)]

    def collect(self, a, proc, result, files):
        if proc.returncode:
            return "UNKNOWN", result, files
        out = json.loads(proc.stdout)
        if a == "transfer":
            report = Path(out["result"]).resolve()
            require(
                report.parent.parent == self.app and report.name == "result.json", "bad R01 report"
            )
            files["r01_result"] = report.read_bytes()
            data = json.loads(files["r01_result"])
            for name in ("Proof.lean", "research.jsonl"):
                files[name] = (report.parent / name).read_bytes()
            result.update(
                first=data["iteration_1"]["proved"],
                second=data["iteration_2"]["proved"],
                reused=data["iteration_2"]["reused"],
                false_control=data["false_control"],
                nodes=out["iteration_nodes"],
                lean_calls=out["lean_calls"],
            )
            ok = (
                result["first"]
                and result["second"]
                and result["reused"]
                and result["nodes"][1] < result["nodes"][0]
                and result["false_control"] == "LEAN_REFUTED"
                and data["twin"]["knockout"] is True
            )
            return ("OBSERVED" if ok else "UNKNOWN"), result, files
        if a == "negative":
            files["withdrawn"] = (self.stage / "invalid/research.jsonl").read_bytes()
            blocked = (
                out.get("status") == "UNKNOWN"
                and out.get("selected", "missing") is None
                and out.get("reason") == "unexpected event sequence"
                and "file" not in out
            )
            result.update(blocked=blocked, receipt=out)
            return ("OBSERVED" if blocked else "UNKNOWN"), result, files
        if out.get("status") != "CHECKED_DEV_ONLY":
            return "UNKNOWN", dict(result, receipt=out), files
        path = Path(out["file"]).resolve()
        require(
            path.parent.parent == self.app and path.name == "Successor.lean", "invalid proof path"
        )
        files["proof"] = path.read_bytes()
        files["receipt"] = path.with_name("result.json").read_bytes()
        receipt = out["check"]
        selected = out["selected"]
        require(
            json.loads(files["receipt"]) == out
            and receipt["status"] == "CHECKED"
            and receipt["proof_sha256"] == sha(files["proof"])
            and receipt["target_sha256"] == sha(selected["statement"].encode())
            and selected["input_sha256"] == sha((self.root / "fixtures/follow.lean").read_bytes())
            and out["parent"]["status"] == "CHECKED"
            and [p["fit"] for p in out["probes"]] == [False, True],
            "receipt mismatch",
        )
        result.update(
            checked=True,
            selected=selected["input_sha256"],
            proof=receipt["proof_sha256"],
            lean_calls=out["lean_calls"],
        )
        return "OBSERVED", result, files

    def dispatch(self, p, seconds):
        a = p["action"]
        if a == "patch":
            return self.apply_patch(p, seconds)
        if a == "study" or (a == "transfer" and not self.stage.exists()):
            self.stage.mkdir()
            for name in p["files"]:
                dest = self.stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.kit / name, dest)
        for name, h in p["files"].items():
            if p["patch_hash"] and name in (
                self.folder + "/run.py",
                self.folder + "/public_research.py",
            ):
                continue
            require(sha((self.stage / name).read_bytes()) == h, "staged kit changed " + name)
        if p["patch_hash"]:
            self.overlay(p)
        if a == "negative":
            (folder,) = self.app.glob("public-*")
            shutil.copytree(folder, self.stage / "invalid")
            shutil.copyfile(folder / "rollback.jsonl", self.stage / "invalid/research.jsonl")
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "SYSTEMROOT",
                "SYSTEMDRIVE",
                "COMSPEC",
                "PATH",
                "PATHEXT",
                "WINDIR",
                "USERPROFILE",
                "APPDATA",
                "PROGRAMFILES",
                "TEMP",
                "TMP",
            }
        }
        env.update(
            PYTHONUTF8="1",
            GIT_NO_LAZY_FETCH="1",
            GIT_TERMINAL_PROMPT="0",
            POWERSHELL_TELEMETRY_OPTOUT="1",
            PYTHONDONTWRITEBYTECODE="1",
        )
        try:
            proc = subprocess.run(
                p["argv"], cwd=self.stage, env=env, capture_output=True, timeout=seconds
            )
        except subprocess.TimeoutExpired as exc:
            return (
                "UNKNOWN",
                dict(reason="TIMEOUT"),
                dict(stdout=exc.stdout or b"", stderr=exc.stderr or b""),
            )
        files = dict(stdout=proc.stdout, stderr=proc.stderr)
        result = dict(exit=proc.returncode)
        if a == "study" and not proc.returncode:
            folder = Path(proc.stdout.decode().strip().splitlines()[-1]).resolve().parent
            require(
                folder.parent == self.app and folder.name.startswith("public-"), "unexpected study"
            )
            files.update(
                {
                    "study/" + s.relative_to(folder).as_posix(): s.read_bytes()
                    for s in folder.rglob("*")
                    if s.is_file()
                }
            )
            report = json.loads(files["study/result.json"])
            result.update(
                folder=folder.name,
                checked=report["proof"].get("proof_binding", {}).get("status") == "CHECKED",
                second=report.get("second_proof"),
                candidate=report.get("candidate_id"),
                successor=report.get("dependent_artifact"),
            )
        elif a == "reopen" and not proc.returncode:
            receipt = json.loads(proc.stdout)
            result.update(
                consistent=receipt["status"] == "DEVELOPMENT_RECORDS_CONSISTENT", receipt=receipt
            )
        elif a == "handoff" and proc.returncode:
            result.update(no_route=b"unrecognized arguments: --choose-successor" in proc.stderr)
            if result["no_route"]:
                return "OBSERVED", result, files
        elif a in ("positive", "negative", "transfer"):
            return self.collect(a, proc, result, files)
        return ("UNKNOWN" if proc.returncode else "OBSERVED"), result, files
