---
name: milestone-run
description: >
  Carry an approved plan through a GitHub milestone: milestone, epic and task issues, one tested and self-reviewed
  PR per task into the repository's target branch, issue and epic status kept current, every PR left open for the
  owner, and every comment on an open PR answered and, when it holds, fixed. Use whenever the user hands over an
  approved plan and asks to execute it, to "implement the plan through issues and PRs", to run tasks in order with
  one PR each, to mark issues as active or closed on the board, to resume such a run after a break or a merge, or
  to "check the comments on the PR" / "answer the review" — even when they do not say "milestone". Also on
  /milestone-run. The repository's names (branches, languages, gate, documents, review) come from its profile,
  `.claude/profiles/<repository>.md`; this core never names a repository. Code inside each task follows ub-mode
  when that skill is present; the self-review and the comment protocol use pr-review.
argument-hint: "<approved plan file> [<topic>] [--profile <file>]"
---

# Milestone run

The approved plan is the source of truth. Each task becomes one issue, one branch and one PR into the repository's
target branch. The owner merges; you never do.

**Run:** `State Discovery → Setup → Task Planning → Sequential Task Loop → Handover`

**One task:** `Branch → Implement → Test → Review → Final Gate → Commit → Push → PR → Comments`

A cold start and a resume use the same path. State discovery decides which steps are already done.

Everything repository-specific is a slot of the profile (§3). When a step below names a slot (`target_base`,
`gate`, …), read the profile's value. A slot the profile leaves empty does not apply; say so where the step would
have used it.

---

## 0. Ground rules

- Never merge, close or retarget a PR. Never push to a protected branch (`protected_branches`).
- Never switch branches or edit files in the user's checkout. It may hold uncommitted work. Work in your own worktrees outside it.
- One issue, one branch, one PR per task. Do not combine tasks.
- A comment on an open PR of this run is work of this run: it is answered in its thread, a finding that holds is fixed on the PR's branch, and a thread is resolved only after its fix is pushed (§6.5).
- Push and open a PR only after the repository's gate has actually passed. Record the real `rc`. Do not invent results.
- Private data never enters git. `private_data` names what "private" means here.
- Signatures, commit trailers and PR footers: only those the repository's conventions require. Do not add a vendor trailer or a generated-with footer unless `AGENTS.md` or the profile asks for it.

Keep an action log, `LOG.md`, in the work folder `log_dir` names, **outside** the repository. It has two parts:

1. **State** (rewrite in place): one row per plan task — stable id, status, issue, PR, branch, `base_sha`, `head_sha` / `headRefOid`, last check (`rc`, skips), blockers.
2. **History** (append only): `| # | Date | Action | Reason |`. Mistakes get rows too.

Write the State row as soon as a GitHub number, SHA or gate result exists. Do not wait until the end of the task.

---

## 1. Inputs

1. **The profile.** `gh repo view --json name --jq .name` names the repository; its profile is `.claude/profiles/<name>.md` in the folder that holds these skills (`--profile <file>` overrides). Without one, stop and ask: the run cannot name a branch, a language or a gate on its own. Read its «Repository contract» in full. Then the repository's `AGENTS.md`: where the two differ, `AGENTS.md` wins and you report the difference.
2. Read the plan in full: task order, dependencies, acceptance, measurement rules, and each task's type (code, measurement, mixed).
3. Read the repository's conventions as they are used: the last two milestones' epics and issues as format models, and a recent PR body.
4. Read the CI workflow `ci` names and note which events actually trigger it.
5. A deviation from the plan is allowed when the code proves the plan wrong. It goes in the PR under the deviations section (`pr_sections`), with the reason. Do not silently re-scope.

---

## 2. State discovery (every start)

Before creating anything, decide: **new run** or **resume**.

Inspect, in this order:

1. The work folder's `LOG.md` State table, if it exists.
2. GitHub: milestone by title; epic and task issues by stable id in the body (`Task-id: L1`) and by title; open and merged PRs into `target_base`; `target_base` itself on `origin` when it is an integration branch.
3. Local worktrees (`git worktree list`) and task branches (`branch_pattern`).
4. For each open PR: `headRefOid`, base, mergeable, review state, and what was said on it since your last reply: issue comments, reviews and unresolved review threads (commands in the `pr-review` skill's `references/github.md`). For each merged PR: `headRefOid` as it was at merge (the squash onto-point).

Then:

- Map each plan task to an existing issue / PR / branch, or mark it missing.
- Status: `pending` → `in_progress` → `in_review` → `merged`. `blocked` is orthogonal: the task cannot proceed until the owner decides.
- Last completed task = last `merged`, or last `in_review` whose PR is still the right head.
- First unfinished = first task in plan order that is not `merged` and not `blocked`.
- **Do not recreate** a milestone, epic, issue, branch or PR that already exists. Adopt its number and continue.
- If a task PR is merged and its issue is still open: close the issue with a comment naming the merged PR (the agent may close **issues** after merge; it may not close PRs).
- If an open PR carries an unanswered comment or an unresolved review thread, from the owner or from the reviewer agent: set the issue back to the working label, status `in_progress`, and run §6.5 for that PR before starting the next task. The owner's comment is a decision; the reviewer's is a finding to verify.
- Restore worktrees you will still chain from. Do not delete a worktree whose branch is the base of an unfinished task.

A resource is "already exists" when the milestone title matches, or an issue body contains `Task-id: <stable-id>`, or a PR head is the expected task branch.

---

## 3. The profile

`.claude/profiles/<repository>.md`, part «Repository contract». One row per slot; the core reads them by name.

| Slot | What it holds |
|---|---|
| `target_base` | the branch every task PR targets: the default branch, or an integration branch created from it that the owner merges by hand |
| `protected_branches` | the branches you never push to |
| `branch_pattern` | the task branch's name from the milestone, the issue and a slug |
| `languages` | the language of code and commits, of PR titles and bodies, of issue text, of the chat reply |
| `pr_sections` | the body's lead line and section names: what changed, deviations, checks, worth knowing, the reference to the issue |
| `issue_format` | the task issue's first lines (`Task-id: <stable id>` among them), its sections, the labels for "working" and "in review", the epic's table columns and the words of its status cell |
| `ci` | the workflow files, the events that trigger them, and the dispatch command when a PR into `target_base` does not trigger them |
| `gate`, `gate_quick` | the full gate; the mid-change subset; the docs-only subset; how one test file is run |
| `test_rules` | how tests run on this host (one process, a temp folder, a log that ends with `rc=`), the known flakes and how to re-run them, the stages that need tools the host may lack, environment variables that enable test groups |
| `line_budget` | where the module size cap lives, and what else must not change (an engine, a schema) |
| `docs_sync` | the documents a code change must update in the same PR: chapters, a traceability matrix, a README rule, a test map |
| `private_data` | what never enters git, and the lexicon rule |
| `mutation_script` | the hand-mutation script's shape when the repository has no mutator |
| `env_preflight` | the interpreter and the smoke check before the first test |
| `review` | the self-review command (`pr-review --local … --dry-run` with this profile) and the other review skills to run when present |
| `threads` | who resolves a review thread after a fix, who after a decline, what the reviewer does on a re-run |
| `log_dir` | the work folder of `LOG.md`, beside the checkout |
| `private_reports` | the git-ignored folder of measurement reports and harnesses, or "not used" |
| `local_skills` | skills applied inside a task (ub-mode, ponytail-review) |

Part 2 of the profile (the review lenses) belongs to `pr-review`; do not read it here.

---

## 4. Setup (idempotent)

Skip any step whose resource already exists (§2).

### 4.1 Target branch

- When `target_base` is an integration branch (the profile names its pattern): create it from the default branch and push it. Every task PR targets it. The owner merges it into the default branch by hand. If it is missing on `origin`, push it before the first PR.
- When `target_base` is the default branch itself: nothing to create.
- Never use another PR's branch as a GitHub PR **base**. When that base merges, the PR on top is stranded. Task branches may still *chain* locally (§7).

### 4.2 `create_issues.py`

Write (or reuse) `create_issues.py` with titles, labels and bodies as data, in the shape `issue_format` gives. Default is a **dry run**: print every body with placeholder tokens, then grep that output for private and topic words. `--create` talks to GitHub.

**Tokens.** Do not use `str.format` on issue bodies. Bodies contain `{` in JSON and code. Use stable tokens (`<<EPIC>>`, `<<L1>>`, `<<E0>>`) and `.replace`. A leftover `{id}` after replace is a bug in the template, not a reason to call `format`.

**Stable ids.** Each task has the plan's id. The issue body includes `Task-id: L1`. Matching on resume uses that line, not the title alone.

**`--create` order, after the dry-run grep is clean:**

1. Milestone: create only if no milestone has this title (`gh api repos/<owner>/<repo>/milestones`). Save `number` to `LOG.md` at once.
2. Epic: create with a stub if no issue has `Task-id: EPIC` (or the epic title + milestone). Save the number.
3. Each task: create with a stub if no issue has that `Task-id`. Save each number before the next call.
4. Rewrite each body with the real numbers (`<<EPIC>>` → `#412`). Issues cross-reference each other, so the numbers have to exist first.
5. If `--create` is interrupted, the next run only creates what `LOG.md` and GitHub both lack.

Never guess issue numbers in advance.

### 4.3 Issue lifecycle

Opening a PR means **implementation is up for review**, not that GitHub should show the work as finished. The labels and the status words are `issue_format`'s.

| Event | Issue | Label | Epic status cell | Agent status |
|---|---|---|---|---|
| Start work | stay open | the working label, assignee = owner | working | `in_progress` |
| PR opened | **stay open** | the in-review label, remove the working one | `PR #<m>` | `in_review` |
| A comment or thread awaits an answer | stay open | the working label | working | `in_progress` |
| Task PR actually merged | close with `PR #<m> merged` | remove status labels | merged · `PR #<m>` | `merged` |

`Closes #<n>` in a PR into a non-default branch closes nothing. Do **not** close the issue when the PR opens. Close it when state discovery (or the loop, after `gh pr view`) sees the PR merged.

A PR body still names the issue (`Refs #<n>`, or the word `pr_sections` gives) so the link exists. Do not put `Closes #<n>` on a PR whose base is not the default branch: it would not close, and it would mix "ready for review" with "done".

Never close the milestone or the epic. The owner does that after the milestone merges.

Rewrite the epic table with `epic_status.py <n>="PR #<m>" …`. It finds the row by the issue number, rewrites only the status cell, and writes the body back. Do not break column count or alignment.

---

## 5. Task planning

Keep the plan's order and dependency graph.

**Statuses:** `pending` → `in_progress` → `in_review` → `merged`. Also `blocked`.

- Start a task only when every dependency is `merged`, or is `in_review` **and** this task is explicitly chained on that task's branch (same files or declared "build on").
- If a task fails acceptance or the validation gate: set it `blocked`, stop its dependents, record the owner's decision in `LOG.md`. Do not skip a blocked task in silence.
- Independent tasks may continue when they do not share files, architecture, or the failed task's results.
- Classify each task from the plan: **code**, **measurement**, or **mixed**. Mixed runs both protocols for the parts that apply. A measurement-only task does not invent TDD or mutations for unchanged product code. Any product-code edit, even in a measurement task, takes the code protocol.

**Checkpoint** (between tasks, and before a long pause):

- PR number, `headRefOid`, `base_sha` of the branch this task was created from.
- Decisions, gate `rc`, dependency statuses.
- Keep the worktrees you will chain from.

---

## 6. Sequential task loop

For each unfinished, unblocked task in plan order:

### 6.1 Branch and worktree

- Task branch: `branch_pattern`.
- Create it from `target_base`, unless the task writes files an earlier, unmerged task also writes — then create it from that task's branch (a chain).
- Record `base_sha` = the exact SHA of that parent at creation time, in `LOG.md`.
- One worktree per active branch, **outside** the user's checkout.
- If model-backed tests need large untracked folders, move those folders between worktrees rather than copying them.
- Each PR names the unmerged commits it still carries (the chain note of `pr_sections`).
- Do not wait for merges. Build the next chained task on the previous task's branch.
- After `git fetch`, if an upstream PR in the chain merged, rebase **before** you implement (§7).

### 6.2 Implement (by type)

Read the issue's acceptance criteria, the plan section and every code path the change touches. Mark the issue with the working label (§4.3).

**Environment:** `env_preflight` must already have passed (once, before the first task that runs tests; do not run the full suite as a baseline on every resume).

#### Code / feature — five phases

**Red.** Write the failing tests first. Run them on the unchanged code and log the failure and its reason. Prefer a red that shows the missing behaviour (an assertion, a 404) over an `ImportError` of a name you are about to add. If code came first, stash it, show the tests failing on the old code, and log that honestly.

**Green.** Write the smallest change that passes. Run the targeted test files as `test_rules` says. Count the lines of each touched file against `line_budget` before you edit it; move tests to a new file rather than overflow an old one; make room in a file at its budget before adding to it.

**Proof: mutations and boundaries.** One hand-made mutant per new rule, in the script `mutation_script` describes: it applies the mutant, runs the targeted tests, restores the file, prints `KILLED` or `SURVIVED`. A survivor gets a test, or its code is deleted as dead. Every boundary the change meets (empty input, zero, a tie, a repeat, a second caller) is pinned by a test, not by a check done in memory while planning. After a formatter runs, re-check every mutation and edit anchor (`text.count(old) == 1`); a survivor-free run on rewritten anchors proves nothing.

**Docs and matrix sync.** Update what `docs_sync` names: the chapters describe the code as it now is, with no history and no compatibility notes; a new test file goes in the test map; a new constant in the configuration chapter; a deviation from a specification is fixed in the specification and recorded in the matrix in the same PR. A changed default or constant hides in more places than the issue lists (API field descriptions, walkthroughs, test-map rows, closing sentences of a reasoning paragraph): grep code, scripts, tests and every chapter for the old value and for words that state it.

**Full gate.** `gate_quick`, then `gate` in full, detached so a session end cannot cut it, its log ending `rc=<code>`; wait for that line. Stop a running suite only when the code under it is about to change, and log why. Commit only after the gate passes. Chain with `&&`, never `;`. A command after a heredoc is **not** chained by `&&` on the next line: it still runs if the heredoc failed; keep follow-ups in the same script, or in a later call after you have read the output. The commit message says why, what changed and the proof.

#### Measurement / benchmark

Do **not** require red/green TDD or mutations on unchanged product code.

1. Write the rules into the private report (`private_reports`) with a date, **before the first run**. Downstream tasks take their decisions from the rules' verdicts.
2. Keep the harness in the same private folder. Run one process per measured run. Record the seed, wall time and peak memory. Seeds come from the variable the code already reads.
3. Validate the harness before trusting a number.
   - A planted set that mines nothing means a broken harness, not a result.
   - Read every failed run's error before reading the table. A run refused by today's code (a gate, a missing flag) measured nothing; fix the harness and re-run only the missing lines.
   - A harness crash is not an experimental outcome.
4. The repository gets the script change (if any) and its test. The PR gets aggregates and verdicts only. Private reports stay out of git.

If the measurement task also changes product code, that part follows the code protocol.

#### Mixed

Run the measurement protocol for the measuring part and the code protocol for every product-code edit.

### 6.3 Self-review

**A PR names only the review steps whose inputs existed and which were actually executed.**

Independent, read-only review is the default, to cut confirmation bias. At this point the branch is not pushed and no PR exists, so the review runs on the local range. Start one read-only subagent. It must not run the suite while yours runs. Give it the range `<base_sha>..HEAD` of your worktree, the issue number, the plan section, the acceptance criteria and the specific risks you want checked — **not** your conclusions.

Ask it to run, **when the input exists**:

1. `pr-review --local <base_sha>..HEAD --dry-run` with this repository's profile (`review`): the printed review is its report; nothing is posted and nothing is written into the repository.
2. The other review skills `review` lists, when loaded (`ponytail-review` on the diff for over-engineering).
3. A checklist the user pasted for this run, when they pasted one. Without a copy, the PR says it was not applied.

If a skill is missing, skip it and say so. If no subagent can start, do the available fallback yourself and say it was not independent.

Do not invent results for a tool that did not run. Do not run the same review yourself in parallel with the subagent.

**Triage.** Apply every finding that holds. Each finding you decline or defer gets one line with its severity and the reason, in the worth-knowing section.

**After fixes:** re-run every check the edits touch: mutations on changed lines, `gate_quick`, and the full `gate`. The gate line in the PR comes from this last run.

### 6.4 Push, CI, PR

- Push only after the last gate is green. `&&`, never `;`.
- When `ci` says a PR into `target_base` does not trigger the workflow, dispatch it for the pushed head and link the run in the PR. Confirm `target_base` is on `origin`.
- Grep the branch diff and the PR body for private names and topic words (`private_data`).
- Keep the body in `pr_<n>.md`, in the PR language, with the sections `pr_sections` names:
  - what changed: what the code does now, with file and symbol names; the documents touched; any prompt or API change stated plainly;
  - deviations: only when there is one;
  - checks: tests-first evidence (code tasks); tests by file; mutations killed (n of n) or "not applicable: measurement"; the review: what was applied and what was not; the gate line copied from the finished log (`rc`, named skips, stages that could not run locally, the CI run link);
  - worth knowing: declined and deferred findings; trade-offs; the chain note ("carries the commits of #a, #b until they merge");
  - the reference to the issue (`Refs #<n>`, never `Closes #<n>` while the base is not the default branch).
- Fill the gate line from a real, finished log. Never open a PR with a placeholder or on a red head.
- `gh pr create --base <target_base> --head <branch> --title "<title in the PR language>" --body-file pr_<n>.md --milestone "<title>"`.
- Then §4.3 "PR opened": issue stays open, the in-review label.

Editing an open PR's body later (a merged chain, a new head's gate) changes those lines only. Its evidence sections stay: they are the record of how the head was checked.

