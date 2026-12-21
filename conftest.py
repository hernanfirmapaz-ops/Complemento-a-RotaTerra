"""Configuración global de pytest: prohíbe conexiones de red externas en todos los tests (#218)."""

from __future__ import annotations

import socket
from collections.abc import Iterator
from typing import Any

import pytest

_ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_ORIG_SOCKET_CONNECT = socket.socket.connect
_ORIG_SOCKET_CONNECT_EX = socket.socket.connect_ex


def _is_external_address(address: Any) -> bool:
    if isinstance(address, tuple) and len(address) >= 1:
        host = str(address[0]).strip().lower()
        return bool(host) and host not in _ALLOWED_LOCAL_HOSTS
    return False


@pytest.fixture(autouse=True)
def _block_external_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Bloquea socket.connect / connect_ex hacia hosts externos y falla el test si intentó salir a red."""
    attempted: list[Any] = []

    def guarded_connect(self: socket.socket, address: Any) -> Any:
        if _is_external_address(address):
            attempted.append(address)
            raise RuntimeError(f"Red bloqueada en pytest (#218): intento de conexión a {address!r}.")
        return _ORIG_SOCKET_CONNECT(self, address)

    def guarded_connect_ex(self: socket.socket, address: Any) -> int:
        if _is_external_address(address):
            attempted.append(address)
            raise RuntimeError(f"Red bloqueada en pytest (#218): intento de conexión a {address!r}.")
        return _ORIG_SOCKET_CONNECT_EX(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    yield
    if attempted:
        pytest.fail(
            f"El test intentó conectarse a red externa ({attempted}); "
            "mockeá la llamada externa con monkeypatch o httpx.MockTransport (#218)."
        )
