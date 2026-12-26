"""A session's workspace as files in the Open Knowledge Format's layout (docs/agent/03 §5, §8): Markdown with YAML front
matter, an index and a log, which a reader needs nothing of this service to read."""

import io
import json
import re
import zipfile
from collections.abc import Iterable
from typing import Any

from ig_agent.ledger import FORMED, marks, parts
from ig_agent.transcript import StoredNote, ToolStep
from ig_agent.workspace import INDEX, LOG, Workspace, entry

VERSION = "0.2"  # of the format, as it was read (docs/agent/03, WQ-1)
FRONT = ["type", "title", "description", "resource", "tags", "sources"]  # the keys of a file, in their order
FRONT += ["generated", "status", "basis", "scope", "continues"]
UNPRINTED = re.compile("[\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff]")  # what YAML takes only escaped


def front(fields: dict[str, Any]) -> str:
    """YAML front matter, a key and a JSON value a line, since a JSON value is a YAML one."""
    rows = [f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in fields.items()]
    return UNPRINTED.sub(lambda char: f"\\u{ord(char[0]):04x}", "\n".join(["---", *rows, "---"]))


def apart(body: str) -> str:
    """The body with a mark for each footnote, as Markdown reads them, where one bracket holds several or says more."""
    said, end = list[str](), 0
    for start, stop in marks(body):
        named = parts(body[start + 1 : stop - 1])
        if any(one.startswith("^") for one in named):
            said += [
                body[end:start],
                *(f"[{one}]" if one[0] == "^" or FORMED.search(one) else f" ({one})" for one in named),
            ]
            end = stop
    return "".join([*said, body[end:]])


def filed(note: StoredNote) -> str:
    """The note as a file: its body as the model wrote it, and after it what each of its footnotes stands for."""
    held = note.model_dump(mode="json", exclude_none=True)
    fields = {key: held[key] for key in FRONT if held.get(key)}
    ends = "\n".join(f"[^{one.id}]: {one.resource}" for one in note.sources)
    return "\n\n".join(filter(None, [front(fields), apart(note.body), ends])) + "\n"


def archive(workspace: Workspace, log: Iterable[ToolStep]) -> bytes:
    files = {
        INDEX: f"{front({'okf_version': VERSION})}\n\n{workspace.index()}\n",
        LOG: f"{'\n'.join(map(entry, log))}\n",
        **{note.path: filed(note) for note in workspace.in_order()},
    }
    held = io.BytesIO()
    with zipfile.ZipFile(held, "w", zipfile.ZIP_DEFLATED) as packed:
        for name, text in files.items():
            packed.writestr(name, text)
    return held.getvalue()
