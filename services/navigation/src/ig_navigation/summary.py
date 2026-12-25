"""A node's summary, relayed to the description API (07 §6.1, 06 §6.1; plan WP8.5). Navigation's service token,
`X-Caller: navigation`, the reader's identity headers and the request's correlation id go with the request; the answer
comes back as description gave it, a stream event by event as it comes, and the relay holds no worker thread while it
waits, so open streams do not stall the other routes. A description service out of reach, or one that refuses
navigation's own token, is `dependency_unavailable`, and node details, which read the contract views, answer without
it."""

from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse
from ig_common import http
from pydantic import BaseModel
from starlette.background import BackgroundTask

from ig_navigation.expand import NodeRef

router = APIRouter()
OBJECT = {"schema": {"type": "object"}}
ANSWERS: dict[int | str, dict[str, Any]] = {
    200: {"content": {"application/json": OBJECT, "text/event-stream": {"schema": {"type": "string"}}}},
    202: {"content": {"application/json": OBJECT}, "description": "Being generated."},
}
RESPONSES = ANSWERS | http.errors(400, 401, 403, 404, 409, 422, 429, 502, 503, 504)  # its own and description's


class SummaryRequest(BaseModel):
    refresh: bool = False


@router.post(
    "/v1/corpora/{corpus_id}/nodes/{node_ref}/summary",
    tags=["map"],
    operation_id="getSummary",
    responses=RESPONSES,
)
async def get_summary(
    who: Annotated[str, Depends(http.role("reader"))],
    corpus_id: http.CorpusId,
    node_ref: NodeRef,
    request: Request,
    body: SummaryRequest = SummaryRequest(),  # noqa: B008  # an absent body is the default request
) -> Response:
    description: httpx.AsyncClient | None = request.app.state.description
    if description is None:
        raise http.ApiError("dependency_unavailable", "this process is given no description service")
    headers = {
        "Accept": request.headers.get("accept", "application/json"),
        "X-User-Id": who,
        "X-User-Roles": request.headers.get("x-user-roles", ""),
        "X-Correlation-Id": request.state.correlation_id,
    }
    sent = description.build_request(
        "POST", f"/v1/corpora/{corpus_id}/nodes/{node_ref}/summary", json=body.model_dump(), headers=headers
    )
    try:
        answer = await description.send(sent, stream=True)
    except httpx.HTTPError:
        raise http.ApiError("dependency_unavailable", "the description service could not be reached") from None
    if answer.status_code == 401:  # navigation's own token, not the reader's
        await answer.aclose()
        raise http.ApiError("dependency_unavailable", "the description service refused navigation's token")
    kept = {k: v for k, v in answer.headers.items() if k.lower() in ("content-type", "cache-control")}
    if answer.headers.get("content-type", "").startswith("text/event-stream"):
        return StreamingResponse(
            answer.aiter_raw(), status_code=answer.status_code, headers=kept, background=BackgroundTask(answer.aclose)
        )
    try:
        content = await answer.aread()
    finally:
        await answer.aclose()
    return Response(content, status_code=answer.status_code, headers=kept)
