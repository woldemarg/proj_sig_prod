"""Records of a run of the agent's gate, made of a corpus's truth, for the tests of what reads them."""

import json
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import agent_gate
from planted import DESIGN
from score import truthful

Json = dict[str, Any]
Truth = tuple[Json, dict[str, list[str]]]
HAIKU, SONNET, *_ = DESIGN["prices"]["usd_per_million"]  # of the third gate, then an open model
DOCUMENT = f"document:{uuid.UUID(int=7)}"
TOOK = {"prompt_tokens": 50_000, "cached_prompt_tokens": 40_000, "completion_tokens": 1_000}
SIZE = {"result_chars": 100, "duration_ms": 5}  # of a tool's result, and what it took


class Asked:
    """The records of a run in `out`: each arm of the agent states the truth, and the baselines nothing."""

    def __init__(self, at: Path, truth: Truth, out: str = "out", agents: Iterable[str] = ("agent",)) -> None:
        self.at, self.out, (told, where) = at, at / out, truth
        self.where = where
        self.questions = {one["id"]: one for one in told["questions"]}
        self.out.mkdir(parents=True, exist_ok=True)
        (at / "truth.json").write_text(json.dumps(told), encoding="utf-8")
        (self.out / "where.json").write_text(json.dumps(where), encoding="utf-8")
        given = {key: set(refs) for key, refs in where.items()}
        self.true = {key: truthful(one, told["names"], given)["text"] for key, one in self.questions.items()}
        for key, text in self.true.items():
            for arm in agents:
                self.answers(arm, key, text)
            self.answers("first", key, "Nothing is said of it.")
            if self.questions[key]["family"] in agent_gate.LISTED:
                self.answers("second", key, "Nothing is said of it.")

    def answers(self, arm: str, key: str, text: str | None, *steps: Json, read: bool = True, **more: Any) -> None:
        refs = sorted({ref for ref in agent_gate.refs(text or "") if ref.startswith("chunk:")})
        seen = [{"ref": ref, "read": read, "title": None, "document": DOCUMENT} for ref in refs]
        step = {"kind": "tool", "tool": "read", "call": 1, "input": {}, "error": None, "refs": seen} | SIZE
        cited = [{"ref": ref} for ref in refs]
        answer = {"text": text, "inclusions": [], "citations": cited, "partial": False, "removed": 0} | more
        usage = {"model": HAIKU, "calls": 1} | TOOK
        turn = {"state": "failed" if text is None else "answered", "answer": None if text is None else answer}
        turn |= {
            "steps": [step, *steps],
            "usage": usage,
            "error": None if text is not None else {"code": "upstream_error"},
        }
        turn |= {"started_at": "2026-01-01T00:00:00Z", "finished_at": "2026-01-01T00:00:30Z"}
        (self.out / arm).mkdir(parents=True, exist_ok=True)
        record = {"session": "s", "turn": turn, "calls": [TOOK], "usd": 0.01, "lost": 1}
        (self.out / arm / f"{key}.json").write_text(json.dumps(record), encoding="utf-8")

    def of(self, family: str, by: str | None = None) -> list[str]:
        return [key for key, one in self.questions.items() if one["family"] == family and by in (None, one.get("by"))]

    def rules(self) -> dict[str, tuple[bool, str]]:
        return {name[0]: (holds, said) for name, holds, said in agent_gate.rules(*agent_gate.scored(self.at, self.out))}
