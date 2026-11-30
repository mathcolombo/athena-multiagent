import asyncio

from fastapi.testclient import TestClient
from skynet_events import (
    CartCheckedOut,
    InMemoryBus,
    LineItem,
    OrderCancelled,
    StockRejected,
    StockReserved,
    decode,
    new_event,
)

from orders_service.app import create_app


def _checkout_event(cart_id: str = "cart-1"):
    return new_event(
        CartCheckedOut(
            cart_id=cart_id,
            customer_id="cliente-1",
            items=[LineItem(product_id="prod-1", quantity=2, unit_price_cents=500)],
            total_cents=1000,
        ),
        "cart",
    )


def test_unknown_order_returns_404():
    with TestClient(create_app(":memory:", InMemoryBus())) as client:
        response = client.get("/orders/nao-existe")

    assert response.status_code == 404


def test_redelivered_checkout_creates_a_single_order():
    """ORD-BUG-01 / RN-05: reentrega do mesmo cart.checked_out gera um único pedido."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        event = _checkout_event()
        asyncio.run(bus.deliver(event))
        asyncio.run(bus.deliver(event))
        asyncio.run(bus.deliver(event))

        orders = client.get("/orders", params={"customer_id": "cliente-1"}).json()

    assert len(orders) == 1
    assert orders[0]["total_cents"] == 1000
    created = [e for e in bus.published if e.event_type == "order.created"]
    assert len(created) == 1


def test_distinct_checkouts_still_create_distinct_orders():
    """Controle: eventos diferentes continuam gerando pedidos diferentes."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        asyncio.run(bus.deliver(_checkout_event("cart-1")))
        asyncio.run(bus.deliver(_checkout_event("cart-2")))

        orders = client.get("/orders", params={"customer_id": "cliente-1"}).json()

    assert len(orders) == 2


# ---- ORD-FEAT-01 / T2: cancelamento de pedido ----


def _create_order(bus, client, cart_id="cart-1"):
    event = _checkout_event(cart_id)
    asyncio.run(bus.deliver(event))
    orders = client.get("/orders", params={"customer_id": "cliente-1"}).json()
    order = next(o for o in orders if o["cart_id"] == cart_id)
    return order["id"], event


def _cancelled_events(bus):
    return [e for e in bus.published if e.event_type == "order.cancelled"]


def _stock_event(payload):
    return new_event(payload, "catalog")


def test_cancel_pending_order():
    """Cenário: Cancelar pedido pendente."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        response = client.post(f"/orders/{order_id}/cancel", json={"reason": "desisti"})
        assert response.status_code == 200
        assert response.json()["status"] == "CANCELLED"
        assert response.json()["cancel_reason"] == "desisti"
        stored = client.get(f"/orders/{order_id}").json()

    assert stored["status"] == "CANCELLED"
    events = _cancelled_events(bus)
    assert len(events) == 1
    assert decode(events[0], OrderCancelled).previous_status == "PENDING"


def test_cancel_confirmed_order():
    """Cenário: Cancelar pedido confirmado."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        asyncio.run(bus.deliver(_stock_event(StockReserved(order_id=order_id))))
        assert client.get(f"/orders/{order_id}").json()["status"] == "CONFIRMED"

        response = client.post(f"/orders/{order_id}/cancel", json={"reason": "erro no pedido"})
        assert response.status_code == 200
        assert client.get(f"/orders/{order_id}").json()["status"] == "CANCELLED"

    events = _cancelled_events(bus)
    assert len(events) == 1
    assert decode(events[0], OrderCancelled).previous_status == "CONFIRMED"


