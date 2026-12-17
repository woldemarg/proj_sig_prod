"""The datasets API: datasets made, filled file by file, processed, and read with the state of each file.

It answers as the stack's other APIs do, whose shared code runs on another Python: the identity comes in the proxy's
`X-User-Id` and `X-User-Roles`, an error is `{"error": {code, message, retryable, details?, correlation_id}}`, and
every answer carries `X-Correlation-Id`. Reads need `reader`, changes `curator`, and a build `operator`, since it seals
the corpus's batches.
"""

import logging
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException

from ig_datasets import store
from ig_datasets.store import BadName, BuildState, Datasets, DatasetState, FileState, Refused, UnknownDataset

ROLES = ("reader", "curator", "operator", "admin")  # each includes the ones before it
STATUS = {
    "invalid_request": 400,
    "unauthenticated": 401,
    "forbidden": 403,
    "not_found": 404,
    "conflict": 409,
    "payload_too_large": 413,
    "internal_error": 500,
}
FORM_BYTES = 2**16  # the body beside the file: the multipart framing
log = logging.getLogger("ig_datasets")


class ApiError(Exception):
    def __init__(self, code: str, message: str, details: dict[str, list[str]] | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.details = code, message, details


class NewDataset(BaseModel):
    title: Annotated[str, Field(max_length=200, pattern=r"^[^\x00]*\S[^\x00]*$")]


class File(BaseModel):
    name: str
    size: int
    state: FileState
    reason: str | None


class NewBuild(BaseModel):
    corpus_id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,39}$")]


class Build(BaseModel):
    corpus_id: str
    state: BuildState  # `sent`: the corpus has the files, and the stack builds its graph
    reason: str | None


class Dataset(BaseModel):
    dataset_id: uuid.UUID
    title: str
    created_at: str
    state: DatasetState
    files: dict[FileState, int]  # how many files are in each state
    build: Build | None


class DatasetDetail(BaseModel):
    dataset_id: uuid.UUID
    title: str
    created_at: str
    state: DatasetState
    files: list[File]
    build: Build | None


class DatasetList(BaseModel):
    items: list[Dataset]


def role(needed: str) -> Callable[..., None]:
    """A dependency that refuses a request whose identity does not hold `needed` or above."""
    sufficient = set(ROLES[ROLES.index(needed) :])

    def check(x_user_id: Annotated[str, Header()] = "", x_user_roles: Annotated[str, Header()] = "") -> None:
        if not x_user_id.strip():
            raise ApiError("unauthenticated", "the request carries no X-User-Id")
        if sufficient.isdisjoint(name.strip() for name in x_user_roles.split(",")):
            raise ApiError("forbidden", f"this operation needs the role {needed}")

    return check


def _datasets(request: Request) -> Datasets:
    datasets: Datasets = request.app.state.datasets
    return datasets


Reader, Curator, Operator = Depends(role("reader")), Depends(role("curator")), Depends(role("operator"))
Held = Annotated[Datasets, Depends(_datasets)]
router = APIRouter(prefix="/v1/datasets", tags=["datasets"])


def _summary(dataset: store.Dataset) -> Dataset:
    return Dataset(
        dataset_id=uuid.UUID(dataset.id),
        title=dataset.title,
        created_at=dataset.created_at,
        state=dataset.state,
        files=Counter(file.state for file in dataset.files),
        build=_build(dataset),
    )


def _build(dataset: store.Dataset) -> Build | None:
    if (made := dataset.build) is None:
        return None
    return Build(corpus_id=made.corpus_id, state=made.state, reason=made.reason)


def _file(file: store.File) -> File:
    return File(name=file.name, size=file.size, state=file.state, reason=file.reason)


@router.post("", status_code=201, dependencies=[Curator])
def create_dataset(body: NewDataset, datasets: Held) -> Dataset:
    return _summary(datasets.create(body.title.strip()))


@router.get("", dependencies=[Reader])
def list_datasets(datasets: Held) -> DatasetList:
    """The newest first."""
    return DatasetList(items=[_summary(dataset) for dataset in reversed(datasets.every())])


