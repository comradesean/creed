"""Asks an `HttpListener` of a test, on loopback."""

import http.client
import socket
from collections.abc import Mapping
from contextlib import closing

from acb.web import HttpListener


def ask(
    server: HttpListener,
    target: str,
    method: str = "GET",
    body: bytes | None = None,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, str | None, bytes]:
    """The status, the content type and the body of the answer."""
    with closing(http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)) as client:
        client.request(method, target, body, dict(headers or {}))
        reply = client.getresponse()
        return reply.status, reply.getheader("Content-Type"), reply.read()


def send(server: HttpListener, *parts: bytes) -> bytes:
    """Everything the server says to `parts`, each sent by itself."""
    with socket.create_connection(("127.0.0.1", server.port), timeout=5) as client:
        client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for part in parts:
            client.sendall(part)
        return rest(client)


def rest(client: socket.socket) -> bytes:
    """What the server still says, up to its end of the connection."""
    answer = b""
    while chunk := client.recv(4096):
        answer += chunk
    return answer
