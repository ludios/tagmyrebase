"""
Tests for --tag-upstream.  Each test builds an upstream repository and a clone
of it with a scripted history, runs tagmyrebase in the clone, and checks which
commit the upstream tag points to.

Run from the repository's top directory with:

	uv run --with pytest pytest test/
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parent.parent / "tagmyrebase"

# Inherited GIT_* variables could make git use another repository (GIT_DIR,
# which git hooks set) or change its behavior (GIT_CONFIG_COUNT, ...).
ENV = {
	**{name: value for name, value in os.environ.items() if not name.startswith("GIT_")},
	"GIT_CONFIG_GLOBAL":   "/dev/null",
	"GIT_CONFIG_NOSYSTEM": "1",
	"GIT_AUTHOR_NAME":     "Test",
	"GIT_AUTHOR_EMAIL":    "test@example.com",
	"GIT_COMMITTER_NAME":  "Test",
	"GIT_COMMITTER_EMAIL": "test@example.com",
}


def git(cwd: Path, *args: str) -> str:
	"""
	Run git with the arguments args in the directory cwd, and return its
	stdout without surrounding whitespace.
	"""
	return subprocess.run(["git", *args], cwd=cwd, env=ENV, stdin=subprocess.DEVNULL,
		stdout=subprocess.PIPE, encoding="utf-8", check=True).stdout.strip()


def run_script(cwd: Path, *args: str, env: dict[str, str] = ENV) -> subprocess.CompletedProcess[str]:
	"""
	Run tagmyrebase with the arguments args in the directory cwd, with the
	Python that runs the tests, and return the finished process, with its
	stdout and stderr.
	"""
	return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, env=env,
		stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8")


class Repos:
	"""
	An upstream repository whose branch main starts at the commit `base`, and a
	clone of it, whose branch main tracks upstream's main.  The clone can use
	every object in the upstream repository, so a test can point the clone's
	refs at upstream commits that it hasn't fetched.  Every commit has an empty
	tree, so commits are made with `git commit-tree` and never conflict.
	"""
	def __init__(self, tmp_path: Path) -> None:
		self.up    = tmp_path / "up"
		self.clone = tmp_path / "clone"
		git(tmp_path, "init", "-q", "-b", "main", "up")
		self.base = self.make_commit(self.up, "base")
		self.set_up_branch("main", self.base)
		git(tmp_path, "clone", "-q", "--shared", "up", "clone")

	def make_commit(self, repo: Path, message: str, *parents: str) -> str:
		"""
		Create a commit in repo with the given message and parents, and return
		its hash.
		"""
		tree = git(repo, "mktree")
		parent_args = [arg for parent in parents for arg in ("-p", parent)]
		return git(repo, "commit-tree", *parent_args, "-m", message, tree)

	def up_commit(self, message: str, *parents: str) -> str:
		"""Create a commit in the upstream repository, and return its hash."""
		return self.make_commit(self.up, message, *parents)

	def local_commit(self, message: str, *parents: str) -> str:
		"""Create a commit in the clone, and return its hash."""
		return self.make_commit(self.clone, message, *parents)

	def set_up_branch(self, branch: str, commit: str) -> None:
		"""Point the upstream repository's branch at commit."""
		git(self.up, "update-ref", f"refs/heads/{branch}", commit)

	def set_head(self, commit: str) -> None:
		"""Point the clone's main (its HEAD) at commit."""
		git(self.clone, "update-ref", "refs/heads/main", commit)

	def fetch(self) -> None:
		"""Fetch in the clone, which writes to the reflog of each ref that moves."""
		git(self.clone, "fetch", "-q")

	def move_upstream_silently(self, commit: str) -> None:
		"""
		Point the clone's origin/main at commit, and then delete the reflog entry
		for that move, as if syncthing had brought the ref from another machine.
		"""
		git(self.clone, "update-ref", "refs/remotes/origin/main", commit)
		git(self.clone, "reflog", "delete", "refs/remotes/origin/main@{0}")

	def tag_upstream(self) -> tuple[str, str]:
		"""
		Run `tagmyrebase -u U` in the clone.  Return the commit that the tag U
		points to, and what tagmyrebase printed to stderr.
		"""
		result = run_script(self.clone, "-u", "U")
		result.check_returncode()
		return git(self.clone, "rev-parse", "U^{commit}"), result.stderr


@pytest.fixture
def repos(tmp_path: Path) -> Repos:
	return Repos(tmp_path)


def test_after_pull_rebase(repos: Repos) -> None:
	repos.set_head(repos.local_commit("patch", repos.base))
	a = repos.up_commit("a", repos.base)
	repos.set_up_branch("main", a)
	git(repos.clone, "pull", "-q", "--rebase")
	assert repos.tag_upstream() == (a, "")


