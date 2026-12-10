"""
Tests for --tag-upstream.  Most tests build an upstream repository and a clone
of it with a scripted history, run tagmyrebase in the clone, and check which
commit the upstream tag points to; the others check how tagmyrebase fails.

Run from the repository's top directory with:

	uv run --with pytest pytest test/
"""

import os
import shutil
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


def git(cwd: Path, *args: str, env: dict[str, str] = ENV) -> str:
	"""
	Run git with the arguments args in the directory cwd, with the environment
	env, and return its stdout without surrounding whitespace.
	"""
	return subprocess.run(["git", *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
		stdout=subprocess.PIPE, encoding="utf-8", check=True).stdout.strip()


def run_script(cwd: Path, *args: str, env: dict[str, str] = ENV, stderr: int = subprocess.PIPE) -> subprocess.CompletedProcess[str]:
	"""
	Run tagmyrebase with the arguments args in the directory cwd, with the
	Python that runs the tests and the environment env, and return the
	finished process, with its stdout and stderr.  With stderr=subprocess.STDOUT,
	the process's stdout has both, in the order in which tagmyrebase wrote them.
	"""
	return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, env=env,
		stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=stderr, encoding="utf-8")


class Repos:
	"""
	An upstream repository whose branch main starts at the commit `base`, and a
	clone of it, whose branch main tracks upstream's main.  The clone can use
	every object in the upstream repository, so a test can point the clone's
	refs at upstream commits that it hasn't fetched.  The helpers make each
	commit with `git commit-tree` and an empty tree, so commits never conflict.
	"""
	def __init__(self, tmp_path: Path) -> None:
		self.up    = tmp_path / "up"
		self.clone = tmp_path / "clone"
		git(tmp_path, "init", "-q", "-b", "main", "up")
		self.base = self.make_commit(self.up, "base")
		self.set_up_branch("main", self.base)
		git(tmp_path, "clone", "-q", "--shared", "up", "clone")
		# With the reftable backend, the clone writes a reflog entry for
		# origin/main; with the files backend, it doesn't.  Start without one.
		ref = "refs/remotes/origin/main"
		if subprocess.run(["git", "reflog", "exists", ref], cwd=self.clone, env=ENV).returncode == 0:
			git(self.clone, "reflog", "expire", "--expire=all", ref)

	def make_commit(self, repo: Path, message: str, *parents: str, committer_date: str | None = None) -> str:
		"""
		Create a commit in repo with the given message and parents (none makes
		a root commit), and return its hash.  committer_date, if given, is the
		commit's committer date, in any format that git accepts.
		"""
		tree = git(repo, "mktree")
		parent_args = [arg for parent in parents for arg in ("-p", parent)]
		env = ENV if committer_date is None else {**ENV, "GIT_COMMITTER_DATE": committer_date}
		return git(repo, "commit-tree", *parent_args, "-m", message, tree, env=env)

	def up_commit(self, message: str, *parents: str, committer_date: str | None = None) -> str:
		"""
		Create a commit in the upstream repository, and return its hash; the
		arguments are as for make_commit.
		"""
		return self.make_commit(self.up, message, *parents, committer_date=committer_date)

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
		"""Fetch in the clone, which writes to the reflog of each remote-tracking ref that moves."""
		git(self.clone, "fetch", "-q")

	def move_upstream_silently(self, commit: str) -> None:
		"""
		Point the clone's origin/main at commit, and then delete the reflog entry
		for that move, as if syncthing had brought the ref from another machine.
		"""
		# git writes no reflog entry for a move to the same commit, so the delete
		# would remove an earlier entry.
		assert git(self.clone, "rev-parse", "refs/remotes/origin/main") != commit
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
	assert git(repos.clone, "rev-parse", "HEAD^") == a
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


def test_silent_moves_before_and_after_rebase(repos: Repos) -> None:
	a = repos.up_commit("a", repos.base)
	repos.set_up_branch("main", a)
	repos.fetch()
	b = repos.up_commit("b", a)
	repos.move_upstream_silently(b)
	repos.set_head(repos.local_commit("patch", b))
	repos.move_upstream_silently(repos.up_commit("c", b))
	assert repos.tag_upstream() == (b, "")


