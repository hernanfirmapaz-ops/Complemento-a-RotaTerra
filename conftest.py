"""Configuración global de pytest para Complemento a RotaTerra.

1. Aísla completamente la persistencia en disco de los tests para evitar contaminar
   la base local de desarrollo (`data/runs/`) con lotes sintéticos o corridas de prueba.
2. Prohíbe conexiones de red externas en todos los tests (#218).
"""

from __future__ import annotations

import os
import socket
from collections.abc import Iterator
from typing import Any

import pytest

_ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_PROXY_ENV_VARS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
_ORIG_SOCKET_CONNECT = socket.socket.connect
_ORIG_SOCKET_CONNECT_EX = socket.socket.connect_ex


@pytest.fixture(autouse=True, scope="session")
def isolate_test_data_dir(tmp_path_factory: pytest.TempPathFactory):
    test_runs = tmp_path_factory.mktemp("isolated_test_runs")
    os.environ["ROTATERRA_DATA_DIR"] = str(test_runs)
    try:
        from services.api.app.core import config
        from services.api.app.services import store
        config.DATA_DIR = test_runs
        store.DATA_DIR = test_runs
    except ImportError:
        pass


def _is_external_address(address: Any) -> bool:
    if isinstance(address, tuple) and len(address) >= 1:
        host = str(address[0]).strip().lower()
        return bool(host) and host not in _ALLOWED_LOCAL_HOSTS
    return False


@pytest.fixture(autouse=True)
def _block_external_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Limpia variables de proxy, bloquea socket.connect/connect_ex externos y falla si salió a red."""
    for var in _PROXY_ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    # Evita que WhiteboxTools.__init__ intente descargar el binario desde www.whiteboxgeo.com en CI
    try:
        import whitebox.whitebox_tools as wbt_mod

        monkeypatch.setattr(wbt_mod, "download_wbt", lambda *_a, **_kw: None)
    except Exception:
        pass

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
