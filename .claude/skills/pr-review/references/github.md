# GitHub mechanics for PR comments

Shared by the reviewer (`pr-review`) and the developer (`milestone-run` §6.5), so that both read and write the same
places. `O/R` is `owner/repo` from `gh repo view --json nameWithOwner`; `N` the PR number. Who resolves or reopens a
thread is the repository profile's `threads` slot; the rules below are the mechanics.

## Where a comment lives

| Kind | Made by | Read with | Reply with |
|---|---|---|---|
| **Review** (a summary with an event) | `scripts/post_review.py`, or a person's "Submit review" | `gh api repos/O/R/pulls/N/reviews` | a new review, or an issue comment |
| **Review comment** (inline, on a diff line; grouped in a **thread**) | the review's `comments[]`, or a person on the Files tab | GraphQL `reviewThreads` (below): the thread id, its resolution and every comment | `gh api repos/O/R/pulls/N/comments/<databaseId>/replies -f body='…'` with the thread's **first** comment's `databaseId` |
| **Issue comment** (the Conversation tab) | `gh pr comment N --body '…'` | `gh api repos/O/R/issues/N/comments` | `gh pr comment N --body '…'` quoting the sentence you answer |

Resolution exists only for threads. An issue comment is "answered" when a later comment quotes it.

## Threads with their state

```text
gh api graphql -F owner=O -F name=R -F number=N -f query='
query($owner:String!,$name:String!,$number:Int!){
  repository(owner:$owner,name:$name){ pullRequest(number:$number){
    headRefOid
    reviewThreads(first:100){ nodes{
      id isResolved isOutdated path line
      comments(first:50){ nodes{ databaseId author{login} createdAt body } } } } } } }'
```

`id` is the thread id (for resolving and reopening); `comments.nodes[0].databaseId` is the comment to reply to;
`isOutdated` means the line moved under a later push (the thread still stands). `first:100` suffices for one PR;
page with `pageInfo{hasNextPage endCursor}` if not.

## The reviewer's earlier reviews

Summaries posted by `post_review.py` start with the marker `<!-- pr-review head=<sha> -->`:

```text
gh api repos/O/R/pulls/N/reviews --jq '.[] | select(.body | startswith("<!-- pr-review")) | {id, commit_id, submitted_at, body: .body[0:400]}'
```

The ids of the findings are in each summary's table (`R-01`, …); continue the numbering after the highest. The
next summary's «Earlier findings» table carries the state of every earlier id (`fixed`, `still open`, `reopened`,
`withdrawn`).

## Resolve and reopen a thread

```text
gh api graphql -F id='<thread id>' -f query='mutation($id:ID!){ resolveReviewThread(input:{threadId:$id}){ thread{ isResolved } } }'
gh api graphql -F id='<thread id>' -f query='mutation($id:ID!){ unresolveReviewThread(input:{threadId:$id}){ thread{ isResolved } } }'
```

The profile's `threads` slot says who does what. The common rule of these repositories: the developer resolves a
thread after its fix is pushed, naming the commit in the reply; a declined, deferred or answered thread stays
unresolved with the reason, for the owner; the reviewer resolves nothing. On a re-run the reviewer checks every
resolved thread at the new head: a fix that holds gets no new reply (a `fixed` row in «Earlier findings» is enough);
a thread the developer resolved whose fix does not hold is **reopened** with `unresolveReviewThread` and a reply
saying what still fails, so the owner never sees a green `Resolved` on an open defect. A thread the owner resolved
is their decision: no reopening, a `withdrawn` row with the note.

## Posting a review

Always through `scripts/post_review.py` (`pr-review` §5). Event `COMMENT`: an account cannot approve or request
changes on its own PR, and the agents post under the owner's account. An inline comment needs `path`, `line` (new
side) and `side: RIGHT`, and the line must be one the diff shows (added or context); otherwise the API answers
`422`. The script checks that and moves such findings into the summary. For a chained PR pass `--base-sha <parent
headRefOid>` so that only the PR's own lines take inline comments; before a PR exists, `--local <base>..<head>`
prints the review without a GitHub call.

## Reading a PR

```text
gh pr view N --json number,title,body,author,isDraft,state,baseRefName,headRefName,headRefOid,mergeable,reviewDecision
gh pr diff N                                   # against the base branch; a chained PR shows its parent's changes too
git fetch origin pull/N/head && git diff <parent headRefOid>...FETCH_HEAD   # the PR's own commits when chained
```

`gh api rate_limit --jq .resources.core` shows the budget; a review needs a few dozen calls, a listing of many PRs
with comments many more.
