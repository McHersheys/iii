"""Tests for W3C traceparent propagation through _handle_invoke."""

from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

import iii.iii as iii_module
from iii.iii import III
from iii.iii_constants import InitOptions
from iii_helpers.observability import OtelConfig, init_otel, shutdown_otel


@pytest.fixture(autouse=True)
def otel_setup(monkeypatch):
    # Prevent auto-connect from actually connecting
    async def fake_do_connect(self):
        return None

    monkeypatch.setattr(iii_module.III, "_do_connect", fake_do_connect)

    init_otel(OtelConfig(enabled=True))
    yield
    shutdown_otel()
    # Reset all OTel global singletons so tests don't bleed state
    try:
        import opentelemetry._logs._internal as _li

        _li._LOGGER_PROVIDER = None
        _li._LOGGER_PROVIDER_SET_ONCE._done = False
    except Exception:
        pass
    try:
        import opentelemetry.trace._internal as _ti

        _ti._TRACER_PROVIDER = None
        _ti._TRACER_PROVIDER_SET_ONCE._done = False
    except Exception:
        pass
    try:
        import opentelemetry.metrics._internal as _mi

        _mi._METER_PROVIDER = None
        _mi._METER_PROVIDER_SET_ONCE._done = False
    except Exception:
        pass


def test_handle_invoke_restores_trace_context_from_traceparent():
    """Handler should run inside the parent OTel context extracted from traceparent."""
    from opentelemetry import trace

    captured_trace_id: list[int] = []

    async def handler(data):
        span = trace.get_current_span()
        ctx = span.get_span_context()
        if ctx.is_valid:
            captured_trace_id.append(ctx.trace_id)
        return {"ok": True}

    client = III(address="ws://localhost:9999", options=InitOptions(worker_name="test"))
    client.register_function("test::fn", handler)

    # Real W3C traceparent: trace_id = 4bf92f3577b34da6a3ce929d0e0e4736
    fake_traceparent = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"

    # Use a non-None invocation_id with mocked _send so _invoke_with_otel_context is awaited
    with patch.object(client, "_send", new_callable=AsyncMock):
        client._run_on_loop(
            client._handle_invoke(
                invocation_id="test-invocation-id",
                path="test::fn",
                data={},
                traceparent=fake_traceparent,
            )
        )

    expected_trace_id = 0x4BF92F3577B34DA6A3CE929D0E0E4736
    assert captured_trace_id, "handler did not capture an active span"
    assert captured_trace_id[0] == expected_trace_id

    client.shutdown()


def test_handle_invoke_without_traceparent_runs_normally():
    """Handler should run fine when no traceparent is provided."""
    called: list[bool] = []

    async def handler(data):
        called.append(True)
        return {"ok": True}

    client = III(address="ws://localhost:9999", options=InitOptions(worker_name="test"))
    client.register_function("test::fn", handler)

    with patch.object(client, "_send", new_callable=AsyncMock):
        client._run_on_loop(
            client._handle_invoke(
                invocation_id="test-invocation-id",
                path="test::fn",
                data={},
                traceparent=None,
            )
        )

    assert called

    client.shutdown()


def test_sync_handler_propagates_otel_context_to_nested_trigger_void():
    """Sync handlers should keep the inbound span current for downstream trigger calls."""
    from iii.iii import TriggerAction

    sent_messages: list[Any] = []

    async def capture_send(message):
        sent_messages.append(message)

    client = III(address="ws://localhost:9999", options=InitOptions(worker_name="test"))

    def handler(data):
        client.trigger(
            {
                "function_id": "downstream::fn",
                "payload": {"ok": True},
                "action": TriggerAction.Void(),
            }
        )
        return {"ok": True}

    client.register_function("test::sync_fn", handler)

    fake_traceparent = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"

    with patch.object(client, "_send", side_effect=capture_send):
        client._run_on_loop(
            client._handle_invoke(
                invocation_id="test-invocation-id",
                path="test::sync_fn",
                data={},
                traceparent=fake_traceparent,
            )
        )

    nested = [
        msg
        for msg in sent_messages
        if getattr(msg, "function_id", None) == "downstream::fn"
    ]
    assert nested, "sync handler did not emit downstream trigger"
    assert nested[0].traceparent is not None
    assert nested[0].traceparent.split("-")[1] == "4bf92f3577b34da6a3ce929d0e0e4736"

    client.shutdown()
