import asyncio
import sqlite3

import pytest
from fastapi.testclient import TestClient
from skynet_events import InMemoryBus, OrderCreated, new_event
from skynet_events.contracts import LineItem

from catalog_service.app import create_app


def test_create_product_publishes_event():
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        response = client.post("/products", json={"name": "Teclado", "price_cents": 15000, "stock": 5})

    assert response.status_code == 201
    assert [event.event_type for event in bus.published] == ["product.created"]


def test_patch_price_publishes_price_changed_with_old_and_new_price():
    """CAT-BUG-01 (RN-02): alterar o preço pelo PATCH deve publicar
    product.price_changed, para que o carrinho atualize seu snapshot.
    Sem a correção, o preço antigo era lido após o update e o evento
    nunca era publicado (antigo == novo)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = client.post("/products", json={"name": "Mouse", "price_cents": 5000, "stock": 3}).json()
        response = client.patch(f"/products/{created['id']}", json={"price_cents": 7500})

        assert response.status_code == 200
        assert client.get(f"/products/{created['id']}").json()["price_cents"] == 7500

    changed = [event for event in bus.published if event.event_type == "product.price_changed"]
    assert len(changed) == 1
    assert changed[0].payload == {
        "product_id": created["id"],
        "old_price_cents": 5000,
        "new_price_cents": 7500,
    }


def test_patch_without_price_change_does_not_publish_price_changed():
    """Complemento CAT-BUG-01: PATCH que não muda o preço não gera evento."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = client.post("/products", json={"name": "Mouse", "price_cents": 5000, "stock": 3}).json()
        client.patch(f"/products/{created['id']}", json={"name": "Mouse Gamer"})
        client.patch(f"/products/{created['id']}", json={"price_cents": 5000})

    assert [event.event_type for event in bus.published] == ["product.created"]


# ---- CAT-FEAT-01 / T2: limite de estoque baixo por produto ----


def _types(bus):
    return [event.event_type for event in bus.published]


def _new(client, **extra):
    body = {"name": "Item", "price_cents": 1000, "stock": 10, **extra}
    response = client.post("/products", json=body)
    assert response.status_code == 201
    return response.json()


def test_create_with_threshold_returns_threshold_and_not_low():
    """Cenário: Cadastrar produto com limite."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, low_stock_threshold=5)
        fetched = client.get(f"/products/{created['id']}").json()

    assert created["low_stock_threshold"] == 5
    assert fetched["low_stock_threshold"] == 5
    assert fetched["low_stock"] is False
    assert "stock.low" not in _types(bus)


def test_create_without_threshold_is_null_and_not_low():
    """Cenário: Cadastrar produto sem limite."""
    with TestClient(create_app(":memory:", InMemoryBus())) as client:
        created = _new(client, stock=0)
        fetched = client.get(f"/products/{created['id']}").json()

    assert fetched["low_stock_threshold"] is None
    assert fetched["low_stock"] is False


@pytest.mark.parametrize("value", [-1, 1.5, "abc"])
def test_create_with_invalid_threshold_is_rejected(value):
    """Cenário: Limite inválido é rejeitado (cadastro)."""
    with TestClient(create_app(":memory:", InMemoryBus())) as client:
        response = client.post(
            "/products",
            json={"name": "X", "price_cents": 1, "stock": 1, "low_stock_threshold": value},
        )
        assert response.status_code == 422
        assert client.get("/products").json() == []


@pytest.mark.parametrize("value", [-1, 1.5, "abc"])
def test_patch_with_invalid_threshold_is_rejected_and_changes_nothing(value):
    """Cenário: Limite inválido é rejeitado (alteração)."""
    with TestClient(create_app(":memory:", InMemoryBus())) as client:
        created = _new(client, low_stock_threshold=5)
        response = client.patch(
            f"/products/{created['id']}", json={"name": "Outro", "low_stock_threshold": value}
        )
        after = client.get(f"/products/{created['id']}").json()

    assert response.status_code == 422
    assert after["low_stock_threshold"] == 5
    assert after["name"] == "Item"


def test_threshold_zero_is_valid_and_never_low():
    """Limite zero é permitido (inteiro >= 0) e nunca deixa o produto baixo."""
    with TestClient(create_app(":memory:", InMemoryBus())) as client:
        created = _new(client, stock=0, low_stock_threshold=0)

    assert created["low_stock_threshold"] == 0
    assert created["low_stock"] is False


def test_patch_other_fields_preserves_threshold():
    """Cenário: Alterar outros campos preserva o limite."""
    with TestClient(create_app(":memory:", InMemoryBus())) as client:
        created = _new(client, low_stock_threshold=5)
        response = client.patch(f"/products/{created['id']}", json={"price_cents": 2000})
        client.patch(f"/products/{created['id']}", json={"name": "Novo", "stock": 8})
        fetched = client.get(f"/products/{created['id']}").json()

    assert response.status_code == 200
    assert response.json()["low_stock_threshold"] == 5
    assert fetched["low_stock_threshold"] == 5
    assert fetched["price_cents"] == 2000


def test_patch_null_threshold_removes_it_without_warning():
    """Cenário: Remover o limite (sem aviso)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=2, low_stock_threshold=5)
        assert created["low_stock"] is True
        before = _types(bus).count("stock.low")

        response = client.patch(f"/products/{created['id']}", json={"low_stock_threshold": None})
        client.patch(f"/products/{created['id']}", json={"stock": 0})
        fetched = client.get(f"/products/{created['id']}").json()

    assert response.status_code == 200
    assert fetched["low_stock_threshold"] is None
    assert fetched["low_stock"] is False
    assert _types(bus).count("stock.low") == before


