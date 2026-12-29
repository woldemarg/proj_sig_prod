"""What a service did, step by step, in the stack's MLflow (11 §7): one trace for each turn of the agent or written
description, with the text its model was given and what it answered.

A service calls `start` once. Until the server has answered, and without its address at all, every other name here does
nothing. None of them changes the work it is called from: what fails in MLflow is a log line without its text, and what
the work raises is passed on as it was. MLflow's own threads send what is written; a full queue drops it."""

import atexit
import contextlib
import contextvars
import importlib.util
import json
import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Annotated, Any

import pydantic
from pydantic_core import to_jsonable_python

from ig_common import settings

if TYPE_CHECKING:
    from mlflow.entities import LiveSpan
    from mlflow.tracing.export.async_export_queue import AsyncTraceExportQueue

log = logging.getLogger("ig_common.tracing")
RETRY = 5.0  # seconds until a server that did not answer is asked again: the stack starts it beside the services
SWEEP, PAGE, GAP = 3600.0, 100, 1.0  # old traces are deleted each hour, so many at a call, with so long between two
QUIET = 60.0  # seconds without a second line about what is lost at one place: a turn has dozens of steps
EXIT = 1.0  # seconds a process that ends gives what is not sent yet; what is then left is lost
MLFLOW = {  # its defaults suit a server far away: two minutes for a write and seven more attempts at it
    "MLFLOW_DISABLE_TELEMETRY": "true",
    "MLFLOW_HTTP_REQUEST_TIMEOUT": "5",  # Docker kills a service ten seconds after its signal to stop
    "MLFLOW_HTTP_REQUEST_MAX_RETRIES": "0",
    "MLFLOW_USE_BATCH_SPAN_PROCESSOR": "false",  # a second store before the queue, which is the bounded one
    "MLFLOW_ASYNC_TRACE_LOGGING_MAX_QUEUE_SIZE": "200",
    "MLFLOW_ASYNC_TRACE_LOGGING_MAX_WORKERS": "2",
    "MLFLOW_TRACE_BUFFER_TTL_SECONDS": "7200",  # an open trace is dropped at this age: a turn may take over an hour
    "MLFLOW_TRACE_EXTRACT_ATTACHMENTS": "false",  # a text that reads as a file goes where the deletion does not reach
}
# what MLflow asks for at every step and its tracing package lacks: Python looks for a missing module anew each time
ABSENT = ("IPython", "dbruntime", "mlflow.agent", "mlflow.pyfunc", "pyspark")

_project: str | None = None  # its id on the server, once that has answered: tracing is on
_queue: AsyncTraceExportQueue | None = None
_cancelled: tuple[type[BaseException], ...] = ()
_live: contextvars.ContextVar[LiveSpan | None] = contextvars.ContextVar("live", default=None)  # the open step


class Settings(settings.Settings):
    """The settings of a service that traces."""

    mlflow_url: str | None = None  # without it nothing is traced; `tracing.yaml` sets it
    trace_days: Annotated[int, pydantic.Field(ge=0, le=3650)] = 14  # a trace is deleted at this age; 0: none is made


class Span:
    """A step of a trace while it is open; with none to write to, each method does nothing. What it holds may be given
    as a call that makes it, which is then made only for a trace, and does no harm where it fails."""

    def __init__(self, live: LiveSpan | None) -> None:
        self.live = live

    def gave(self, output: Any) -> None:
        if self.live:
            _safely(lambda live: live.set_outputs(_plain(output)), self.live)

    def failed(self, why: Exception | str) -> None:
        if self.live:
            _safely(self.live.record_exception, why)

    def answered(self, answer: dict[str, Any]) -> None:
        """A model call's `answer`, the gateway's (08 §6): the message with its reasoning and calls, why it ended, the
        model that gave it and its tokens."""
        if self.live:
            _safely(self._answered, self.live, answer)

    def _answered(self, live: LiveSpan, answer: dict[str, Any]) -> None:
        [choice], used = answer["choices"], answer["usage"]
        said = {"message": shown(choice["message"]), "finish_reason": choice["finish_reason"]}
        live.set_outputs(_plain({"choices": [said]}))
        tokens = {
            "input_tokens": used["prompt_tokens"],
            "output_tokens": used["completion_tokens"],
            "total_tokens": used["total_tokens"],
            "cache_read_input_tokens": used.get("cached_prompt_tokens") or 0,
        }
        live.set_attributes({"mlflow.llm.model": answer["model"], "mlflow.chat.tokenUsage": tokens})
        tag(model=answer["model"])


