from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest

from mplacas.alerts.ledger import InMemoryAlertDeliveryLedger
from mplacas.alerts.models import AlertCandidate, AlertDeliveryStatus, AlertSeverity
from mplacas.alerts.runtime import dispatch_alert_with_ledger
from mplacas.alerts.telegram import TelegramAlertProvider, format_telegram_alert


def _alert(severity: AlertSeverity = AlertSeverity.WARNING) -> AlertCandidate:
    return AlertCandidate(
        fingerprint="plant-1:LOW_PRODUCTION:2026-07-12",
        severity=severity,
        title="Produção abaixo do esperado",
        message="A geração ficou abaixo da linha de base do período.",
        recommended_action="Verificar disponibilidade e comunicação do inversor.",
        occurred_at=datetime(2026, 7, 12, 12, 30, tzinfo=UTC),
    )


def test_format_telegram_alert_follows_the_message_standard() -> None:
    text = format_telegram_alert(_alert())

    assert text == (
        "🟡 <b>Produção abaixo do esperado</b>\n"
        "\n"
        "A geração ficou abaixo da linha de base do período.\n"
        "\n"
        "<b>Próximo passo:</b> Verificar disponibilidade e comunicação do inversor."
    )


def test_format_telegram_alert_names_the_plant_and_uses_severity_icon() -> None:
    alert = AlertCandidate(
        fingerprint="plant-1:x",
        severity=AlertSeverity.CRITICAL,
        title="Produção abaixo do esperado",
        message="Em 12/12 a usina gerou 4,0 kWh.",
        recommended_action="Confira o inversor.",
        occurred_at=datetime(2026, 12, 12, 9, 7, tzinfo=UTC),
        plant_name="Usina <Weliton>",
    )

    text = format_telegram_alert(alert)

    assert text.startswith("🔴 <b>Produção abaixo do esperado</b>\nUsina &lt;Weliton&gt;\n")
    assert "WARNING" not in text and "CRITICAL" not in text


def test_telegram_provider_rejects_blank_credentials() -> None:
    with pytest.raises(ValueError, match="bot token"):
        TelegramAlertProvider(bot_token=" ", chat_id="123")

    with pytest.raises(ValueError, match="chat id"):
        TelegramAlertProvider(bot_token="token", chat_id=" ")


class SuccessfulProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def send(self, alert: AlertCandidate) -> None:
        self.calls += 1


class FailingProvider:
    async def send(self, alert: AlertCandidate) -> None:
        raise TimeoutError("telegram unavailable")


@pytest.mark.asyncio
async def test_runtime_marks_only_confirmed_delivery_and_skips_duplicate() -> None:
    ledger = InMemoryAlertDeliveryLedger()
    provider = SuccessfulProvider()

    first = await dispatch_alert_with_ledger(_alert(), provider=provider, ledger=ledger)
    second = await dispatch_alert_with_ledger(_alert(), provider=provider, ledger=ledger)

    assert first.status is AlertDeliveryStatus.SENT
    assert second.status is AlertDeliveryStatus.SKIPPED
    assert second.reason == "duplicate alert"
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_runtime_allows_retry_after_provider_failure() -> None:
    ledger = InMemoryAlertDeliveryLedger()

    failed = await dispatch_alert_with_ledger(_alert(), provider=FailingProvider(), ledger=ledger)
    recovered_provider = SuccessfulProvider()
    recovered = await dispatch_alert_with_ledger(
        _alert(), provider=recovered_provider, ledger=ledger
    )

    assert failed.status is AlertDeliveryStatus.FAILED
    assert recovered.status is AlertDeliveryStatus.SENT
    assert recovered_provider.calls == 1


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


@pytest.mark.asyncio
async def test_send_message_omits_optional_fields_when_not_given() -> None:
    provider = TelegramAlertProvider(bot_token="token", chat_id="123")
    mock_client = AsyncMock()
    mock_client.post.return_value = _FakeResponse({"ok": True})
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False

    with patch("mplacas.alerts.telegram.httpx.AsyncClient", return_value=mock_client):
        await provider.send_message("plain text")

    payload = mock_client.post.call_args.kwargs["json"]
    assert payload["text"] == "plain text"
    assert "parse_mode" not in payload
    assert "reply_markup" not in payload


@pytest.mark.asyncio
async def test_send_message_includes_parse_mode_and_inline_keyboard() -> None:
    provider = TelegramAlertProvider(bot_token="token", chat_id="123")
    mock_client = AsyncMock()
    mock_client.post.return_value = _FakeResponse({"ok": True})
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False
    reply_markup = {"inline_keyboard": [[{"text": "Abrir painel", "url": "https://example.test"}]]}

    with patch("mplacas.alerts.telegram.httpx.AsyncClient", return_value=mock_client):
        await provider.send_message(
            "<b>rich</b>", parse_mode="HTML", reply_markup=reply_markup
        )

    payload = mock_client.post.call_args.kwargs["json"]
    assert payload["parse_mode"] == "HTML"
    assert payload["reply_markup"] == reply_markup


@pytest.mark.asyncio
async def test_send_delivers_html_with_dashboard_button() -> None:
    provider = TelegramAlertProvider(bot_token="token", chat_id="123")
    mock_client = AsyncMock()
    mock_client.post.return_value = _FakeResponse({"ok": True})
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False

    with patch("mplacas.alerts.telegram.httpx.AsyncClient", return_value=mock_client):
        await provider.send(_alert())

    payload = mock_client.post.call_args.kwargs["json"]
    assert payload["text"] == format_telegram_alert(_alert())
    assert payload["parse_mode"] == "HTML"
    assert payload["reply_markup"] == {
        "inline_keyboard": [
            [{"text": "Abrir painel", "url": "https://mplacas-frontend.pages.dev/dashboard"}]
        ]
    }


@pytest.mark.asyncio
async def test_runtime_respects_minimum_severity_without_calling_provider() -> None:
    ledger = InMemoryAlertDeliveryLedger()
    provider = SuccessfulProvider()

    result = await dispatch_alert_with_ledger(
        _alert(AlertSeverity.INFO),
        provider=provider,
        ledger=ledger,
        minimum_severity=AlertSeverity.WARNING,
    )

    assert result.status is AlertDeliveryStatus.SKIPPED
    assert result.reason == "below minimum severity"
    assert provider.calls == 0