def test_patch_threshold_recomputes_low_stock_flag():
    """Cenário: Consulta informa limite e situação (após configurar/alterar limite)."""
    with TestClient(create_app(":memory:", InMemoryBus())) as client:
        created = _new(client, stock=3)
        raised = client.patch(f"/products/{created['id']}", json={"low_stock_threshold": 5}).json()
        lowered = client.patch(f"/products/{created['id']}", json={"low_stock_threshold": 3}).json()

    assert raised["low_stock_threshold"] == 5 and raised["low_stock"] is True
    assert lowered["low_stock_threshold"] == 3 and lowered["low_stock"] is False


def test_get_reports_threshold_and_situation_for_all_products():
    """Cenário: Consulta informa limite e situação."""
    with TestClient(create_app(":memory:", InMemoryBus())) as client:
        sem = _new(client, name="A sem limite")
        normal = _new(client, name="B normal", stock=10, low_stock_threshold=5)
        igual = _new(client, name="C igual", stock=5, low_stock_threshold=5)
        baixo = _new(client, name="D baixo", stock=4, low_stock_threshold=5)
        listing = {p["id"]: p for p in client.get("/products").json()}
        single = client.get(f"/products/{baixo['id']}").json()

    expected = {
        sem["id"]: (None, False),
        normal["id"]: (5, False),
        igual["id"]: (5, False),
        baixo["id"]: (5, True),
    }
    assert set(listing) == set(expected)
    for product_id, (threshold, low) in expected.items():
        assert listing[product_id]["low_stock_threshold"] == threshold
        assert listing[product_id]["low_stock"] is low
    assert single["low_stock"] is True and single["low_stock_threshold"] == 5


def test_reservation_updates_low_stock_flag_in_query():
    """Cenário: Consulta informa limite e situação (flag acompanha a reserva)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=10, low_stock_threshold=5)
        order = OrderCreated(
            order_id="o-1",
            cart_id="cart-1",
            customer_id="c-1",
            items=[LineItem(product_id=created["id"], quantity=6, unit_price_cents=1000)],
            total_cents=6000,
        )
        asyncio.run(bus.deliver(new_event(order, "orders")))
        fetched = client.get(f"/products/{created['id']}").json()

    assert "stock.reserved" in _types(bus)
    assert fetched["stock"] == 4
    assert fetched["low_stock"] is True


def test_existing_database_is_migrated(tmp_path):
    """Migração: base antiga sem as colunas ganha limite nulo e flag funcional."""
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE products (
            id TEXT PRIMARY KEY, name TEXT NOT NULL,
            price_cents INTEGER NOT NULL, stock INTEGER NOT NULL
        );
        CREATE TABLE processed_events (event_id TEXT PRIMARY KEY);
        INSERT INTO products VALUES ('p1', 'Legado', 100, 3);
        """
    )
    conn.commit()
    conn.close()

    with TestClient(create_app(path, InMemoryBus())) as client:
        legacy = client.get("/products/p1").json()
        patched = client.patch("/products/p1", json={"low_stock_threshold": 5}).json()

    assert legacy["low_stock_threshold"] is None
    assert legacy["low_stock"] is False
    assert patched["low_stock_threshold"] == 5 and patched["low_stock"] is True

    with TestClient(create_app(path, InMemoryBus())) as client:
        assert client.get("/products/p1").json()["low_stock_threshold"] == 5


# ---- CAT-FEAT-01 / T3: aviso stock.low em cadastro, alteração manual e limite ----


def _lows(bus):
    return [event for event in bus.published if event.event_type == "stock.low"]


