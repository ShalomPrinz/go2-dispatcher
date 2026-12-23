"""Tests for the Claude Code hooks, run as subprocesses with a JSON payload on stdin (.claude/hooks/README.md)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent
ROOT = HOOKS.parent.parent
SESSION = "s1"
sys.path.insert(0, str(HOOKS.parent))
import ownership  # noqa: E402  (the map loader `scope.py` uses; the hooks themselves run as subprocesses)

OWNERSHIP = ownership.load_map()
MAIN_ONLY = tuple(json.loads((HOOKS.parent / "ownership.json").read_text())["main"])


def git(*args: str, cwd: Path) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True, capture_output=True
    )


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A throwaway git repo with one commit, so the hooks never see the real checkout."""
    root = (tmp_path_factory.mktemp("repo") / "proj").resolve()
    root.mkdir()
    git("init", "-q", cwd=root)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=root)
    return root


@pytest.fixture
def tmpdir_env(tmp_path: Path) -> Path:
    """`TMPDIR` for the hook, so the touched-files records land in a pytest tmp dir."""
    (tmp_path / "state").mkdir()
    return tmp_path / "state"


def hook(name: str, payload: object, tmpdir: Path) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"TMPDIR": str(tmpdir)}
    # The temp repo has no project, so `uv run ruff` there resolves ruff on PATH: put this venv's bin first.
    env["PATH"] = os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")])
    # An empty config home, so ruff's defaults apply instead of a user-level ruff.toml.
    env["XDG_CONFIG_HOME"] = str(tmpdir / "xdg-config")
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(HOOKS / name)], input=stdin, capture_output=True, text=True, env=env, timeout=10
    )


def write(path: str, cwd: Path, agent: str | None = None) -> dict[str, object]:
    data: dict[str, object] = {"session_id": SESSION, "cwd": str(cwd), "tool_name": "Write"}
    data["tool_input"] = {"file_path": path, "content": "x"}
    if agent:
        data |= {"agent_id": f"id-{agent}", "agent_type": agent}
    return data


def decision(name: str, payload: object, tmpdir: Path) -> str:
    """`allow` when the hook exits 0 silently, else the reason of its deny JSON."""
    done = hook(name, payload, tmpdir)
    assert done.returncode == 0, done.stderr
    if not done.stdout.strip():
        return "allow"
    out = json.loads(done.stdout)["hookSpecificOutput"]
    assert (out["hookEventName"], out["permissionDecision"]) == ("PreToolUse", "deny")
    return out["permissionDecisionReason"]


def test_scope_main_session_and_builtin_agents_denied_packages_only(repo: Path, tmpdir_env: Path) -> None:
    for agent in (None, "general-purpose"):
        for rel in (
            "dispatcher/loop.py",
            "skills/x/SKILL.md",
            "contract/x.py",
            "services/robot/x.py",
            "services/backend/x.py",
        ):
            reason = decision("scope.py", write(rel, repo, agent), tmpdir_env)
            assert rel in reason and "in a package" in reason
        for rel in ("docs/roadmap.md", "tests/test_x.py", ".claude/settings.json", "README.md"):
            assert decision("scope.py", write(rel, repo, agent), tmpdir_env) == "allow"


def test_scope_project_agent_allowed_in_scope_and_denied_outside(repo: Path, tmpdir_env: Path) -> None:
    for rel in ("dispatcher/loop.py", "tests/integration/test_x.py", str(repo / "docs/safety.md")):
        assert decision("scope.py", write(rel, repo, "dispatcher-dev"), tmpdir_env) == "allow"
    reason = decision("scope.py", write("skills/x.py", repo, "dispatcher-dev"), tmpdir_env)
    assert "outside the dispatcher-dev scope" in reason and "In scope of: skills-dev" in reason
    for rel, agent in (
        ("contract/x.py", "contract-dev"),
        ("services/robot/backends/x.py", "robot-dev"),
        ("services/backend/dds.py", "robot-dev"),
        ("services/sdk/clients.py", "robot-dev"),
        ("services/vision/docs/vision.md", "vision-dev"),
    ):
        assert decision("scope.py", write(rel, repo, agent), tmpdir_env) == "allow"
        assert f"In scope of: {agent}" in decision("scope.py", write(rel, repo, "dispatcher-dev"), tmpdir_env)
    assert decision("scope.py", write("contract/x.py", repo, "skills-dev"), tmpdir_env) != "allow"
    assert decision("scope.py", write("services/__init__.py", repo), tmpdir_env) == "allow"
    for rel in ("tests/test_x.py", "docs/README.md", ".claude/settings.json"):
        assert decision("scope.py", write(rel, repo, "dispatcher-dev"), tmpdir_env) != "allow"


