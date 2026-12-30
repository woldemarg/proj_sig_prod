"""MLflow's server as its client sees it, for the tests of what is traced: it records the spans, the traces' summaries
and the deletions it is sent, and refuses or hangs when it is told to."""

import json
import threading
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from google.protobuf.json_format import MessageToDict
from ig_common import tracing
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

INPUTS, OUTPUTS, KIND = "mlflow.spanInputs", "mlflow.spanOutputs", "mlflow.spanType"
SAID = "exception.message"


@dataclass
class Span:
    """A span as it was sent; its attributes as they were given."""

    name: str
    id: bytes
    parent: bytes
    failed: bool
    error: str  # what is said of a failure
    start: int
    attributes: dict[str, Any]

    @property
    def given(self) -> Any:
        return self.attributes.get(INPUTS)

    @property
    def gave(self) -> Any:
        return self.attributes.get(OUTPUTS)


@dataclass
class Server:
    url: str = ""
    refuse: set[str] = field(default_factory=set)  # the paths, by a part of them, that are answered 500 with their body
    hang: float = 0.0  # the seconds each answer waits
    late: int = 0  # how many requests for its version it fails first
    paths: list[str] = field(default_factory=list)
    spans: dict[str, list[Span]] = field(default_factory=lambda: defaultdict(list))  # by their trace
    traces: dict[str, dict[str, Any]] = field(default_factory=dict)  # the summaries, by the same id
    deletions: list[dict[str, Any]] = field(default_factory=list)
    left: list[int] = field(default_factory=list)  # how many traces each deletion is to say it took
    # the spans in the form in which MLflow gives them back, by their trace
    sent: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))

    def clear(self) -> None:
        for held in (self.refuse, self.paths, self.spans, self.traces, self.deletions, self.left, self.sent):
            held.clear()
        self.hang, self.late = 0.0, 0

    def tree(self, trace: str) -> list[tuple[int, str]]:
        """The spans of `trace` in the order they began, each with its depth."""
        spans = sorted(self.spans[trace], key=lambda span: span.start)
        parents = {span.id: span.parent for span in spans}

        def depth(span: bytes) -> int:
            return 1 + depth(parents[span]) if parents.get(span) else 0

        return [(depth(span.id), span.name) for span in spans]

    def tags(self, trace: str) -> dict[str, str]:
        """The trace's tags but MLflow's own."""
        found: dict[str, str] = self.traces[trace]["tags"]
        return {name: value for name, value in found.items() if not name.startswith("mlflow.")}

    def answer(self, method: str, path: str, body: bytes) -> tuple[int, Any]:
        self.paths.append(path)
        time.sleep(self.hang)
        if any(part in path for part in self.refuse):
            return 500, {"error_code": "INTERNAL_ERROR", "message": body.decode("utf-8", "replace")}
        if path.startswith("/version?fail="):  # from now on
            self.refuse.add(path.partition("=")[2])
            return 200, ""
        if method == "PUT":  # a file for the artifact store
            return 200, {}
        if path == "/version":
            self.late -= 1
            return (500, "") if self.late >= 0 else (200, "3.19.0")
        if "experiments/get-by-name" in path:
            return 200, {"experiment": {"experiment_id": "7", "name": "probe", "lifecycle_stage": "active"}}
        if path == "/v1/traces":
            self._record(body)
            return 200, {}
        given = json.loads(body)
        if path.endswith("delete-traces"):
            self.deletions.append(given)
            return 200, {"traces_deleted": self.left.pop(0) if self.left else 0}
        info = given["trace"]["trace_info"]
        key = info["trace_id"].removeprefix("tr-")
        if self.spans.get(key):  # else its client takes the server for one that keeps no spans
            info["tags"]["mlflow.trace.spansLocation"] = "TRACKING_STORE"
        info["tags"]["mlflow.artifactLocation"] = f"mlflow-artifacts:/7/{key}/artifacts"  # where it may put a file
        self.traces[key] = info
        return 200, {"trace": {"trace_info": info}}

    def _record(self, body: bytes) -> None:
        for resource in ExportTraceServiceRequest.FromString(body).resource_spans:
            for scope in resource.scope_spans:
                for span in scope.spans:
                    given = {one.key: _value(one.value) for one in span.attributes}
                    # a text of its own is sent as JSON, one inside a list or a dict as it is
                    given = {name: json.loads(v) if isinstance(v, str) else v for name, v in given.items()}
                    told = [one for event in span.events for one in event.attributes]
                    said = [_value(one.value) for one in told if one.key == SAID]
                    made = Span(
                        span.name,
                        span.span_id,
                        span.parent_span_id,
                        span.status.code == 2,
                        "".join(said),
                        span.start_time_unix_nano,
                        given,
                    )
                    self.spans[span.trace_id.hex()].append(made)
                    for one in span.attributes:
                        if one.value.WhichOneof("value") == "string_value":
                            one.value.string_value = json.loads(one.value.string_value)
                    self.sent[span.trace_id.hex()].append(MessageToDict(span, preserving_proto_field_name=True))


def _value(value: Any) -> Any:
    """What an attribute holds."""
    kind = value.WhichOneof("value")
    if kind == "kvlist_value":
        return {one.key: _value(one.value) for one in value.kvlist_value.values}
    if kind == "array_value":
        return [_value(one) for one in value.array_value.values]
    return getattr(value, kind) if kind else None


@contextmanager
def serving(port: int = 0) -> Iterator[Server]:
    server = Server()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _answer(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            status, made = server.answer(self.command, self.path, body)
            said = made.encode() if isinstance(made, str) else json.dumps(made).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(said)))
            self.end_headers()
            self.wfile.write(said)

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _answer

        def log_message(self, *_: Any) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as http:
        http.daemon_threads = True
        server.url = f"http://127.0.0.1:{http.server_address[1]}"
        threading.Thread(target=http.serve_forever, args=(0.05,), daemon=True).start()
        try:
            yield server
        finally:
            http.shutdown()


@contextmanager
def traced(*cancelled: type[BaseException]) -> Iterator[Server]:
    """This process traced to a server of its own while the block runs."""
    with serving() as server:
        tracing.start(server.url, "probe", 14, cancelled)
        until(lambda: tracing.drained(0))
        try:
            yield server
        finally:
            tracing.drained(5)
            tracing._project = None


def until(holds: Callable[[], bool], seconds: float = 10.0) -> None:
    end = time.monotonic() + seconds
    while not holds():
        assert time.monotonic() < end, "never"
        time.sleep(0.02)