def start(url: str | None, project: str, days: int, cancelled: tuple[type[BaseException], ...] = ()) -> None:
    """Traces go to `project` of the MLflow server at `url` from its first answer on, and are deleted at the age of
    `days`. Without an address, or with 0 days, MLflow is not even loaded. `cancelled` are the errors by which the
    service's own work is stopped on purpose."""
    global _cancelled
    if url is None or days == 0:
        return
    os.environ.update(MLFLOW)
    try:
        import mlflow  # noqa: F401
    except ModuleNotFoundError as missing:  # a wrong build, which the guard of each call would hide for ever
        sys.exit(f"IG_MLFLOW_URL is set, and the package mlflow-tracing is not installed: {missing}")
    _cancelled = cancelled
    unquoted = _Unquoted()
    for theirs in map(logging.getLogger, ("mlflow", "opentelemetry")):
        theirs.handlers, theirs.propagate = [unquoted], False
        theirs.setLevel(logging.WARNING)
    logging.getLogger("mlflow.tracing.export.mlflow_v3").setLevel(logging.DEBUG)  # where a step it lost is told of
    threading.Thread(target=_kept, args=(url, project, days), name="tracing", daemon=True).start()


def root(name: str, given: Any, *, session: str | None = None, **tags: object) -> AbstractContextManager[Span]:
    """A trace, open while its block runs: never a step of another one that is open on this thread. Those with one
    `session` are read as one conversation."""
    if _project is None:
        return _open(None)
    held = {"mlflow.trace.session": session} if session else {}
    return _open(_begun(name, given, tags=_texts(tags), metadata=held, experiment_id=_project))


def span(name: str, kind: str, given: Any, **attributes: Any) -> AbstractContextManager[Span]:
    """A step inside the open trace, of one of MLflow's kinds (`CHAIN`, `TOOL`, `CHAT_MODEL`). Work given to another
    thread takes a copy of its context along, one for each call; without an open trace nothing is written."""
    parent = _live.get()
    return _open(parent and _begun(name, given, span_type=kind, parent_span=parent, attributes=attributes))


def chat(request: dict[str, Any]) -> AbstractContextManager[Span]:
    """A model call inside the open trace: the `request` as the gateway gets it, but for a turn's `replay`, which is the
    provider's own form of what the turn says."""
    given = request | {"messages": [shown(message) for message in request["messages"]]}
    form = {"mlflow.message.format": "openai", "mlflow.chat.tools": request.get("tools") or []}
    return span("chat", "CHAT_MODEL", given, **form)


def tag(**tags: object) -> None:
    """Tags of the open trace, for what is known only now; one that is None is left out."""
    if live := _live.get():
        _safely(_tagged, live.trace_id, _texts(tags))


def retried(code: str) -> None:
    """What the open step waits for failed by `code` and is asked for once more."""
    if live := _live.get():
        _safely(lambda: live.set_attribute("retried", [*(live.get_attribute("retried") or []), code]))


def _tagged(trace: str, tags: dict[str, str]) -> None:
    from mlflow.tracing.trace_manager import InMemoryTraceManager

    with InMemoryTraceManager.get_instance().get_trace(trace) as held:
        if held:
            held.info.tags.update(tags)


def drained(seconds: float) -> bool:
    """Whether tracing is on and all it was given is sent, waited for no longer than `seconds`."""
    if _project is None or _queue is None:
        return False
    end = time.monotonic() + seconds
    while _queue._queue.unfinished_tasks and time.monotonic() < end:
        time.sleep(0.02)
    return not _queue._queue.unfinished_tasks


def _begun(name: str, given: Any, **how: Any) -> LiveSpan | None:
    import mlflow

    return _safely(lambda: mlflow.start_span_no_context(name, inputs=_plain(given), **how))


