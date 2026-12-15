"""The `vertex` backend (08 §3.1): embeddings of a Vertex AI publisher model through its `:predict` method.

The backend's `key_variable` names the path of a Google credentials file: an authorized user's, as
`gcloud auth application-default login` writes it, or a service account's key. Its OAuth access token is fetched at the
first request and again when it expires. A route's input type is sent as the model's task type and its `dimensions` as
the output dimensionality; a text above the model's input limit is refused, not cut.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import google.auth.exceptions
import google.auth.transport.requests
from google.auth.credentials import Credentials
from google.oauth2.credentials import Credentials as UserCredentials
from google.oauth2.service_account import Credentials as ServiceAccountCredentials
from ig_common.http import ApiError

SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
TASKS = {"query": "RETRIEVAL_QUERY", "passage": "RETRIEVAL_DOCUMENT"}


class Token:
    """The access token of the credentials file at `path`. A file that cannot be read, or of another type (an external
    account's names a program or an address to fetch from), refuses the start."""

    def __init__(self, path: str) -> None:
        try:
            info = json.loads(Path(path).read_text(encoding="utf-8"))
            if info.get("type") == "authorized_user":
                self.credentials: Credentials = UserCredentials.from_authorized_user_info(info, SCOPES)
            elif info.get("type") == "service_account":
                self.credentials = ServiceAccountCredentials.from_service_account_info(info, scopes=SCOPES)
            else:
                raise ValueError("its type is neither authorized_user nor service_account")
        except (OSError, ValueError, AttributeError) as error:  # a JSON error is a ValueError; a list has no `get`
            raise SystemExit(f"invalid configuration: the Vertex AI credentials file: {error}") from None
        self.lock = asyncio.Lock()

    async def headers(self, backend: str) -> dict[str, str]:
        """The token's header, fetched first if there is none or it expired; one fetch at a time."""
        async with self.lock:
            if not self.credentials.valid:
                try:  # the library's fetch blocks, so it runs beside the event loop
                    await asyncio.to_thread(self.credentials.refresh, google.auth.transport.requests.Request())
                except google.auth.exceptions.RefreshError:  # revoked, expired or disabled: a person acts
                    message = f"backend {backend} refused the gateway's credentials"
                    raise ApiError("upstream_error", message, retryable=False) from None
                except google.auth.exceptions.TransportError:
                    raise ApiError("dependency_unavailable", f"backend {backend}'s token server is away") from None
        headers: dict[str, str] = {}
        self.credentials.apply(headers)
        return headers


def body(texts: list[str], input_type: str, dimensions: int) -> dict[str, Any]:
    return {
        "instances": [{"content": text, "task_type": TASKS[input_type]} for text in texts],
        "parameters": {"outputDimensionality": dimensions, "autoTruncate": False},
    }


def parsed(answer: dict[str, Any]) -> tuple[list[list[float]], int]:
    """The vectors of a `:predict` answer in input order, and the tokens it counted."""
    embeddings = [prediction["embeddings"] for prediction in answer["predictions"]]
    vectors = [[float(value) for value in embedding["values"]] for embedding in embeddings]
    return vectors, sum(int(embedding["statistics"]["token_count"]) for embedding in embeddings)
