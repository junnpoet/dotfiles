#!/usr/bin/env python3
"""Integration tests for ws-repo using isolated temporary Git repositories."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_PATH = Path(__file__).resolve().parent.parent / "ws-repo"


def load_ws_repo():
    loader = importlib.machinery.SourceFileLoader("ws_repo", str(SCRIPT_PATH))
    spec = importlib.util.spec_from_loader("ws_repo", loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ws_repo"] = mod
    loader.exec_module(mod)
    return mod


ws_repo = load_ws_repo()


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


class WsRepoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.workspace = self.base / "Workspace"
        self.remotes = self.base / "Remotes"
        self.workspace.mkdir()
        self.remotes.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def make_synced_repo(self, rel_dir: str) -> tuple[Path, Path]:
        remote_dir = self.remotes / (rel_dir.replace("/", "_") + ".git")
        remote_dir.mkdir(parents=True)
        git(remote_dir, "init", "--bare")

        repo_dir = self.workspace / rel_dir
        repo_dir.mkdir(parents=True)
        git(repo_dir, "init", "-b", "main")
        git(repo_dir, "config", "--local", "user.name", "Test Architect")
        git(repo_dir, "config", "--local", "user.email", "test@example.com")
        git(repo_dir, "remote", "add", "origin", str(remote_dir))

        (repo_dir / ".gitignore").write_text(".env\n.env.local\nnode_modules/\n", encoding="utf-8")
        (repo_dir / "README.md").write_text("# Sample\n", encoding="utf-8")
        (repo_dir / "backend").mkdir()
        (repo_dir / "backend" / "app.py").write_text("print('ok')\n", encoding="utf-8")
        git(repo_dir, "add", ".")
        git(repo_dir, "commit", "-m", "initial commit")
        git(repo_dir, "push", "-u", "origin", "main")
        return repo_dir, remote_dir

    def test_audit_blocks_dirty_unpushed_stash_and_no_remote(self) -> None:
        repo, _ = self.make_synced_repo("0_Work/Project (Demo)")
        self.assertTrue(ws_repo.audit_project(repo).safe)

        # Uncommitted change
        (repo / "README.md").write_text("# Modified\n", encoding="utf-8")
        audit = ws_repo.audit_project(repo)
        self.assertFalse(audit.safe)
        self.assertTrue(any("uncommitted" in b for b in audit.blockers))

        # Stash it -> blocked by stash
        git(repo, "stash")
        audit = ws_repo.audit_project(repo)
        self.assertFalse(audit.safe)
        self.assertTrue(any("stash" in b for b in audit.blockers))
        git(repo, "stash", "drop")

        # Unpushed commit -> blocked by ahead
        (repo / "README.md").write_text("# Unpushed\n", encoding="utf-8")
        git(repo, "add", "README.md")
        git(repo, "commit", "-m", "local only")
        audit = ws_repo.audit_project(repo)
        self.assertFalse(audit.safe)
        self.assertTrue(any("unpushed" in b for b in audit.blockers))

        # Local-only branch without upstream AND unpushed commit -> blocked
        git(repo, "push")
        git(repo, "checkout", "-b", "feature/local-only")
        (repo / "local.txt").write_text("unpushed\n", encoding="utf-8")
        git(repo, "add", "local.txt")
        git(repo, "commit", "-m", "unpushed on local-only branch")
        audit = ws_repo.audit_project(repo)
        self.assertFalse(audit.safe)
        self.assertTrue(any("unpushed commit" in b for b in audit.blockers))

        # No remote -> blocked
        git(repo, "checkout", "main")
        git(repo, "branch", "-D", "feature/local-only")
        git(repo, "remote", "remove", "origin")
        audit = ws_repo.audit_project(repo)
        self.assertFalse(audit.safe)
        self.assertTrue(any("no remote" in b for b in audit.blockers))

    def test_prune_and_restore_roundtrip_preserves_env_branches_and_config(self) -> None:
        repo, _ = self.make_synced_repo("3_Hackathons/Hack 2026 (Test)/app")

        # Create a second tracked branch
        git(repo, "checkout", "-b", "feature/ui")
        (repo / "ui.txt").write_text("ui\n", encoding="utf-8")
        git(repo, "add", "ui.txt")
        git(repo, "commit", "-m", "add ui")
        git(repo, "push", "-u", "origin", "feature/ui")

        # Add ignored local config files + cache dir
        (repo / ".env.local").write_text("SECRET_TOKEN=keep-me\n", encoding="utf-8")
        (repo / "backend" / ".env").write_text("DB_URL=postgres://local\n", encoding="utf-8")
        (repo / "node_modules" / "pkg").mkdir(parents=True)
        (repo / "node_modules" / "pkg" / "index.js").write_text("x" * 1024, encoding="utf-8")

        # Dry run must not mutate anything
        ok, msg = ws_repo.prune_project(repo, dry_run=True, permanent=True)
        self.assertTrue(ok, msg)
        self.assertTrue((repo / ".git").exists())
        self.assertFalse((repo / ws_repo.STUB_FILENAME).exists())

        # Real prune (permanent in temp test dir so we don't touch user's real trash)
        ok, msg = ws_repo.prune_project(repo, dry_run=False, permanent=True)
        self.assertTrue(ok, msg)

        # Folder stays, .git & code & cache gone, stub & .env files preserved
        self.assertTrue(repo.exists())
        self.assertFalse((repo / ".git").exists())
        self.assertFalse((repo / "README.md").exists())
        self.assertFalse((repo / "node_modules").exists())
        self.assertTrue((repo / ws_repo.STUB_FILENAME).exists())
        self.assertEqual((repo / ".env.local").read_text(encoding="utf-8"), "SECRET_TOKEN=keep-me\n")
        self.assertEqual((repo / "backend" / ".env").read_text(encoding="utf-8"), "DB_URL=postgres://local\n")

        # Discovery sees it as ARCHIVED
        discovered = ws_repo.discover_projects(self.workspace)
        self.assertEqual(discovered, [repo])
        archived_audit = ws_repo.audit_project(repo)
        self.assertEqual(archived_audit.state, "ARCHIVED")

        # Restore in-place
        ok, msg = ws_repo.restore_project(repo, dry_run=False)
        self.assertTrue(ok, msg)

        self.assertTrue((repo / ".git").exists())
        self.assertFalse((repo / ws_repo.STUB_FILENAME).exists())
        self.assertEqual((repo / "ui.txt").read_text(encoding="utf-8"), "ui\n")
        self.assertEqual((repo / ".env.local").read_text(encoding="utf-8"), "SECRET_TOKEN=keep-me\n")
        self.assertEqual((repo / "backend" / ".env").read_text(encoding="utf-8"), "DB_URL=postgres://local\n")
        self.assertEqual(git(repo, "symbolic-ref", "--short", "HEAD"), "feature/ui")
        self.assertEqual(git(repo, "config", "--local", "user.name"), "Test Architect")
        self.assertEqual(git(repo, "config", "--local", "user.email"), "test@example.com")

        branches = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines()
        self.assertCountEqual(branches, ["main", "feature/ui"])

    def test_failed_restore_rolls_back_git_and_keeps_stub(self) -> None:
        repo, remote = self.make_synced_repo("4_University/TestRepo")
        ok, _ = ws_repo.prune_project(repo, dry_run=False, permanent=True)
        self.assertTrue(ok)

        # Break the remote URL in stub
        stub_path = repo / ws_repo.STUB_FILENAME
        stub = json.loads(stub_path.read_text(encoding="utf-8"))
        stub["remotes"]["origin"] = str(self.base / "nonexistent.git")
        stub_path.write_text(json.dumps(stub), encoding="utf-8")

        ok, msg = ws_repo.restore_project(repo, dry_run=False)
        self.assertFalse(ok)
        self.assertIn("git fetch failed", msg)
        self.assertFalse((repo / ".git").exists())
        self.assertTrue(stub_path.exists())

    def test_ui_stays_open_after_prune_and_refreshes_list(self) -> None:
        from unittest import mock

        repo, _ = self.make_synced_repo("0_Work/KeepOpen")
        args = ws_repo.build_parser().parse_args(["--root", str(self.workspace), "ui", "--permanent"])

        seen_inputs: list[str] = []
        seen_cmds: list[list[str]] = []
        calls = 0

        def fake_run(cmd, *a, **kw):
            nonlocal calls
            if cmd and Path(cmd[0]).name == "fzf":
                calls += 1
                seen_cmds.append(list(cmd))
                seen_inputs.append(kw.get("input", ""))
                if calls == 1:
                    # With --expect=ctrl-r, normal Enter prints an empty key line first
                    return subprocess.CompletedProcess(cmd, 0, stdout="\n" + kw["input"] + "\n", stderr="")
                # Press ESC on the second pass
                return subprocess.CompletedProcess(cmd, 130, stdout="", stderr="")
            return orig_run(cmd, *a, **kw)

        orig_run = subprocess.run
        orig_which = ws_repo.shutil.which
        with (
            mock.patch.object(ws_repo.shutil, "which", side_effect=lambda name: "/usr/bin/fzf" if name == "fzf" else orig_which(name)),
            mock.patch.object(ws_repo.subprocess, "run", side_effect=fake_run),
            mock.patch.object(ws_repo, "confirm_action", return_value=True),
        ):
            rc = ws_repo.cmd_ui(args)

        self.assertEqual(rc, 0)
        self.assertEqual(calls, 2)
        self.assertIn("--cycle", seen_cmds[0])
        self.assertIn("--expect=ctrl-r", seen_cmds[0])
        self.assertIn("[SAFE]", seen_inputs[0])
        self.assertIn("[ARCHIVED]", seen_inputs[1])

    def test_ui_ctrl_r_refreshes_list_without_pruning(self) -> None:
        from unittest import mock

        repo, _ = self.make_synced_repo("0_Work/RefreshMe")
        # Make repo temporarily dirty so it starts as UNSAFE
        dirty_file = repo / "temp.txt"
        dirty_file.write_text("dirty\n", encoding="utf-8")
        args = ws_repo.build_parser().parse_args(["--root", str(self.workspace), "ui", "--permanent"])

        seen_inputs: list[str] = []
        seen_cmds: list[list[str]] = []
        calls = 0

        def fake_run(cmd, *a, **kw):
            nonlocal calls
            if cmd and Path(cmd[0]).name == "fzf":
                calls += 1
                seen_cmds.append(list(cmd))
                seen_inputs.append(kw.get("input", ""))
                if calls == 1:
                    # Clean the repo externally, then press Ctrl-R
                    dirty_file.unlink()
                    return subprocess.CompletedProcess(cmd, 0, stdout="ctrl-r\n" + kw["input"] + "\n", stderr="")
                return subprocess.CompletedProcess(cmd, 130, stdout="", stderr="")
            return orig_run(cmd, *a, **kw)

        orig_run = subprocess.run
        orig_which = ws_repo.shutil.which
        with (
            mock.patch.object(ws_repo.shutil, "which", side_effect=lambda name: "/usr/bin/fzf" if name == "fzf" else orig_which(name)),
            mock.patch.object(ws_repo.subprocess, "run", side_effect=fake_run),
        ):
            rc = ws_repo.cmd_ui(args)

        self.assertEqual(rc, 0)
        self.assertEqual(calls, 2)
        self.assertIn("[UNSAFE]", seen_inputs[0])
        self.assertIn("[SAFE]", seen_inputs[1])
        self.assertTrue(any("Refreshed" in arg for arg in seen_cmds[1]))
        self.assertTrue((repo / ".git").exists())

    def test_info_lists_unpreserved_untracked_and_ignored_items(self) -> None:
        import io
        from contextlib import redirect_stdout

        repo, _ = self.make_synced_repo("0_Work/PreviewItems")
        (repo / ".gitignore").write_text(".env\n.env.local\nnode_modules/\n*.sqlite\n", encoding="utf-8")
        git(repo, "add", ".gitignore")
        git(repo, "commit", "-m", "ignore sqlite")
        git(repo, "push")

        # Preserved ignored files (should NOT appear in trashed list)
        (repo / ".env.local").write_text("KEY=1\n", encoding="utf-8")
        (repo / "backend" / ".env").write_text("DB=1\n", encoding="utf-8")
        # Unpreserved ignored & untracked items (SHOULD appear in trashed list)
        (repo / "node_modules" / "pkg").mkdir(parents=True)
        (repo / "node_modules" / "pkg" / "index.js").write_text("ok\n", encoding="utf-8")
        (repo / "data.sqlite").write_text("db\n", encoding="utf-8")
        (repo / "notes.txt").write_text("untracked\n", encoding="utf-8")

        buf = io.StringIO()
        args = ws_repo.build_parser().parse_args(["info", str(repo)])
        with redirect_stdout(buf):
            rc = ws_repo.cmd_info(args)

        self.assertEqual(rc, 0)
        out = buf.getvalue()
        trashed_section = out.split("Untracked/ignored moved to trash (not preserved):")[1]
        trashed_section = trashed_section.split("Safety blockers:")[0]
        self.assertIn("node_modules/", trashed_section)
        self.assertIn("data.sqlite", trashed_section)
        self.assertIn("notes.txt", trashed_section)
        self.assertNotIn(".env.local", trashed_section)
        self.assertNotIn("backend/.env", trashed_section)
        self.assertNotIn("README.md", trashed_section)

    def test_info_with_size_bytes_skips_du_and_ui_refreshes_incrementally(self) -> None:
        import io
        from contextlib import redirect_stdout
        from unittest import mock

        repo_a, _ = self.make_synced_repo("0_Work/RepoA")
        repo_b, _ = self.make_synced_repo("0_Work/RepoB")

        # 1) ws-repo info --size-bytes must skip dir_size_bytes
        buf = io.StringIO()
        info_args = ws_repo.build_parser().parse_args(["info", "--size-bytes", "2048", str(repo_a)])
        with mock.patch.object(ws_repo, "dir_size_bytes", side_effect=AssertionError("should not call dir_size_bytes")):
            with redirect_stdout(buf):
                rc = ws_repo.cmd_info(info_args)
        self.assertEqual(rc, 0)
        self.assertIn("Size:    2.0 KB", buf.getvalue())

        # 2) cmd_ui incremental refresh only re-audits mutated repo_a, not repo_b
        ui_args = ws_repo.build_parser().parse_args(["--root", str(self.workspace), "ui", "--permanent"])
        audited_paths: list[Path] = []
        orig_audit = ws_repo.audit_project

        def spy_audit(path, **kw):
            audited_paths.append(Path(path).resolve())
            return orig_audit(path, **kw)

        calls = 0
        orig_run = subprocess.run
        orig_which = ws_repo.shutil.which

        def fake_run(cmd, *a, **kw):
            nonlocal calls
            if cmd and Path(cmd[0]).name == "fzf":
                calls += 1
                if calls == 1:
                    # Select only RepoA
                    repo_a_line = next(l for l in kw["input"].splitlines() if "RepoA" in l)
                    return subprocess.CompletedProcess(cmd, 0, stdout="\n" + repo_a_line + "\n", stderr="")
                return subprocess.CompletedProcess(cmd, 130, stdout="", stderr="")
            return orig_run(cmd, *a, **kw)

        with (
            mock.patch.object(ws_repo, "audit_project", side_effect=spy_audit),
            mock.patch.object(ws_repo.shutil, "which", side_effect=lambda name: "/usr/bin/fzf" if name == "fzf" else orig_which(name)),
            mock.patch.object(ws_repo.subprocess, "run", side_effect=fake_run),
            mock.patch.object(ws_repo, "confirm_action", return_value=True),
        ):
            rc = ws_repo.cmd_ui(ui_args)

        self.assertEqual(rc, 0)
        # RepoB audited only once (initial scan); RepoA audited on initial scan + prune + incremental refresh
        self.assertEqual(audited_paths.count(repo_b.resolve()), 1)
        self.assertGreaterEqual(audited_paths.count(repo_a.resolve()), 2)

    def test_branch_without_upstream_is_safe_when_commits_in_remote_and_restores(self) -> None:
        repo, _ = self.make_synced_repo("0_Work/MergedNoUpstream")
        # Create local branch with no upstream pointing to commit already in origin/main
        git(repo, "checkout", "-b", "develop")
        expected_sha = git(repo, "rev-parse", "HEAD")

        audit = ws_repo.audit_project(repo)
        self.assertTrue(audit.safe, audit.blockers)

        ok, msg = ws_repo.prune_project(repo, dry_run=False, permanent=True)
        self.assertTrue(ok, msg)

        ok, msg = ws_repo.restore_project(repo, dry_run=False)
        self.assertTrue(ok, msg)
        self.assertEqual(git(repo, "symbolic-ref", "--short", "HEAD"), "develop")
        self.assertEqual(git(repo, "rev-parse", "HEAD"), expected_sha)
        branches = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines()
        self.assertCountEqual(branches, ["main", "develop"])


if __name__ == "__main__":
    unittest.main()
