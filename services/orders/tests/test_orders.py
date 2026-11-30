import asyncio

from fastapi.testclient import TestClient
from skynet_events import CartCheckedOut, InMemoryBus, LineItem, new_event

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
