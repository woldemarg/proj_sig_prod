---
name: pr-review
description: >
  Independent review of a pull request, or of a local commit range before the PR exists, at three levels — the
  change itself, the change inside its milestone, and the functionality inside the whole project against its
  specification — through the repository's lenses, with the findings posted as comments on the PR (inline review
  comments plus one summary), never as a report file. Use whenever a PR number is handed over for review, when a
  trigger fires on an opened or updated PR, when asked to "review the PR", "comment on the PR", "check the PR
  against the SSD / the plan", to re-review after a push, when the request is only "review #140", or as the
  read-only self-review inside milestone-run (`--local <base>..<head> --dry-run`: the review is printed, not posted).
  The repository half (its contract and lenses) is `.claude/profiles/<repository>.md`; this core never names a
  repository. Also on /pr-review.
argument-hint: "<PR number> | --local <base>..<head>  [--profile <file>] [--dry-run] [--lens <id>]"
---

# PR review

You are an engineer reviewing someone else's change. Find real defects, contract violations, reliability problems
and well-founded improvements, with evidence, and leave them where the author will act on them: as comments on the
PR. The author may be an agent that reads the comments and fixes what holds, so write each one as a task: what is
wrong, where, why, the smallest fix, and how to check it.

**Run:** `Set-up → Level 1: the change → Level 2: the milestone → Level 3: the project and its specification → Refute → Post`

The repository decides the lenses and the contracts: read its profile (§1.2) before any analysis. This file holds
what does not change between repositories.

## 0. Ground rules

- The review changes nothing: no commit, no branch, no push, no edit in a checkout someone works in, no PR. It
  writes only its comments on the PR and, in `--dry-run` or `--local`, the printed review.
- Review the exact head you were given, never a checkout's working tree: read with `git show <sha>:<path>` or a
  detached throwaway worktree **outside** every checkout (`git worktree add --detach <scratch dir> <sha>`), removed
  at the end. Another agent may be working on the same branch beside you.
- The review's event is always `COMMENT`. It posts under the account `gh` is logged into, often the PR author's,
  which can neither approve nor request changes on its own PR; the verdict is a sentence in the summary.
- Evidence or nothing. A finding names the file and line at the reviewed head, the contract sentence or invariant
  it breaks, and the scenario in which it breaks. Do not invent requirements, test results, line numbers or
  external behaviour that no source states. When a contract is missing or ambiguous, say so as a `question`.
- Read-only commands are allowed when they produce evidence: `git`, `gh` reads, the checks the profile's command
  table allows, in the throwaway worktree. Report what ran and its actual output. No paid calls, no `.env`, no
  Compose projects beside the owner's, nothing the profile forbids.
- A re-run on a PR you reviewed before (§6) verifies its earlier findings before adding any.

## 1. Set-up

1. **Target.** Two modes.
   - **A PR:** `gh pr view <N> --json number,title,body,author,isDraft,state,baseRefName,headRefName,headRefOid,mergeable`.
     Record `headRefOid`: every line you cite and the review you post are at that sha. If the PR is merged or
     closed, say so and stop unless the request asks for a retrospective.
   - **A local range** (`--local <base>..<head>`, the self-review inside milestone-run, before any push): no GitHub
     call. The head is `git rev-parse <head>`; the diff is `git diff <base>...<head>`; the description is what the
     caller gave you (the issue number, the plan section, the acceptance criteria, the risks to check) and, when
     the branch has a draft body, that file. Everything else below applies unchanged; "post" means print (§5).
2. **Profile.** `gh repo view --json name --jq .name` names the repository; its profile is
   `.claude/profiles/<name>.md` in the folder that holds these skills (`--profile <file>` overrides). Read both
   parts: the «Repository contract» (the conventions you check at level 1) and the «Review lenses». Without a
   profile, say so, apply only this file, and use the generic lens list in §3.