### 6.5 Comments on an open PR

The owner and the reviewer agent write on the PR, not in the log. Check every open PR of the run at each state discovery, after each push, and when asked. The commands are in the `pr-review` skill's `references/github.md`; the reviewer's comments follow that skill's §5 (ids `R-nn`, a severity `must` / `should` / `nit` / `question`, a lens, a level, problem, evidence, fix, check).

1. **Collect.** Issue comments, review summaries and unresolved review threads newer than your last reply. A review summary's table and its «Checked» say what the reviewer saw; its inline comments are the findings; its «Earlier findings» says what became of your last round. A thread the reviewer reopened is a new finding on your fix. Set the issue to the working label (§4.3) while you work.
2. **Judge each one** against the code at the head, the issue, the plan and the repository's documents, with the rigour of §6.3: the reviewer's finding is a hypothesis to refute or confirm; the owner's comment is a decision, or a question to answer with facts. Four outcomes:
   - **holds** → fix it on this branch;
   - **does not hold** → reply with the evidence (file, line, test, chapter sentence); change nothing;
   - **deferred** → the fix belongs to a later task or another PR: reply with where it goes, record it in the body's worth-knowing section and in `LOG.md`; change nothing here. An ask outside the task's scope is deferred to the owner, never done on this PR (§0: one task, one PR);
   - **question** → answer it in the thread.
