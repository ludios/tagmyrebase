The rule (since c65fa585a60e, after 4.2.2) is in `get_upstream_commit`: the newest of the fork point and every merge base of HEAD and @{upstream}, which one `git merge-base --all HEAD <upstream> <fork point>` prints. If several are newest (none an ancestor of another; needs merges), prefer @{upstream}'s own commit, then the fork point, else warn. `test/test_tag_upstream.py` has a scratch-repository test for each case below.

Why each candidate exists:

- Fork point: upstream force-pushed after the rebase; only its reflog still has the commit the branch was rebased onto.
- Merge base: @{upstream} moved without a reflog entry. That is common here: syncthing shares `.git` between machines, and a ref fetched on another machine arrives without a reflog entry. The fork point is then an older reflog entry (4.2.0 tagged v6.18.49 instead of v6.18.67 in linux-stable).

History of mistakes: 4.2.1 kept a stale fork point when the two candidates were unrelated; 4.2.2 then returned the merge base in that case (wrong after a merged side branch) and warned on every run while the reflog lacked the current tip.

Known gaps, left on purpose:

- If @{upstream} moved without a reflog entry to the commit the branch was rebased onto, and was then force-pushed, both candidates are older than that commit, without a warning. Reading the old hashes of reflog entries would recover it if the force-push was logged, but no git command prints them (`git log -g` formats lack them); it would mean parsing `.git/logs/<ref>`, which doesn't exist with the reftable backend.
- If upstream fast-forwards onto one of the branch's own commits, that commit is tagged (it is a merge base newer than the fork point).