@pytest.mark.parametrize("silently", [False, True])
def test_merged_side_branch(repos: Repos, silently: bool) -> None:
	"""
	The branch was rebased onto t, and then merged s from a side branch.
	Upstream was then force-pushed to a merge of base and s, so the merge base
	of HEAD and upstream is s, which isn't below the rebased commits.
	"""
	t = repos.up_commit("t", repos.base)
	s = repos.up_commit("s", repos.base)
	repos.set_up_branch("main", t)
	repos.set_up_branch("side", s)
	repos.fetch()
	repos.set_head(repos.local_commit("patch", repos.local_commit("merge side", t, s)))
	x = repos.up_commit("x", repos.base, s)
	repos.set_up_branch("main", x)
	if silently:
		repos.move_upstream_silently(x)
	else:
		repos.fetch()
	assert repos.tag_upstream() == (t, "")


def test_upstream_merged_the_same_side_commit(repos: Repos) -> None:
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


def test_merged_older_upstream_commit(repos: Repos) -> None:
	"""
	Upstream was force-pushed from f to u, and then advanced to u2, without
	reflog entries.  The branch was rebased onto u, and then merged f.
	"""
	f = repos.up_commit("f", repos.base)
	repos.set_up_branch("main", f)
	repos.fetch()
	u = repos.up_commit("u", repos.base)
	repos.move_upstream_silently(u)
	repos.set_head(repos.local_commit("patch", repos.local_commit("merge f", u, f)))
	repos.move_upstream_silently(repos.up_commit("u2", u))
	assert repos.tag_upstream() == (u, "")


def test_merged_commit_that_upstream_dropped(repos: Repos) -> None:
	"""
	Upstream pointed to f, was force-pushed to s without a reflog entry, and
	then advanced to t.  The branch was rebased onto s, and then merged f.
	"""
	f = repos.up_commit("f", repos.base)
	repos.set_up_branch("main", f)
	repos.fetch()
	s = repos.up_commit("s", repos.base)
	repos.move_upstream_silently(s)
	repos.set_head(repos.local_commit("merge f", repos.local_commit("patch", s), f))
	repos.set_up_branch("main", repos.up_commit("t", s))
	repos.fetch()
	assert repos.tag_upstream() == (s, "")


def test_upstream_commits_with_old_committer_dates(repos: Repos) -> None:
	"""
	Upstream moved to b and the branch was rebased onto it; upstream then
	advanced by 20 commits whose committer dates are older than b's.  A walk
	that stops by committer date can miss that b is in upstream's history.
	"""
	b = repos.up_commit("b", repos.base)
	repos.move_upstream_silently(b)
	repos.set_head(repos.local_commit("patch", b))
	u = b
	for n in range(20):
		u = repos.up_commit(f"u{n}", u, committer_date="2001-01-01T00:00:00Z")
	repos.move_upstream_silently(u)
	assert repos.tag_upstream() == (b, "")


def test_old_value_of_the_oldest_reflog_entry(repos: Repos) -> None:
	"""
	Upstream moved to d, a child of b, without a reflog entry, and was then
	force-pushed to x; its only reflog entry is the move from d to x.  Only
	that entry's old value, d, has b, which the branch was rebased onto.
	"""
	b = repos.up_commit("b", repos.base)
	d = repos.up_commit("d", b)
	repos.move_upstream_silently(d)
	repos.set_head(repos.local_commit("patch", b))
	repos.set_up_branch("main", repos.up_commit("x", repos.base))
	repos.fetch()
	assert repos.tag_upstream() == (b, "")


def test_merged_newer_upstream_commit(repos: Repos) -> None:
	"""
	The branch was rebased onto b, and then merged c, a newer upstream commit.
	c is not below the branch's commits on the first-parent chain, but b is.
	"""
	b = repos.up_commit("b", repos.base)
	repos.set_up_branch("main", b)
	repos.fetch()
	patch = repos.local_commit("patch", b)
	c = repos.up_commit("c", b)
	repos.set_up_branch("main", c)
	repos.fetch()
	repos.set_head(repos.local_commit("patch 2", repos.local_commit("merge c", patch, c)))
	assert repos.tag_upstream() == (b, "")


@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="needs ssh-keygen to sign a commit")
def test_signed_upstream_commit_with_log_show_signature(repos: Repos, tmp_path: Path) -> None:
	"""
	With log.showSignature, git log and git reflog show print a line about the
	signature of each signed commit, unless told not to.
	"""
	key = tmp_path / "key"
	subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True)
	tree = git(repos.up, "mktree")
	a = git(repos.up, "-c", "gpg.format=ssh", "-c", f"user.signingKey={key}.pub",
		"commit-tree", "-S", "-p", repos.base, "-m", "a", tree)
	repos.set_up_branch("main", a)
	repos.fetch()
	repos.set_head(repos.local_commit("patch", a))
	git(repos.clone, "config", "log.showSignature", "true")
	result = run_script(repos.clone, "-u", "U")
	assert (result.returncode, result.stderr) == (0, "")
	assert result.stdout.rstrip().endswith(f"{a} a")
	assert git(repos.clone, "rev-parse", "U^{commit}") == a


