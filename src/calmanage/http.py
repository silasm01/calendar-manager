"""HTTP client used for all reads.

The client refuses every method that can change data on a server, so a bug
in a source plugin or in the legacy import cannot write to a calendar.
Writes to targets go only through calmanage.targets, behind the write guard.
"""

from __future__ import annotations

import httpx

from . import __version__

READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "PROPFIND", "REPORT"})


class WriteRefused(RuntimeError):
    """Raised when code tries to send a writing HTTP method through the read client."""


class _ReadOnlyTransport(httpx.BaseTransport):
    def __init__(self, inner: httpx.BaseTransport):
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.method.upper() not in READ_METHODS:
            raise WriteRefused(f"{request.method} {request.url.host} refused: read-only client")
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


def read_only_client(timeout: float = 20.0, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    inner = transport or httpx.HTTPTransport(retries=2)
    return httpx.Client(
        transport=_ReadOnlyTransport(inner),
        timeout=timeout,
        follow_redirects=True,
        headers={"User-Agent": f"calmanage/{__version__}"},
    )