def test_create_already_below_threshold_publishes_stock_low():
    """Cenário: Cadastrar produto já abaixo do limite."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, name="Cabo", stock=2, low_stock_threshold=5)

    assert created["low_stock"] is True
    lows = _lows(bus)
    assert len(lows) == 1
    assert lows[0].payload["product_id"] == created["id"]
    assert lows[0].payload["name"] == "Cabo"
    assert lows[0].payload["stock"] == 2
    assert lows[0].payload["threshold"] == 5


def test_manual_stock_drop_crossing_threshold_publishes_stock_low():
    """Cenário: Alteração manual cruza o limite para baixo."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, name="Fone", stock=10, low_stock_threshold=5)
        assert _lows(bus) == []
        response = client.patch(f"/products/{created['id']}", json={"stock": 4})

    assert response.json()["low_stock"] is True
    lows = _lows(bus)
    assert len(lows) == 1
    assert lows[0].payload["product_id"] == created["id"]
    assert lows[0].payload["name"] == "Fone"
    assert lows[0].payload["stock"] == 4
    assert lows[0].payload["threshold"] == 5


def test_stock_equal_to_threshold_is_not_low():
    """Cenário: Estoque igual ao limite não é baixo."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=10, low_stock_threshold=5)
        response = client.patch(f"/products/{created['id']}", json={"stock": 5})

    assert response.json()["low_stock"] is False
    assert _lows(bus) == []


def test_no_repeat_warning_while_stock_stays_low():
    """Cenário: Sem repetição enquanto continua baixo."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=10, low_stock_threshold=5)
        client.patch(f"/products/{created['id']}", json={"stock": 4})
        client.patch(f"/products/{created['id']}", json={"stock": 2})
        client.patch(f"/products/{created['id']}", json={"stock": 0})
        fetched = client.get(f"/products/{created['id']}").json()

    assert len(_lows(bus)) == 1
    assert fetched["low_stock"] is True


def test_restock_then_new_crossing_warns_again():
    """Cenário: Reposição e novo cruzamento voltam a avisar."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=4, low_stock_threshold=5)
        assert len(_lows(bus)) == 1
        restocked = client.patch(f"/products/{created['id']}", json={"stock": 5}).json()
        assert restocked["low_stock"] is False
        assert len(_lows(bus)) == 1
        dropped = client.patch(f"/products/{created['id']}", json={"stock": 3}).json()

    assert dropped["low_stock"] is True
    lows = _lows(bus)
    assert len(lows) == 2
    assert lows[1].payload["stock"] == 3


def test_threshold_above_current_stock_publishes_stock_low():
    """Cenário: Limite maior que o estoque atual gera aviso."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, name="Hub", stock=3)
        assert _lows(bus) == []
        response = client.patch(f"/products/{created['id']}", json={"low_stock_threshold": 5})

    assert response.json()["low_stock"] is True
    lows = _lows(bus)
    assert len(lows) == 1
    assert lows[0].payload["product_id"] == created["id"]
    assert lows[0].payload["stock"] == 3
    assert lows[0].payload["threshold"] == 5


def test_changing_threshold_without_changing_situation_does_not_warn():
    """Cenário: Alterar limite sem mudar a situação."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=3, low_stock_threshold=5)
        assert len(_lows(bus)) == 1
        response = client.patch(f"/products/{created['id']}", json={"low_stock_threshold": 8})

    assert response.json()["low_stock"] is True
    assert response.json()["low_stock_threshold"] == 8
    assert len(_lows(bus)) == 1


def test_lowering_threshold_below_stock_clears_flag_without_warning():
    """Cenário: Alterar limite para baixo do estoque."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=3, low_stock_threshold=5)
        response = client.patch(f"/products/{created['id']}", json={"low_stock_threshold": 2})

    assert response.json()["low_stock"] is False
    assert len(_lows(bus)) == 1  # apenas o aviso do cadastro


def test_product_without_threshold_never_warns():
    """Regra: produto sem limite nunca avisa (alteração manual até zero)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=10)
        client.patch(f"/products/{created['id']}", json={"stock": 1})
        client.patch(f"/products/{created['id']}", json={"stock": 0})

    assert _lows(bus) == []


# ---- CAT-FEAT-01 / T4: aviso stock.low na reserva de pedido ----


def _order(order_id, items):
    return OrderCreated(
        order_id=order_id,
        cart_id=f"cart-{order_id}",
        customer_id="c-1",
        items=[
            LineItem(product_id=product_id, quantity=quantity, unit_price_cents=1000)
            for product_id, quantity in items
        ],
        total_cents=1000 * sum(quantity for _, quantity in items),
    )


def _deliver(bus, order, correlation_id=None):
    event = new_event(order, "orders", correlation_id)
    asyncio.run(bus.deliver(event))
    return event


def test_order_reservation_crossing_threshold_publishes_reserved_and_low():
    """Cenário: Reserva de pedido cruza o limite para baixo."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, name="Monitor", stock=10, low_stock_threshold=5)
        origin = _deliver(bus, _order("o-1", [(created["id"], 6)]))
        fetched = client.get(f"/products/{created['id']}").json()

    assert fetched["stock"] == 4
    assert fetched["low_stock"] is True
    reserved = [e for e in bus.published if e.event_type == "stock.reserved"]
    assert len(reserved) == 1
    assert reserved[0].payload["order_id"] == "o-1"
    lows = _lows(bus)
    assert len(lows) == 1
    assert lows[0].payload["product_id"] == created["id"]
    assert lows[0].payload["name"] == "Monitor"
    assert lows[0].payload["stock"] == 4
    assert lows[0].payload["threshold"] == 5
    assert lows[0].correlation_id == origin.correlation_id
    assert reserved[0].correlation_id == origin.correlation_id


