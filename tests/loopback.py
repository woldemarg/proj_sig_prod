"""An app on a free loopback port, for what a test client cannot show: a stream as it is sent, a reader that leaves, a
client of its own library over a socket."""

import contextlib
import threading
import time
from collections.abc import Awaitable, Callable, Iterator

import uvicorn


@contextlib.contextmanager
def serving(app: Callable[..., Awaitable[None]]) -> Iterator[str]:
    """`app` on a free loopback port: its address."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(10)