def test_scope_nested_folder_goes_to_the_more_specific_owner(repo: Path, tmpdir_env: Path) -> None:
    exclusive = ownership.load_exclusive()
    assert ownership.owners(OWNERSHIP[0], "skills/openclaw/generate.py", exclusive) == "openclaw-dev"  # type: ignore[index]
    assert ownership.owners(OWNERSHIP[0], "skills/walk/walk.py", exclusive) == "skills-dev"  # type: ignore[index]
    assert decision("scope.py", write("skills/openclaw/generate.py", repo, "openclaw-dev"), tmpdir_env) == "allow"
    for agent in ("skills-dev", "tests-dev"):
        reason = decision("scope.py", write("skills/openclaw/generate.py", repo, agent), tmpdir_env)
        assert "outside the" in reason and "In scope of: openclaw-dev" in reason
    assert decision("scope.py", write("skills/walk/walk.py", repo, "openclaw-dev"), tmpdir_env) != "allow"
    assert decision("scope.py", write("skills/walk/walk.py", repo, "skills-dev"), tmpdir_env) == "allow"
    # shared and nested-by-design entries are unchanged
    for agent in ("skills-dev", "tests-dev"):
        assert decision("scope.py", write("skills/tests/test_x.py", repo, agent), tmpdir_env) == "allow"
    shared = ownership.owners(OWNERSHIP[0], "tests/integration/test_x.py", exclusive)  # type: ignore[index]
    assert {"dispatcher-dev", "skills-dev", "robot-dev", "tests-dev"} <= set(shared.split(", "))
    assert "openclaw-dev" not in shared


def test_scope_reviewer_denied_everything(repo: Path, tmpdir_env: Path) -> None:
    for rel in ("README.md", "docs/roadmap.md", "tests/test_x.py", ".claude/hooks/x.py"):
        assert "outside the reviewer scope" in decision("scope.py", write(rel, repo, "reviewer"), tmpdir_env)


def test_scope_conftest_anywhere_for_tests_dev(repo: Path, tmpdir_env: Path) -> None:
    for rel in ("conftest.py", "dispatcher/tests/conftest.py", "skills/x/conftest.py"):
        assert decision("scope.py", write(rel, repo, "tests-dev"), tmpdir_env) == "allow"
    assert decision("scope.py", write("skills/x/notconftest.py", repo, "tests-dev"), tmpdir_env) != "allow"


def test_scope_worktree_checked_like_the_checkout(repo: Path, tmpdir_env: Path, tmp_path: Path) -> None:
    worktree = tmp_path / "proj-wt"
    git("worktree", "add", "-q", "--detach", str(worktree), cwd=repo)
    try:
        assert decision("scope.py", write(str(worktree / "skills/x.py"), repo, "skills-dev"), tmpdir_env) == "allow"
        assert "in a package" in decision("scope.py", write(str(worktree / "skills/x.py"), repo), tmpdir_env)
    finally:
        git("worktree", "remove", "--force", str(worktree), cwd=repo)


def test_scope_allows_outside_the_project_and_bad_payloads(repo: Path, tmpdir_env: Path, tmp_path: Path) -> None:
    outside = tmp_path / "loose"  # pytest tmp dirs are outside any git tree
    outside.mkdir()
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    git("init", "-q", cwd=scratch)
    for path in (str(outside / "dispatcher/x.py"), str(scratch / "dispatcher/x.py")):
        assert decision("scope.py", write(path, repo, "reviewer"), tmpdir_env) == "allow"
    for bad in ("", "not json", "[]", {"cwd": str(repo), "tool_input": "dispatcher/x.py"}, {"cwd": str(repo)}):
        assert decision("scope.py", bad, tmpdir_env) == "allow"


def test_touched_records_per_caller_and_only_project_paths(repo: Path, tmpdir_env: Path, tmp_path: Path) -> None:
    for payload in (write("a.py", repo), write("b.py", repo, "skills-dev"), write(str(tmp_path / "c.py"), repo)):
        done = hook("touched.py", payload, tmpdir_env)
        assert (done.returncode, done.stdout) == (0, "")
    records = {p.name: p.read_text().splitlines() for p in tmpdir_env.iterdir()}
    assert records == {
        f"claude-touched-{SESSION}-main": [str(repo / "a.py")],
        f"claude-touched-{SESSION}-id-skills-dev": [str(repo / "b.py")],
    }


@pytest.mark.parametrize("name", ["lint.py", "typecheck.py"])
def test_stop_hooks_exit_at_once_when_stop_hook_active(name: str, repo: Path, tmpdir_env: Path) -> None:
    done = hook(name, {"session_id": SESSION, "cwd": str(repo), "stop_hook_active": True}, tmpdir_env)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def status(done: subprocess.CompletedProcess[str]) -> str:
    """The `systemMessage` of a Stop hook that exited 0 with its one JSON object."""
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)["systemMessage"]