def test_order_reservation_publishes_one_low_per_crossed_product_only():
    """Cenário: Reserva de pedido cruza o limite para baixo (vários produtos)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        a = _new(client, name="A", stock=10, low_stock_threshold=5)
        b = _new(client, name="B", stock=10, low_stock_threshold=5)
        c = _new(client, name="C sem limite", stock=10)
        _deliver(bus, _order("o-2", [(a["id"], 6), (b["id"], 2), (c["id"], 9)]))

    assert [e.payload["product_id"] for e in _lows(bus)] == [a["id"]]


def test_order_reservation_not_crossing_threshold_does_not_warn():
    """Cenário: Reserva de pedido que termina no limite não avisa."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=10, low_stock_threshold=5)
        _deliver(bus, _order("o-3", [(created["id"], 5)]))
        fetched = client.get(f"/products/{created['id']}").json()

    assert fetched["stock"] == 5
    assert fetched["low_stock"] is False
    assert "stock.reserved" in _types(bus)
    assert _lows(bus) == []


@pytest.mark.parametrize("initial_stock", [3, 10])
def test_rejected_reservation_does_not_warn_or_change_stock(initial_stock):
    """Cenário: Reserva rejeitada não avisa (produto normal ou já baixo)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=initial_stock, low_stock_threshold=5)
        lows_before = len(_lows(bus))
        _deliver(bus, _order("o-4", [(created["id"], initial_stock + 1)]))
        fetched = client.get(f"/products/{created['id']}").json()

    assert fetched["stock"] == initial_stock
    assert "stock.rejected" in _types(bus)
    assert "stock.reserved" not in _types(bus)
    assert len(_lows(bus)) == lows_before


def test_partially_failing_order_rejects_all_and_warns_nobody():
    """Cenário: Reserva rejeitada não avisa (tudo ou nada com vários itens)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        a = _new(client, name="A", stock=10, low_stock_threshold=5)
        b = _new(client, name="B", stock=1, low_stock_threshold=5)
        lows_before = len(_lows(bus))
        _deliver(bus, _order("o-5", [(a["id"], 8), (b["id"], 2)]))
        stock_a = client.get(f"/products/{a['id']}").json()["stock"]

    assert stock_a == 10
    assert "stock.rejected" in _types(bus)
    assert len(_lows(bus)) == lows_before


def test_redelivered_order_created_does_not_duplicate_reservation_or_warning():
    """Cenário: Reentrega do mesmo order.created não duplica o aviso."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=10, low_stock_threshold=5)
        event = _deliver(bus, _order("o-6", [(created["id"], 6)]))
        published_after_first = len(bus.published)
        asyncio.run(bus.deliver(event))
        asyncio.run(bus.deliver(event))
        fetched = client.get(f"/products/{created['id']}").json()

    assert len(bus.published) == published_after_first
    assert len(_lows(bus)) == 1
    assert _types(bus).count("stock.reserved") == 1
    assert fetched["stock"] == 4


def test_reservation_while_already_low_does_not_warn_again():
    """Cenário: Sem repetição enquanto continua baixo (reserva)."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=10, low_stock_threshold=5)
        client.patch(f"/products/{created['id']}", json={"stock": 4})
        assert len(_lows(bus)) == 1
        _deliver(bus, _order("o-7", [(created["id"], 2)]))
        fetched = client.get(f"/products/{created['id']}").json()

    assert fetched["stock"] == 2
    assert fetched["low_stock"] is True
    assert _types(bus).count("stock.reserved") == 1
    assert len(_lows(bus)) == 1


def test_restock_after_reservation_warning_allows_new_crossing_by_reservation():
    """Cenário: Sem repetição enquanto continua baixo / reposição volta a avisar."""
    bus = InMemoryBus()
    with TestClient(create_app(":memory:", bus)) as client:
        created = _new(client, stock=10, low_stock_threshold=5)
        _deliver(bus, _order("o-8", [(created["id"], 6)]))
        client.patch(f"/products/{created['id']}", json={"stock": 10})
        _deliver(bus, _order("o-9", [(created["id"], 6)]))

    assert len(_lows(bus)) == 2
