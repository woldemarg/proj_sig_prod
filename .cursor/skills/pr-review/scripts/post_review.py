"""Post a review from a findings file as one GitHub review: inline comments on the lines the reviewed diff shows,
the other findings in the summary (GitHub refuses a comment on a line outside the diff).

    python post_review.py <pr> <findings.json> [--repo owner/name] [--base-sha SHA] [--dry-run]
    python post_review.py --local BASE..HEAD <findings.json>

findings.json (pr-review SKILL.md section 5): {"head": sha, "verdict": text, "checked": markdown,
"prior_findings": [{"id", "state", "note"}] (optional), "findings": [{"id", "severity": must|should|nit|question,
"lens", "level": 1|2|3, "path", "line", "title", "body"}]}.
The review's event is COMMENT. --base-sha limits the inline lines to `git diff SHA...head` (a chained PR: the
parent's lines go to the summary). --dry-run prints the request instead of posting. --local reviews a local range
without any GitHub call and prints the review as text. The findings' head must be the current head.
"""

import argparse
import json
import re
import subprocess
import sys
from typing import Any

SEVERITY = {"must": "must-fix", "should": "should-fix", "nit": "nit", "question": "question"}
MARKER = "<!-- pr-review head={} -->"


def run(*args: str, stdin: str | None = None) -> str:
    return subprocess.run(args, input=stdin, text=True, capture_output=True, check=True, encoding="utf-8").stdout


def shown_lines(diff: str) -> dict[str, set[int]]:
    """{path: the new-side line numbers the diff shows (added and context)}."""
    shown: dict[str, set[int]] = {}
    path, new = None, 0
    for raw in diff.splitlines():
        if raw.startswith("diff --git"):
            path = None
        elif raw.startswith("+++ b/"):
            path = raw[6:]
            shown[path] = set()
        elif raw.startswith("@@") and path:
            new = int(re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", raw).group(1))  # type: ignore[union-attr]
        elif path and (raw[:1] in ("+", " ") or raw == ""):
            shown[path].add(new)
            new += 1
    return shown


def where(f: dict[str, Any]) -> str:
    if f.get("path") and f.get("line"):
        return f"`{f['path']}:{f['line']}`"
    return f"`{f['path']}`" if f.get("path") else "—"


def heading(f: dict[str, Any]) -> str:
    return f"[{f['id']}] {SEVERITY[f['severity']]} · {f['lens']} · level {f['level']} — {f['title']}"


def build(data: dict[str, Any], shown: dict[str, set[int]], head: str) -> dict[str, Any]:
    inline, elsewhere = [], []
    for f in data["findings"]:
        if f.get("path") and f.get("line") in shown.get(f["path"], set()):
            inline.append(
                {"path": f["path"], "line": f["line"], "side": "RIGHT", "body": f"**{heading(f)}**\n\n{f['body']}"}
            )
        else:
            elsewhere.append(f)
    body = [MARKER.format(head), f"## Review of {head[:7]}", "", data["verdict"], ""]
    if data["findings"]:
        body += ["| id | severity | lens | level | where | finding |", "|---|---|---|---|---|---|"]
        body += [
            f"| {f['id']} | {SEVERITY[f['severity']]} | {f['lens']} | {f['level']} | {where(f)} | {f['title']} |"
            for f in data["findings"]
        ]
        body.append("")
    for f in elsewhere:
        body += [f"### {heading(f)}", f"At {where(f)} (not a line of this diff).", "", f["body"], ""]
    if data.get("prior_findings"):
        body += ["## Earlier findings", "", "| id | state | note |", "|---|---|---|"]
        body += [f"| {p['id']} | {p['state']} | {p.get('note', '')} |" for p in data["prior_findings"]]
        body.append("")
    body += ["## Checked", "", data["checked"]]
    return {"commit_id": head, "event": "COMMENT", "body": "\n".join(body), "comments": inline}


def as_text(review: dict[str, Any]) -> str:
    parts = [review["body"]]
    parts += [f"---\n`{c['path']}:{c['line']}`\n\n{c['body']}" for c in review["comments"]]
    return "\n\n".join(parts) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("pr", nargs="?", type=int, help="the PR number")
    parser.add_argument("findings")
    parser.add_argument("--local", metavar="BASE..HEAD", help="a local range: no GitHub call, the review is printed")
    parser.add_argument("--repo", help="owner/name; default: the repository of the current directory")
    parser.add_argument("--base-sha", help="a chained PR: inline only the lines of git diff BASE-SHA...head")
    parser.add_argument("--dry-run", action="store_true", help="print the request, post nothing")
    args = parser.parse_args()
    if (args.pr is None) == (args.local is None):
        parser.error("give a PR number or --local BASE..HEAD, not both")
    with open(args.findings, encoding="utf-8") as handle:
        data = json.load(handle)
    try:
        if args.local:
            base, _, head_ref = args.local.partition("..")
            head = run("git", "rev-parse", head_ref.lstrip(".") or "HEAD").strip()
            diff = run("git", "diff", f"{base}...{head}")
        else:
            repo = args.repo or run("gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner").strip()
            head = run(
                "gh", "pr", "view", str(args.pr), "-R", repo, "--json", "headRefOid", "--jq", ".headRefOid"
            ).strip()
            if args.base_sha:
                diff = run(
                    "git", "diff", f"{args.base_sha}...{head}"
                )  # needs the head locally: git fetch origin pull/N/head
            else:
                diff = run("gh", "pr", "diff", str(args.pr), "-R", repo)
    except subprocess.CalledProcessError as error:
        print(error.stderr.strip() or error.stdout.strip(), file=sys.stderr)
        return 2
    if len(data["head"]) < 7 or not head.startswith(data["head"]):
        print(f"the head is {head}, the findings are for {data['head']}: review the current head", file=sys.stderr)
        return 2
    review = build(data, shown_lines(diff), head)
    if args.local:
        print(as_text(review), end="")
        return 0
    if args.dry_run:
        print(json.dumps(review, indent=2, ensure_ascii=False))
        print(
            f"dry run: {len(review['comments'])} inline, {len(data['findings']) - len(review['comments'])} in the summary",
            file=sys.stderr,
        )
        return 0
    posted = json.loads(
        run("gh", "api", f"repos/{repo}/pulls/{args.pr}/reviews", "--input", "-", stdin=json.dumps(review))
    )
    print(posted["html_url"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