@router.get("/{dataset_id}", dependencies=[Reader])
def get_dataset(dataset_id: uuid.UUID, datasets: Held) -> DatasetDetail:
    dataset = datasets.get(dataset_id)
    return DatasetDetail(
        dataset_id=dataset_id,
        title=dataset.title,
        created_at=dataset.created_at,
        state=dataset.state,
        files=[_file(file) for file in dataset.files],
        build=_build(dataset),
    )


@router.post("/{dataset_id}/files", status_code=201, dependencies=[Curator])
def add_file(dataset_id: uuid.UUID, file: UploadFile, datasets: Held, request: Request) -> File:
    most = request.app.state.max_file_bytes
    if (file.size or 0) > most:
        raise ApiError("payload_too_large", f"the file is larger than {most} bytes")
    if not file.size:
        raise ApiError("invalid_request", "the file is empty", {"fields": ["file"]})
    return _file(datasets.add(dataset_id, file.filename or "", file.file))


@router.post("/{dataset_id}:process", status_code=202, dependencies=[Curator])
def process_dataset(dataset_id: uuid.UUID, datasets: Held) -> Dataset:
    """Every file of a new dataset queued, after which it takes no more; of a processed one, the files that failed."""
    return _summary(datasets.start(dataset_id))


@router.post("/{dataset_id}:build", status_code=202, dependencies=[Operator])
def build_dataset(dataset_id: uuid.UUID, body: NewBuild, datasets: Held) -> Dataset:
    """The dataset's texts queued for a corpus that exists; again for the same one, only what it lacks is added."""
    return _summary(datasets.build(dataset_id, body.corpus_id))


def _answer(request: Request, error: ApiError) -> JSONResponse:
    body = {"code": error.code, "message": error.message, "retryable": error.code == "internal_error"}
    body |= {"details": error.details} if error.details else {}
    body |= {"correlation_id": request.state.correlation_id}
    return JSONResponse({"error": body}, status_code=STATUS[error.code])


def create(datasets: Datasets, max_file_bytes: int) -> FastAPI:
    """The API over `datasets`, whose files are at most `max_file_bytes` each."""
    app = FastAPI(title="InsightGraph Datasets API", version="1.0.0")
    app.state.datasets, app.state.max_file_bytes = datasets, max_file_bytes
    app.include_router(router)

    @app.middleware("http")
    async def correlate(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        try:
            request.state.correlation_id = str(uuid.UUID(request.headers.get("X-Correlation-Id", "")))
        except ValueError:
            request.state.correlation_id = str(uuid.uuid4())
        length = int(request.headers.get("Content-Length") or 0)
        if "Transfer-Encoding" in request.headers or length > max_file_bytes + FORM_BYTES:  # before it is read
            message = f"the body has no length, or the file is larger than {max_file_bytes} bytes"
            response: Response = _answer(request, ApiError("payload_too_large", message))
        else:
            try:
                response = await call_next(request)
            except Exception:
                log.exception("request failed", extra={"correlation_id": request.state.correlation_id})
                failed = ApiError("internal_error", "the request failed; the log has its correlation id")
                response = _answer(request, failed)
        response.headers["X-Correlation-Id"] = request.state.correlation_id
        return response

    @app.exception_handler(ApiError)
    async def api_error(request: Request, error: ApiError) -> JSONResponse:
        return _answer(request, error)

    @app.exception_handler(UnknownDataset)
    async def unknown(request: Request, error: UnknownDataset) -> JSONResponse:
        return _answer(request, ApiError("not_found", f"no dataset {error}"))

    @app.exception_handler(Refused)
    async def refused(request: Request, error: Refused) -> JSONResponse:
        if isinstance(error, BadName):
            return _answer(request, ApiError("invalid_request", str(error), {"fields": ["file"]}))
        return _answer(request, ApiError("conflict", str(error)))

    @app.exception_handler(RequestValidationError)
    async def malformed(request: Request, error: RequestValidationError) -> JSONResponse:
        fields = sorted({".".join(str(part) for part in e["loc"][:2]) for e in error.errors()})
        return _answer(request, ApiError("invalid_request", "the request is malformed", {"fields": fields}))

    @app.exception_handler(HTTPException)
    async def routing(request: Request, error: HTTPException) -> JSONResponse:
        code = "not_found" if error.status_code == 404 else "invalid_request"
        return _answer(request, ApiError(code, str(error.detail)))

    @app.get("/health", tags=["operations"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