def test_cancelled_event_carries_order_data_and_correlation():
    """Cenário: Evento carrega dados do pedido e correlação."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, checkout = _create_order(bus, client)
        client.post(f"/orders/{order_id}/cancel", json={"reason": "motivo x"})

    event = _cancelled_events(bus)[0]
    payload = decode(event, OrderCancelled)
    assert event.correlation_id == checkout.correlation_id
    assert payload.order_id == order_id
    assert payload.customer_id == "cliente-1"
    assert payload.total_cents == 1000
    assert payload.reason == "motivo x"
    assert [(i.product_id, i.quantity, i.unit_price_cents) for i in payload.items] == [
        ("prod-1", 2, 500)
    ]


def test_reason_is_trimmed():
    """Cenário: Motivo com espaços nas pontas é normalizado."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        response = client.post(f"/orders/{order_id}/cancel", json={"reason": "  mudei de ideia  "})
        assert response.status_code == 200
        assert client.get(f"/orders/{order_id}").json()["cancel_reason"] == "mudei de ideia"

    assert decode(_cancelled_events(bus)[0], OrderCancelled).reason == "mudei de ideia"


def test_cancel_unknown_order_returns_404():
    """Cenário: Pedido inexistente."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        response = client.post("/orders/nao-existe/cancel", json={"reason": "x"})

    assert response.status_code == 404
    assert _cancelled_events(bus) == []


def test_rejected_order_cannot_be_cancelled():
    """Cenário: Pedido rejeitado não pode ser cancelado."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        asyncio.run(
            bus.deliver(_stock_event(StockRejected(order_id=order_id, reason="sem estoque")))
        )
        response = client.post(f"/orders/{order_id}/cancel", json={"reason": "x"})
        assert response.status_code == 409
        order = client.get(f"/orders/{order_id}").json()

    assert order["status"] == "REJECTED"
    assert order["cancel_reason"] is None
    assert _cancelled_events(bus) == []


def test_cancel_twice_returns_409_and_publishes_once():
    """Cenário: Cancelar duas vezes."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        first = client.post(f"/orders/{order_id}/cancel", json={"reason": "primeiro"})
        second = client.post(f"/orders/{order_id}/cancel", json={"reason": "segundo"})
        order = client.get(f"/orders/{order_id}").json()

    assert first.status_code == 200
    assert second.status_code == 409
    assert order["cancel_reason"] == "primeiro"
    assert len(_cancelled_events(bus)) == 1


def test_missing_or_empty_reason_returns_422():
    """Cenário: Motivo ausente ou vazio."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        url = f"/orders/{order_id}/cancel"
        assert client.post(url, json={}).status_code == 422
        assert client.post(url, json={"reason": ""}).status_code == 422
        assert client.post(url, json={"reason": "   "}).status_code == 422
        assert client.get(f"/orders/{order_id}").json()["status"] == "PENDING"

    assert _cancelled_events(bus) == []


def test_reason_length_limit():
    """Cenário: Motivo acima de 200 caracteres."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        url = f"/orders/{order_id}/cancel"
        too_long = client.post(url, json={"reason": "a" * 201})
        assert too_long.status_code == 422
        assert client.get(f"/orders/{order_id}").json()["status"] == "PENDING"
        # 200 caracteres úteis (mais espaços nas pontas) é aceito
        ok = client.post(url, json={"reason": " " + "a" * 200 + " "})
        assert ok.status_code == 200

    assert len(_cancelled_events(bus)) == 1


def test_queries_show_status_and_reason():
    """Cenário: Consulta mostra status e motivo."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        client.post(f"/orders/{order_id}/cancel", json={"reason": "cliente pediu"})
        single = client.get(f"/orders/{order_id}").json()
        listed = client.get("/orders", params={"customer_id": "cliente-1"}).json()

    assert single["status"] == "CANCELLED"
    assert single["cancel_reason"] == "cliente pediu"
    assert listed[0]["status"] == "CANCELLED"
    assert listed[0]["cancel_reason"] == "cliente pediu"


