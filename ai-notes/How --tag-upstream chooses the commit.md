The user's definition (2026-12-10): the upstream commit that tig shows directly below the commits that the rebase put on top. `get_upstream_commit` implements it as the first commit on HEAD's first-parent chain that is in upstream's known history: the history of @{upstream} now, of each commit in its reflog (`git reflog show`), and of the oldest reflog entry's old value (`@{upstream}@{1970-01-02 00:00:00 +0000}`). `test/test_tag_upstream.py` has a scratch-repository test for each case below. GPT 6 Pro and Astra both reviewed the rule and found the two implementation traps below.

Why each source of upstream history exists:

- Reflog: upstream force-pushed after the rebase; only an earlier value has the base.
- Current @{upstream}: it moved without a reflog entry. That is common here: syncthing shares `.git` between machines, and a ref fetched on another machine arrives without a reflog entry (4.2.0 tagged v6.18.49 instead of v6.18.67 in linux-stable).
- Oldest entry's old value: e.g. the commit that a clone started from. `git merge-base --fork-point` also considers it, but returns nothing unless the best common ancestor is unique and is itself a reflog commit, so it lost the base in histories with merges (and cost 5.6 ms on linux, vs 1 ms).

Implementation traps:

- `git rev-list --first-parent HEAD --not <tips>` stops by committer date (limit_list's 5-commit slop), so a run of upstream commits with older dates makes it walk past the base. Hence the walk: `git merge-base --all HEAD <tips>`, then stream the first-parent chain and stop at the first commit among those bases, recomputing them at each merge on the chain. merge-base is exact regardless of dates.
- `git rev-parse --verify --quiet` exits 1 or 128 (empty reflog file) when the lookup fails.

Earlier rules, all wrong somewhere: plain merge base (force-push); fork point (stale reflog); 4.2.1 and 4.2.2 combinations of the two (merges); c65fa585a60e's newest of fork point and all merge bases, with ties broken by preference (merged side commits after a logged fetch, and merged older tips). A 2019 version parsed the branch reflog's "rebase (finish) ... onto" and was dropped (235fbbdf5382) because the last rebase can be onto a local commit.

Known gaps, which no rule using only git's graph can close (GPT 6 Pro and Astra agreed):

- If upstream moved without a reflog entry to the base and then moved again (silently, or by a logged force-push whose old value git doesn't print), the base can be missing from upstream's known history; the tag lands on an older commit, without a warning. Parsing `.git/logs` would recover a logged old value, but not with reftable.
- Upstream that took one of the branch's commits (fast-forward, or merging it) makes that commit the answer.
- A later `git merge --ff-only` of a merge that contains the branch can take the base off the first-parent chain.
- Shallow history can give an older answer.
- A durable fix for all of these would be a wrapper that records the rebase's onto commit during `git pull --rebase`.

Diagnostics use print to stderr rather than logging, because importing logging cost about 2 ms per run.