3. **Fix** with the task's protocol (§6.2): a failing test first when behaviour changes, the mutants on the changed lines, then `gate_quick` and the full `gate`. One commit per review round, its message naming the finding ids it closes. Do not amend or force-push over a reviewed head unless a rebase (§7) requires it.
4. **Push**, then reply in every thread you fixed naming the commit, and resolve those threads when `threads` gives that to you. Reply in the declined, deferred and answered threads and leave them unresolved: they are the owner's to close. An issue comment gets its answer as an issue comment that quotes it.
5. **Update the PR body:** the gate line and the mutant count from the last run; the review round under the checks section, one line per finding applied, one per finding declined with the reason. Set the issue back to the in-review label. Add the round to `LOG.md` History and the new `head_sha` to State.
6. If the fix changed a branch that other tasks chain on, rebase the children on the new tip (§7) and re-run their affected tests before their next push.

The reviewer re-reviews the new head when its trigger fires; its next summary lists the earlier findings with their state and reopens a resolved thread whose fix does not hold. Do not reply to a review you have not read in full, and do not resolve a thread whose fix is not pushed.

---

## 7. Branches, chaining and rebase after a squash

Keep `target_base` plus one branch per task. Chain when a task depends on unmerged files from an earlier task.

The owner merges mid-run, often by **squash**. At every task boundary `git fetch` and list PRs: `gh pr list --base <target_base> --state all`.