def test_lint_blocks_once_then_rechecks_only_after_a_new_write(repo: Path, tmpdir_env: Path) -> None:
    """Block, loop breaker, pass, then the `lint-checked` offset: nothing touched until the next write."""
    path = repo / "stop_lint.py"
    path.write_text("def f():\n    x=1\n")  # F841, which neither format nor the I fix removes
    stop = {"session_id": SESSION, "cwd": str(repo), "stop_hook_active": False}
    assert hook("touched.py", write(str(path), repo), tmpdir_env).returncode == 0

    done = hook("lint.py", stop, tmpdir_env)
    assert (done.returncode, done.stdout) == (2, "")
    assert done.stderr.startswith("ruff check failed; fix the lint errors before stopping:") and "F841" in done.stderr
    assert path.read_text() == "def f():\n    x = 1\n"  # formatted before the lint
    assert status(hook("lint.py", stop, tmpdir_env)) == (
        "format - · lint ✗ unchanged since the last block; not blocking again (run uv run ruff check .)"
    )

    path.write_text("def f():\n    return 1\n")  # fixed with no new record: the offset kept it pending
    assert status(hook("lint.py", stop, tmpdir_env)) == "format - · lint ✓ (1 files)"
    record = (tmpdir_env / f"claude-touched-{SESSION}-main").read_text()
    assert (tmpdir_env / f"claude-lint-checked-{SESSION}-main").read_text() == f"{len(record)}\n"
    assert not (tmpdir_env / f"claude-lint-{SESSION}-main").exists()
    assert status(hook("lint.py", stop, tmpdir_env)) == "format - · lint -"

    assert hook("touched.py", write(str(path), repo), tmpdir_env).returncode == 0
    assert status(hook("lint.py", stop, tmpdir_env)) == "format - · lint ✓ (1 files)"


def test_typecheck_reports_nothing_touched(repo: Path, tmpdir_env: Path) -> None:
    stop = {"session_id": SESSION, "cwd": str(repo), "stop_hook_active": False}
    assert status(hook("typecheck.py", stop, tmpdir_env)) == "types -"


def test_ownership_paths_exist_in_the_repo() -> None:
    """Every map path exists, except `**/name` patterns (files that may not exist yet)."""
    assert OWNERSHIP is not None, "ownership.json missing or malformed"
    scopes, packages = OWNERSHIP
    planned = {"skills/openclaw/"}  # agent set up before its folder; drop once the folder exists
    for p in {p for ps in scopes.values() for p in ps} | set(packages) | set(MAIN_ONLY):
        assert p.startswith("**/") or p in planned or (ROOT / p).exists(), p


def test_ownership_agents_have_agent_files() -> None:
    assert OWNERSHIP is not None
    for agent in OWNERSHIP[0]:
        assert (HOOKS.parent / "agents" / f"{agent}.md").is_file(), agent


def test_every_indexed_doc_has_one_kind_of_writer() -> None:
    """Each doc in the docs/README.md tables is writable by an agent or listed under `main`, never both."""
    assert OWNERSHIP is not None
    scopes = OWNERSHIP[0]
    index = ROOT / "docs" / "README.md"
    rows = [line for line in index.read_text().splitlines() if line.startswith("| [")]
    docs = {
        (index.parent / m).resolve().relative_to(ROOT).as_posix() for r in rows for m in re.findall(r"\]\(([^)]+)\)", r)
    }
    assert docs
    for doc in sorted(docs | set(MAIN_ONLY)):
        writers = [a for a, ps in scopes.items() if ownership.covers(ps, doc)]
        assert bool(writers) != (doc in MAIN_ONLY), (doc, writers)


def edit_text(path: str, cwd: Path, **tool_input: str) -> dict[str, object]:
    return {"session_id": SESSION, "cwd": str(cwd), "tool_input": {"file_path": path} | tool_input}


def test_real_backend_blocked_in_toml_and_env_allowed_otherwise(repo: Path, tmpdir_env: Path) -> None:
    cases = [
        (edit_text("config.toml", repo, old_string="x", new_string='[robot]\nbackend = "real"'), True),
        (edit_text("config.toml", repo, old_string="x", new_string="backend='real'"), True),
        (edit_text("config.toml", repo, content='robot = { backend="real" }'), True),
        (edit_text("run.sh", repo, content="GO2_BACKEND=real uv run go2"), True),
        (edit_text("config.toml", repo, new_string='backend = "stub"'), False),
        (edit_text("docs/safety.md", repo, new_string='`robot.backend = "real"` and GO2_BACKEND=real'), False),
        (edit_text("notes.py", repo, content='backend = "real"'), False),
    ]
    for payload, blocked in cases:
        reason = decision("real_backend.py", payload, tmpdir_env)
        assert (reason != "allow") == blocked, payload
        if blocked:
            assert "docs/safety.md" in reason
    notebook = {
        "session_id": SESSION,
        "cwd": str(repo),
        "tool_input": {"notebook_path": "n.ipynb", "new_source": "GO2_BACKEND=real"},
    }
    assert decision("real_backend.py", notebook, tmpdir_env) != "allow"
    assert decision("real_backend.py", "not json", tmpdir_env) == "allow"