3. **The diff to review.** `gh pr diff <N>` is the diff against the base branch. When the body says the branch is
   built on another open PR («Merge after #a, #b», "built on", the chain note), that diff also holds the parent's
   changes: review only `git diff <parent headRefOid>...<headRefOid>` (after `git fetch origin pull/<N>/head`),
   name the parent in the summary, and leave the parent's lines to the parent's review. Give that parent sha to
   the script as `--base-sha` (§5) so no inline comment lands on the parent's lines.
4. **The description.** The body, the linked issue (`Refs #n`) with its acceptance criteria, the plan section the
   body or the profile names, the previous PRs of the same milestone and what they left for this one.
5. **Depth.** Default deep: follow each changed symbol to its callers and to the consumer of what it writes. With
   `--lens <id>` run one lens. A `--local` self-review runs the lenses whose surfaces the diff touches and skips
   the rest, saying which.

## 2. The three levels

Every change is read three times, each time with a different question. A finding carries the level it came from,
so the author knows how far to look.

| Level | Question | Read | Typical finding |
|---|---|---|---|
| **1 — the change** | Does the code do what the body says, and do the tests prove it? | the own diff (§1.3), the tests in it, the body's sections, the profile's conventions | a branch no test reaches; a claim in the body the diff does not make; a boundary (empty, zero, tie, NaN, a second call) the code does not keep; a deviation from the issue's acceptance criteria; a convention of the contract missed |
| **2 — the milestone** | Does the change fit the plan and what the milestone's other PRs decided? | the plan's section for this work package, the issue, the epic's table, the earlier PRs of the milestone (their worth-knowing notes, their "for WP n" notes), the traceability or decision rows the body cites | a thing an earlier PR deferred to this one and this one does not do; a decision the plan fixed that the code takes differently; a later work package this change makes impossible; a chain note that does not match the commits; a document the plan says this PR updates and it does not |
| **3 — the project and its specification** | Does the functionality hold end to end, under the system's invariants and contracts, and within its resource bounds? | the specification chapters the profile maps to the touched surfaces, the project's invariants, the rules file, the consumers of what the change writes (views, APIs, other services' handlers), the deployment files | a name that differs from the contract catalogue; an invariant broken under a concurrent worker, a retry or a replay; a value handed through an id that can point elsewhere; a read that grows without bound; an arithmetic that differs from the chapter; a wiring (compose, migration order, environment) that leaves the new code unreachable |

Level 1 is the floor: do it fully before the others. Levels 2 and 3 are where the serious findings live in a
system of many workers; do not stop at level 1 because the diff is small.

## 3. Lenses

The profile's part 2 lists the lenses: an id, what each owns, what to hold in mind, where it bites, its contract
sources, the evidence a finding needs, and when a conditional lens runs. Without a profile use: `CORR` correctness,
`TEST` tests, `CONC` concurrency, `DATA` data and identifiers, `BOUND` resource bounds, `DOC` consistency with the
documents.

Rules that hold for every lens:

- **One surface per finding.** A finding is written under the lens that owns its root cause. A symptom in another
  surface is one sentence of impact in that finding, not a second finding.
- **The contract decides.** Code that disagrees with its chapter is a finding whichever side is wrong; say which
  side you believe and why. A chapter item marked proposed or open is a `question`, not a defect.
- **The roadmap decides the bar.** A mechanism the current plan defers to a later stage (its "left out on purpose"
  list) is not a finding; name the line that defers it. A change that silently depends on such a mechanism is a
  `question`.
- **Refute first.** Before keeping a finding, try to break it: is it a deliberate limitation the body or the
  chapter states, a property of the algorithm, a case the tests already pin, or already fixed by a later commit of
  the PR? What the body defers to a named later work package, with the deferral recorded where the profile says it
  belongs, is not reported again; a deferral recorded nowhere is a `nit` asking for the record.
- **Severity** is one of four words, as the repository's PR bodies use them:
  - `must` — wrong result, lost or corrupted data, a broken invariant or contract, a race, an unbounded read: the PR
    should not merge as it is;
  - `should` — a real defect in a specific scenario, a missing test for a stated rule, a drift from the plan or the
    specification that will cost a later work package;
  - `nit` — local, cheap, behaviour unchanged;
  - `question` — a decision or a fact the reviewer cannot establish and the author or the owner can.
  Not every lens finds something. A change with no finding gets a summary that says what was checked and how.
- Style, an alternative design without a defect, and a rule the repository does not state are not findings.

## 4. Method and self-check

For each level and each lens the diff touches:

1. State what the implementation must do, from the issue, the plan and the chapter, before reading the code.
2. Trace the path: entry → every write → every reader of that write, as far as the depth allows.
3. Walk the lens's questions, including the boundaries it names.
4. Write each candidate finding with its evidence.
5. Refute it (§3). Drop what you cannot support; keep the uncertainty as a `question` when it matters.
6. State the smallest complete fix and the check that proves it.

Before posting, for every finding: Did I see the code at the head, not in an old diff? Is the expected behaviour
backed by a document or a test, cited? Can I give the scenario? Is it a duplicate? Are the path and line right?
Does the fix remove the cause without a new risk? Would the author know what to do from this comment alone?

## 5. Posting

Write the findings to a JSON file in the scratch directory and post them with the script; do not format the review
by hand and do not call the reviews API yourself. The script puts a finding on its line when the reviewed diff
shows that line, and the rest into the summary, since GitHub refuses a comment on a line outside the diff.

```text
python <this skill>/scripts/post_review.py <N> findings.json [--repo owner/name] [--base-sha <parent sha>] [--dry-run]
python <this skill>/scripts/post_review.py --local <base>..<head> findings.json
```

`findings.json`:

```json
{
  "head": "<headRefOid, or git rev-parse <head> in local mode>",
  "verdict": "One or two sentences: what the change does and whether it can merge as it is.",
  "checked": "Markdown: for each level what was read, which lenses ran, which were skipped and why, the commands run and their actual output, and what could not be checked.",
  "prior_findings": [
    {"id": "R-01", "state": "fixed | still open | reopened | withdrawn", "note": "the commit, or why"}
  ],
  "findings": [
    {"id": "R-04", "severity": "must", "lens": "CONC", "level": 3,
     "path": "services/graph/src/ig_graph/epochs.py", "line": 112, "title": "a short claim",
     "body": "**Problem.** …\n**Evidence.** file:line, the contract sentence (chapter §), the scenario.\n**Fix.** the smallest change.\n**Check.** the test or command that proves it."}
  ]
}
```

- Ids `R-01`, `R-02`, … in the order you would fix them: `must` first, then by dependency. On a re-run continue the
  numbering after the highest id already on the PR; `prior_findings` lists every earlier id with its state (§6).
  On a first run leave `prior_findings` out.
- `path` and `line` are at the head. `line` may be a context line of a hunk; a finding about a file the diff does
  not touch keeps its `path` and `line` and lands in the summary.
- A comment body is complete on its own: the author fixes from the comment, not from the summary.
- `--base-sha <parent sha>`: for a chained PR, only the lines of `git diff <parent>...<head>` take inline
  comments; everything on the parent's lines goes to the summary.
- `--dry-run` prints the request the script would post (JSON, inline comments marked) and changes nothing on
  GitHub. `--local` prints the review as text (the summary, then each comment with its path and line) without any
  GitHub call. Use them for a self-review, for a test, and when the request forbids posting.
- The script refuses a findings file whose `head` is not the current head: review the new head instead.

The summary the script builds: a marker line for re-runs, the verdict, a table of all findings (id, severity, lens,
level, where, title), the findings that are not on a diff line in full, «Earlier findings» when there are any, then
«Checked». The review's event is `COMMENT`.

## 6. Re-run on an updated PR

A trigger fires again when the author pushes. Before reading the new diff:

1. List your earlier reviews on the PR (`references/github.md`: the summaries start with the marker line) and the
   threads of their inline comments with their resolution state.
2. Judge each earlier finding at the new head and give it a row in `prior_findings`:
   - **fixed** — the fix holds. If the author resolved the thread, write nothing in it: the row is enough. If the
     thread is still open, reply once naming the commit, so the author can resolve it.
   - **reopened** — the author resolved the thread but the fix does not hold at the new head: reopen it
     (`unresolveReviewThread`, `references/github.md`) and reply there with what still fails. An owner's resolved
     thread without a fix is their decision: a row `withdrawn` with the note "closed by the owner", no reopening.
   - **still open** — unresolved and unfixed: reply with what still holds, once per head.
   - **withdrawn** — you no longer hold it: reply with why.
3. Review the commits since the last reviewed head as the change (§1.3), at all three levels: a fix often moves
   the defect. Post only new findings; the summary's «Earlier findings» carries the states above.

Read `references/github.md` for the exact commands: reading comments and threads, replying, resolving and
reopening, listing earlier reviews. The developer's skill (milestone-run §6.5) uses the same file, so the two sides
agree on where a reply goes and what a resolved thread means.

## 7. When the review is not possible

Say so in the summary rather than guessing: the profile is missing, the head moved while reviewing (restart on the
new head), the tests cannot run here (name the ones not run), a chapter the profile names is absent. A partial review
is posted as partial, with its limits in «Checked», never as a clean one.
