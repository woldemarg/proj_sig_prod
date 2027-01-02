"""Navigation's client (13 §8): each request as the reader whose turn it is, a few at once from the whole process, and
one that may pass asked once more. A failure is an `ApiError`, navigation's own or the one that stands for it."""

import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx
from ig_common.http import ApiError

AT_ONCE = 4  # requests at navigation from this process: half of its pool, which the map's page shares
PAUSE = 1.0  # seconds before a request is sent again


@dataclass(frozen=True)
class Reader:
    """Who asks: the identity headers of the request that began the turn (10 §9), and its correlation id."""

    user: str
    roles: str
    correlation_id: str


def client(url: str) -> httpx.Client:
    """Navigation at `url`. It ends a slow statement by itself, long before the read's timeout."""
    return httpx.Client(base_url=url, timeout=httpx.Timeout(30.0, connect=5.0))


class Navigation:
    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        self.slots = threading.BoundedSemaphore(AT_ONCE)  # each held for one request

    def ask(
        self,
        corpus: str,
        reader: Reader,
        path: str,
        body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """The answer to a `POST` of `body` to the corpus's `path`, or to a `GET` where there is none."""
        request = self.client.build_request(
            "GET" if body is None else "POST",
            f"/v1/corpora/{corpus}/{path}",
            json=body,
            params=params,
            headers={"X-User-Id": reader.user, "X-User-Roles": reader.roles, "X-Correlation-Id": reader.correlation_id},
        )
        try:
            return self._once(request)
        except ApiError as failure:
            if not failure.retryable:
                raise
        time.sleep(PAUSE)
        return self._once(request)

    def _once(self, request: httpx.Request) -> dict[str, Any]:
        try:
            with self.slots:
                response = self.client.send(request)
        except httpx.TimeoutException:
            raise ApiError("upstream_timeout", "navigation did not answer in time", retryable=True) from None
        except httpx.HTTPError:
            raise ApiError("dependency_unavailable", "navigation could not be reached", retryable=True) from None
        try:
            answer = response.json()
            if response.is_success and isinstance(answer, dict):
                return answer
            error = answer["error"]
            code, message, retryable = str(error["code"]), str(error["message"]), bool(error["retryable"])
            details = error.get("details")
        except ValueError, KeyError, TypeError:  # neither an answer nor the error object of 10 §7
            code, retryable, details = "upstream_error", response.status_code >= 500, None
            message = f"navigation's answer, of status {response.status_code}, could not be read"
        raise ApiError(code, message, details, retryable)
