"""Tests offline de configuración TLS en geoprocessing/net.py."""

from __future__ import annotations

import ssl

from geoprocessing import net


def test_ssl_context_nunca_desactiva_verificacion(monkeypatch):
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("REQUESTS_CA_BUNDLE", raising=False)
    ctx = net.ssl_context()
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True