def test_missing_old_value_of_the_oldest_reflog_entry(repos: Repos) -> None:
	gone = repos.local_commit("gone", repos.base)
	repos.move_upstream_silently(gone)
	repos.fetch()
	(repos.clone / ".git/objects" / gone[:2] / gone[2:]).unlink()
	repos.set_head(repos.local_commit("patch", repos.base))
	assert repos.tag_upstream() == (repos.base, "")


def test_upstream_replaced_by_unrelated_root(repos: Repos) -> None:
	"""
	The branch was rebased onto a; upstream was then force-pushed to a new root
	commit, so only the reflog has a.
	"""
	a = repos.up_commit("a", repos.base)
	repos.set_up_branch("main", a)
	repos.fetch()
	repos.set_head(repos.local_commit("patch", a))
	repos.set_up_branch("main", repos.up_commit("new root"))
	repos.fetch()
	assert repos.tag_upstream() == (a, "")


def test_local_merge_of_two_upstream_commits(repos: Repos) -> None:
	"""
	The branch merged x and y, which upstream later merged too.  Of the two,
	only x, the local merge's first parent, is below the branch's commits.
	"""
	x = repos.up_commit("x", repos.base)
	y = repos.up_commit("y", repos.base)
	repos.set_up_branch("x", x)
	repos.set_up_branch("y", y)
	repos.fetch()
	repos.set_head(repos.local_commit("patch", repos.local_commit("merge x y", x, y)))
	repos.set_up_branch("main", repos.up_commit("merge x y upstream", x, y))
	repos.fetch()
	assert repos.tag_upstream() == (x, "")


def test_outside_a_repository(tmp_path: Path) -> None:
	env = {**ENV, "GIT_CEILING_DIRECTORIES": str(tmp_path.parent)}
	result = run_script(tmp_path, "-u", "U", env=env)
	assert result.returncode == 2
	assert "Traceback" not in result.stderr
	assert "Stopped because a git command failed" in result.stderr


def test_git_failure_after_a_tag(repos: Repos) -> None:
	"""
	When git refuses the second name, the output still shows the tag that the
	first option created, and then the failed command, with each argument
	visible.
	"""
	result = run_script(repos.clone, "-u", "U", "-t", "bad name", stderr=subprocess.STDOUT)
	assert result.returncode == 2
	[git_error, created, stopped] = result.stdout.splitlines()
	assert git_error.startswith("fatal: ")
	assert created.startswith("Created: U ")
	assert stopped.startswith("Stopped because a git command failed: ")
	assert "'bad name'" in stopped
	assert git(repos.clone, "rev-parse", "U^{commit}") == repos.base


@pytest.mark.parametrize("format_string",
	["x-{date}", "x-{0}", "x-{", "x-}", "x-{YMDN.real}", "x-{YMDN[a]}", "x-{YMDN:>5}", "x-{{y}}"])
def test_bad_format(repos: Repos, format_string: str) -> None:
	"""A bad format for -t stops tagmyrebase before -u creates its tag."""
	result = run_script(repos.clone, "-u", "U", "-t", format_string)
	assert result.returncode == 2
	assert "Traceback" not in result.stderr
	assert "the only placeholders are {YMDN} and {YMDHMS}" in result.stderr
	assert git(repos.clone, "tag", "--list", "U") == ""


def test_upstream_only_through_a_later_parent(repos: Repos) -> None:
	"""
	The branch started from an unrelated root and merged upstream, so its
	first-parent chain never reaches upstream's history.
	"""
	repos.set_head(repos.local_commit("merge upstream", repos.local_commit("unrelated root"), repos.base))
	result = run_script(repos.clone, "-u", "U")
	assert result.returncode == 2
	assert "later parent of a merge" in result.stderr


def test_unrelated_histories(repos: Repos) -> None:
	repos.set_head(repos.local_commit("unrelated root"))
	result = run_script(repos.clone, "-u", "U")
	assert result.returncode == 2
	assert "doesn't reach the history of @{upstream}" in result.stderr