**Onto-point.** Do not guess the squash commit by message. When you created the child branch you stored `base_sha`. When the parent PR merged, take that PR's `headRefOid` (the last commit the PR pointed at) as the old tip of the merged work. Rebase:

```text
git rebase --onto origin/<target_base> <parent-headRefOid-or-stored-base_sha> <branch>
```

That drops the already-merged commits. A plain `git rebase origin/<target_base>` replays them and conflicts.

Before rebase:

- Ancestry: the onto-point is an ancestor of the task branch.
- The worktree is clean.
- Stop any suite or reviewer using that worktree. A rebase changes the code under them. Log why you stopped the suite. Re-run tests on the new head. Wait for a reviewer that pinned a hash.

`--update-refs` updates other branch names in the same repo; it **skips** a branch checked out in another worktree. Rebase that one in its own worktree.

After rebase: affected tests, then force-push with lease. Dispatch CI again when `ci` requires it. Update `LOG.md` `head_sha`.

A desktop Git client can switch a scratch worktree's branch and stash your work. Commit early.

---

## 8. Editing files

Prefer the native structured edit tools (patch / search-replace).

Python `edit(path, [(old, new), …])` is the fallback: when the native tool is unsafe, when the file is CRLF, or when the shell would mangle the text. The helper reads bytes, preserves the original line ending, asserts `text.count(old) == 1`, replaces, and writes back. Multi-line code with backslashes goes in raw strings (`r'''…'''`). Never pass escaped code through a shell heredoc.

