from uuid import uuid4

import pytest
from pydantic import ValidationError

import skynet_events
from skynet_events import (
    InMemoryBus,
    OrderCancelled,
    ProductPriceChanged,
    StockLow,
    StockReserved,
    decode,
    new_event,
)


def test_decode_round_trip():
    event = new_event(
        ProductPriceChanged(product_id="p1", old_price_cents=100, new_price_cents=90), "catalog"
    )

    assert event.event_type == "product.price_changed"
    assert decode(event, ProductPriceChanged).new_price_cents == 90


def test_stock_low_round_trip():
    """CAT-FEAT-01 T1: contrato do evento stock.low (base dos cenários de aviso)."""
    event = new_event(StockLow(product_id="p1", name="Teclado", stock=2, threshold=5), "catalog")

    assert event.event_type == "stock.low"
    assert event.payload == {"product_id": "p1", "name": "Teclado", "stock": 2, "threshold": 5}
    decoded = decode(event, StockLow)
    assert (decoded.product_id, decoded.name, decoded.stock, decoded.threshold) == (
        "p1",
        "Teclado",
        2,
        5,
    )


def test_stock_low_propagates_correlation_id():
    correlation_id = uuid4()
    event = new_event(
        StockLow(product_id="p1", name="Teclado", stock=0, threshold=1), "catalog", correlation_id
    )

    assert event.correlation_id == correlation_id


def test_stock_low_is_exported_with_event_type():
    assert skynet_events.StockLow is StockLow
    assert StockLow.EVENT_TYPE == "stock.low"


@pytest.mark.parametrize("field,value", [("stock", -1), ("threshold", -1)])
def test_stock_low_rejects_negative_values(field, value):
    data = {"product_id": "p1", "name": "Teclado", "stock": 1, "threshold": 5}
    data[field] = value

    with pytest.raises(ValidationError):
        StockLow(**data)


def test_stock_low_decode_rejects_other_event_type():
    event = new_event(StockReserved(order_id="o1"), "catalog")

    with pytest.raises(ValueError):
        decode(event, StockLow)


def _cancelled_data(**overrides):
    data = {
        "order_id": "o1",
        "customer_id": "c1",
        "items": [{"product_id": "p1", "quantity": 2, "unit_price_cents": 500}],
        "total_cents": 1000,
        "reason": "Cliente desistiu",
        "previous_status": "PENDING",
    }
    data.update(overrides)
    return data


def test_order_cancelled_round_trip_and_correlation():
    """ORD-FEAT-01 T1, cenário: Evento carrega dados do pedido e correlação."""
    correlation_id = uuid4()
    event = new_event(OrderCancelled(**_cancelled_data()), "orders", correlation_id)

    assert event.event_type == "order.cancelled"
    assert event.correlation_id == correlation_id
    assert event.payload == _cancelled_data()
    decoded = decode(event, OrderCancelled)
    assert decoded.order_id == "o1"
    assert decoded.customer_id == "c1"
    assert decoded.items[0].quantity == 2
    assert decoded.total_cents == 1000
    assert decoded.reason == "Cliente desistiu"
    assert decoded.previous_status == "PENDING"


def test_order_cancelled_is_exported_with_event_type():
    assert skynet_events.OrderCancelled is OrderCancelled
    assert OrderCancelled.EVENT_TYPE == "order.cancelled"
    assert "OrderCancelled" in skynet_events.__all__


@pytest.mark.parametrize("status", ["PENDING", "CONFIRMED"])
def test_order_cancelled_accepts_cancellable_previous_status(status):
    assert OrderCancelled(**_cancelled_data(previous_status=status)).previous_status == status


@pytest.mark.parametrize("status", ["REJECTED", "CANCELLED", "pending", ""])
def test_order_cancelled_rejects_invalid_previous_status(status):
    with pytest.raises(ValidationError):
        OrderCancelled(**_cancelled_data(previous_status=status))


@pytest.mark.parametrize(
    "field", ["order_id", "customer_id", "items", "total_cents", "reason", "previous_status"]
)
def test_order_cancelled_requires_all_fields(field):
    data = _cancelled_data()
    del data[field]

    with pytest.raises(ValidationError):
        OrderCancelled(**data)


def test_order_cancelled_decode_rejects_other_event_type():
    event = new_event(StockReserved(order_id="o1"), "catalog")

    with pytest.raises(ValueError):
        decode(event, OrderCancelled)


def test_decode_rejects_wrong_type():
    event = new_event(StockReserved(order_id="o1"), "catalog")

    with pytest.raises(ValueError):
        decode(event, ProductPriceChanged)


async def test_in_memory_bus_dispatches_by_event_type():
    bus = InMemoryBus()
    received = []

    async def handler(event):
        received.append(event)

    await bus.subscribe("orders", ["stock.reserved"], handler)
    await bus.publish(new_event(StockReserved(order_id="o1"), "catalog"))

    assert len(received) == 1


async def test_rabbitmq_bus_retries_until_broker_is_up(monkeypatch):
    import aio_pika

    from skynet_events import bus as bus_module

    attempts = []

    async def flaky_connect(url):
        attempts.append(url)
        if len(attempts) < 3:
            raise ConnectionRefusedError("broker subindo")
        return "conexao"

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(aio_pika, "connect_robust", flaky_connect)
    monkeypatch.setattr(bus_module.asyncio, "sleep", no_wait)

    assert await bus_module.RabbitMqBus("amqp://x", connect_timeout_s=30)._connect_with_retry() == "conexao"
    assert len(attempts) == 3


async def test_rabbitmq_bus_gives_up_after_timeout(monkeypatch):
    import aio_pika

    from skynet_events import bus as bus_module

    async def refused(url):
        raise ConnectionRefusedError("sem broker")

    monkeypatch.setattr(aio_pika, "connect_robust", refused)

    with pytest.raises(ConnectionRefusedError):
        await bus_module.RabbitMqBus("amqp://x", connect_timeout_s=0)._connect_with_retry()
