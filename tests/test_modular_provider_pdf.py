"""Regression checks for extracted provider and PDF presentation boundaries."""

from __future__ import annotations

from decimal import Decimal

import pytest
from fastapi import HTTPException

from mplacas.providers import connection_http, router
from mplacas.providers.accounts import NEPVIEWER
from mplacas.reports.export import pdf_components, pdf_formatting, pdf_renderer, pdf_style


def test_credential_parser_refuses_unknown_fields_without_echo() -> None:
    secret = "synthetic-secret-do-not-echo"
    body = ('{"login":"test","password":"' + secret + '","extra":true}').encode()
    with pytest.raises(HTTPException) as exc:
        connection_http._parse_body(body, connectable={NEPVIEWER})
    assert exc.value.status_code == 422
    assert secret not in str(exc.value.detail)


def test_router_keeps_runtime_provider_gate(monkeypatch) -> None:
    body = b'{"login":"test","password":"synthetic"}'
    monkeypatch.setattr(router, "_CONNECTABLE", frozenset())
    with pytest.raises(HTTPException) as exc:
        router._parse_body(body)
    assert exc.value.detail == "provider_unsupported"
    monkeypatch.setattr(router, "_CONNECTABLE", frozenset({NEPVIEWER}))
    provider, _ = router._parse_body(body)
    assert provider == NEPVIEWER


def test_pdf_legacy_imports_and_formatting_are_preserved() -> None:
    assert pdf_renderer._number_br is pdf_formatting._number_br
    assert pdf_renderer._styles is pdf_style._styles
    assert pdf_renderer._KpiRow is pdf_components._KpiRow
    assert pdf_formatting._number_br(Decimal("-0.001")) == "0,00"
    assert pdf_formatting._format_value("1234.5", "BRL") == "R$ 1.234,50"
    assert pdf_formatting._safe_text("<value>") == "&lt;value&gt;"