After a formatter runs, re-check every edit and mutation anchor.

---

## 9. Handover

- **State:** every PR open and unmerged unless the owner already merged it; each **merged** task issue closed with its PR link; each **in-review** issue still open; the epic's status cells current; the milestone and the epic open; every comment and thread on an open PR answered (§6.5), with only the owner's calls left unresolved.
- **Clean up:**
  - Move large untracked folders out of your worktrees, then `git worktree remove` each one you no longer need for chaining. No leftover worktree may hold a branch the user will check out.
  - Delete the temp folders and scratch folders.
  - The user's checkout is untouched.
- **Memory:** PR numbers, open decisions and blockers the next session needs.
- **Final reply** (the chat language of `languages`):
  - the milestone;
  - a table with issue, PR, status and gate for each task;
  - actual test and CI results (no unverified greens);
  - blockers and decisions waiting on the owner;
  - a link to `LOG.md`.

---

## 10. Invariants (before push, rebase, handover)

- User checkout untouched; work only in your worktrees.
- No merge / close / retarget of a PR; no push to a protected branch.
- One PR per task, into `target_base`, which exists on `origin`.
- Gate actually ran; `rc` recorded; push with `&&`.
- Independent review named only what ran.
- Every comment on an open PR of the run has a reply; a thread is resolved only with its fix pushed.
- No private bytes, names or reports in git.
- Onto-rebase uses stored `base_sha` or the merged PR's `headRefOid`, not a guessed squash message.
- `LOG.md` State matches GitHub: issues, PRs, SHAs, blockers.
- Handover table is facts, not hopes.