def test_force_push_after_rebase(repos: Repos) -> None:
	a = repos.up_commit("a", repos.base)
	repos.set_up_branch("main", a)
	repos.fetch()
	repos.set_head(repos.local_commit("patch", a))
	repos.set_up_branch("main", repos.up_commit("a2", repos.base))
	repos.fetch()
	assert repos.tag_upstream() == (a, "")


def test_silent_move_then_rebase(repos: Repos) -> None:
	a = repos.up_commit("a", repos.base)
	repos.set_up_branch("main", a)
	repos.fetch()
	b = repos.up_commit("b", a)
	repos.set_up_branch("main", b)
	repos.move_upstream_silently(b)
	repos.set_head(repos.local_commit("patch", b))
	assert repos.tag_upstream() == (b, "")


def test_silent_moves_after_rebase(repos: Repos) -> None:
	a = repos.up_commit("a", repos.base)
	repos.set_up_branch("main", a)
	repos.fetch()
	b = repos.up_commit("b", a)
	repos.move_upstream_silently(b)
	repos.set_head(repos.local_commit("patch", b))
	repos.move_upstream_silently(repos.up_commit("c", b))
	assert repos.tag_upstream() == (b, "")


def test_merged_side_branch_and_stale_reflog(repos: Repos) -> None:
	"""
	The branch was rebased onto t and then merged side commit s; upstream was
	then force-pushed to a merge of base and s, without a reflog entry.  The
	fork point t and the merge base s are both newest, and t wins because
	upstream pointed to it.
	"""
	t = repos.up_commit("t", repos.base)
	s = repos.up_commit("s", repos.base)
	repos.set_up_branch("main", t)
	repos.set_up_branch("side", s)
	repos.fetch()
	repos.set_head(repos.local_commit("patch", repos.local_commit("merge side", t, s)))
	x = repos.up_commit("x", repos.base, s)
	repos.set_up_branch("main", x)
	repos.move_upstream_silently(x)
	assert repos.tag_upstream() == (t, "")


def test_fork_point_is_one_of_several_merge_bases(repos: Repos) -> None:
	a = repos.up_commit("a", repos.base)
	b = repos.up_commit("b", repos.base)
	repos.set_up_branch("main", a)
	repos.set_up_branch("side", b)
	repos.fetch()
	patch = repos.local_commit("patch", a)
	repos.set_head(repos.local_commit("patch 2", repos.local_commit("merge b", patch, b)))
	m = repos.up_commit("merge b upstream", a, b)
	repos.set_up_branch("main", m)
	repos.move_upstream_silently(m)
	assert repos.tag_upstream() == (a, "")


def test_upstream_tip_wins_a_tie(repos: Repos) -> None:
	"""
	Upstream was force-pushed from f to u without a reflog entry, and the
	branch contains both.  The fork point f and upstream's u are both newest,
	and u wins.
	"""
	f = repos.up_commit("f", repos.base)
	repos.set_up_branch("main", f)
	repos.fetch()
	u = repos.up_commit("u", repos.base)
	repos.move_upstream_silently(u)
	repos.set_head(repos.local_commit("patch", repos.local_commit("merge f", u, f)))
	assert repos.tag_upstream() == (u, "")


def test_fork_point_without_merge_base(repos: Repos) -> None:
	a = repos.up_commit("a", repos.base)
	repos.set_up_branch("main", a)
	repos.fetch()
	repos.set_head(repos.local_commit("patch", a))
	repos.set_up_branch("main", repos.up_commit("new root"))
	repos.fetch()
	assert repos.tag_upstream() == (a, "")


def test_ambiguous_candidates_warn(repos: Repos) -> None:
	x = repos.up_commit("x", repos.base)
	y = repos.up_commit("y", repos.base)
	repos.set_up_branch("x", x)
	repos.set_up_branch("y", y)
	repos.fetch()
	repos.set_head(repos.local_commit("patch", repos.local_commit("merge x y", x, y)))
	repos.set_up_branch("main", repos.up_commit("merge x y upstream", x, y))
	repos.fetch()
	commit, stderr = repos.tag_upstream()
	assert commit in (x, y)
	assert stderr.startswith("Warning: ")


def test_outside_a_repository(tmp_path: Path) -> None:
	env = {**ENV, "GIT_CEILING_DIRECTORIES": str(tmp_path.parent)}
	result = run_script(tmp_path, "-u", "U", env=env)
	assert result.returncode == 2
	assert "Traceback" not in result.stderr
	assert "Stopped because `git show-ref" in result.stderr


def test_no_common_ancestor(repos: Repos) -> None:
	repos.set_head(repos.local_commit("unrelated root"))
	result = run_script(repos.clone, "-u", "U")
	assert result.returncode == 2
	assert "no common ancestor" in result.stderr