def test_stock_reserved_after_cancel_keeps_cancelled():
    """Regra: pendente cancelado antes do estoque; stock.reserved não confirma."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        client.post(f"/orders/{order_id}/cancel", json={"reason": "cancelei"})
        asyncio.run(bus.deliver(_stock_event(StockReserved(order_id=order_id))))
        order = client.get(f"/orders/{order_id}").json()

    assert order["status"] == "CANCELLED"
    assert not [e for e in bus.published if e.event_type == "order.confirmed"]


def test_stock_rejected_after_cancel_keeps_cancelled():
    """Regra: pendente cancelado antes do estoque; stock.rejected não rejeita."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        client.post(f"/orders/{order_id}/cancel", json={"reason": "cancelei"})
        asyncio.run(
            bus.deliver(_stock_event(StockRejected(order_id=order_id, reason="sem estoque")))
        )
        order = client.get(f"/orders/{order_id}").json()

    assert order["status"] == "CANCELLED"
    assert order["cancel_reason"] == "cancelei"
    assert not [e for e in bus.published if e.event_type == "order.rejected"]


# ---- ORD-FEAT-01 / T3: saga ignora respostas do estoque em pedido cancelado ----


def test_late_stock_reserved_publishes_nothing_and_is_idempotent():
    """Cenário: Estoque responde depois do cancelamento (stock.reserved, com reentrega)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        client.post(f"/orders/{order_id}/cancel", json={"reason": "cancelei"})
        published_before = len(bus.published)
        late = _stock_event(StockReserved(order_id=order_id))
        asyncio.run(bus.deliver(late))
        asyncio.run(bus.deliver(late))
        order = client.get(f"/orders/{order_id}").json()

    assert order["status"] == "CANCELLED"
    assert order["cancel_reason"] == "cancelei"
    assert len(bus.published) == published_before
    assert [e.event_type for e in bus.published if e.event_type.startswith("order.")] == [
        "order.created",
        "order.cancelled",
    ]


def test_late_stock_rejected_publishes_nothing_and_is_idempotent():
    """Cenário: Estoque responde depois do cancelamento (stock.rejected, com reentrega)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        client.post(f"/orders/{order_id}/cancel", json={"reason": "cancelei"})
        published_before = len(bus.published)
        late = _stock_event(StockRejected(order_id=order_id, reason="sem estoque"))
        asyncio.run(bus.deliver(late))
        asyncio.run(bus.deliver(late))
        order = client.get(f"/orders/{order_id}").json()

    assert order["status"] == "CANCELLED"
    assert order["cancel_reason"] == "cancelei"
    assert len(bus.published) == published_before


def test_late_stock_events_do_not_affect_other_orders():
    """Cenário: Estoque responde depois do cancelamento; outro pedido segue a saga normal."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        cancelled_id, _ = _create_order(bus, client, "cart-1")
        other_id, _ = _create_order(bus, client, "cart-2")
        client.post(f"/orders/{cancelled_id}/cancel", json={"reason": "cancelei"})
        asyncio.run(bus.deliver(_stock_event(StockReserved(order_id=cancelled_id))))
        asyncio.run(bus.deliver(_stock_event(StockReserved(order_id=other_id))))
        cancelled = client.get(f"/orders/{cancelled_id}").json()
        other = client.get(f"/orders/{other_id}").json()

    assert cancelled["status"] == "CANCELLED"
    assert other["status"] == "CONFIRMED"
    confirmed = [e for e in bus.published if e.event_type == "order.confirmed"]
    assert len(confirmed) == 1


def test_late_stock_event_after_cancelling_confirmed_order_keeps_cancelled():
    """Cenário: Estoque responde depois do cancelamento (pedido confirmado e cancelado)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        order_id, _ = _create_order(bus, client)
        asyncio.run(bus.deliver(_stock_event(StockReserved(order_id=order_id))))
        client.post(f"/orders/{order_id}/cancel", json={"reason": "cancelei"})
        published_before = len(bus.published)
        asyncio.run(
            bus.deliver(_stock_event(StockRejected(order_id=order_id, reason="sem estoque")))
        )
        order = client.get(f"/orders/{order_id}").json()

    assert order["status"] == "CANCELLED"
    assert len(bus.published) == published_before