@contextlib.contextmanager
def _open(live: LiveSpan | None) -> Iterator[Span]:
    if live is None:
        yield Span(None)
        return
    opened, before = Span(live), _live.set(live)
    try:
        yield opened
    except BaseException as error:
        state, reason = "failed", getattr(error, "code", "internal_error")  # of 10 §7
        if isinstance(error, Exception) and not isinstance(error, _cancelled):
            opened.failed(error)
        else:  # stopped on purpose, or the process ends
            state, reason = "cancelled", None
            _safely(live.set_attribute, "state", state)
        if live.parent_id is None:
            tag(state=state, reason=reason)
        raise
    finally:
        _safely(_live.reset, before)  # which another context than the one it was opened in refuses
        _safely(live.end)


def _safely[T](call: Callable[..., T], *given: Any) -> T | None:
    try:
        return call(*given)
    except Exception as error:
        log.warning("a trace was not written: %s", type(error).__name__)
        return None


def _plain(value: Any) -> Any:
    """`value`, or what it makes, as a span can hold it: one whole number beyond 64 bits, or half of a surrogate pair,
    and MLflow would send none of it."""
    made = value() if callable(value) else value
    text = json.dumps(made, ensure_ascii=False, default=_as_json).encode("utf-8", "replace")
    return json.loads(text, parse_int=lambda digits: n if -(2**63) <= (n := int(digits)) < 2**63 else digits)


def shown(message: dict[str, Any]) -> dict[str, Any]:
    return {name: value for name, value in message.items() if name != "replay"}


def _as_json(one: object) -> Any:
    return to_jsonable_python(one, fallback=str)


def _texts(tags: dict[str, object]) -> dict[str, str]:
    return {name: str(value) for name, value in tags.items() if value is not None}


class _Unquoted(logging.Handler):
    """The two libraries' warnings by the place they come from alone: their text quotes an error or the server's answer,
    and that the text of a trace (11 §6)."""

    def __init__(self) -> None:
        super().__init__()
        self.told: dict[str, float] = {}  # when each place was last named

    def emit(self, record: logging.LogRecord) -> None:
        place = f"{record.name}.{record.funcName}"
        if record.created - self.told.get(place, 0.0) >= QUIET:
            self.told[place] = record.created
            log.warning("a trace may lack steps: a warning in %s", place)


def _kept(url: str, project: str, days: int) -> None:
    """The thread that sets MLflow up once it answers, and then deletes what is older than `days`, for good."""
    global _project
    told = False
    while True:
        pause = SWEEP
        try:
            if _project is None:
                _project = _set_up(url, project)
                log.info("traces are written to MLflow")
            if _swept(_project, days) == PAGE:
                pause = GAP
        except Exception as failure:
            error = type(failure).__name__
            if _project is not None:  # told each time: text of the corpora is kept past its age
                log.warning("old traces were not deleted, tried again in %d s: %s", pause, error)
            else:
                pause = RETRY
                if not told:
                    log.warning("MLflow does not answer, and is asked again every %d s: %s", pause, error)
                told = True
        time.sleep(pause)


def _set_up(url: str, project: str) -> str:
    """The id of `project` on the server, made there when it is new. The steps after it reach into MLflow beyond its
    documented calls, and are held by the tests of the pinned version."""
    global _queue
    import mlflow
    from mlflow.tracing import provider
    from mlflow.tracing.client import TracingClient

    for name in ABSENT:
        if importlib.util.find_spec(name) is None:
            sys.modules[name] = None  # type: ignore[assignment]
    mlflow.set_tracking_uri(url)
    found = mlflow.set_experiment(project).experiment_id
    store: Any = TracingClient().store
    if store._get_server_version(store.get_host_creds()) is None:
        store._get_server_version.cache_clear()  # else it is remembered, and no span is sent for as long as we run
        raise ConnectionError("the server does not tell its version")
    mlflow.tracing.enable()  # else the first span makes the exporter
    exporter: Any = provider._get_trace_exporter()
    # else a trace whose steps the server refused goes to its files, which the deletion by age does not reach
    exporter._should_log_spans_to_artifacts = lambda _: False
    if _queue is None:
        atexit.register(drained, EXIT)  # in the place of MLflow's own step, which sends all, however long that takes
    _queue = exporter._async_queue
    atexit.unregister(exporter._async_queue._at_exit_callback)
    return found


def _swept(project: str, days: int) -> int:
    from mlflow.tracing.client import TracingClient

    before = int((time.time() - days * 86400) * 1000)
    return TracingClient().delete_traces(project, max_timestamp_millis=before, max_traces=PAGE)
