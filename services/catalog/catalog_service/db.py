import sqlite3
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
    stock INTEGER NOT NULL CHECK (stock >= 0),
    low_stock_threshold INTEGER CHECK (low_stock_threshold >= 0),
    low_stock INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS processed_events (event_id TEXT PRIMARY KEY);
"""

_REFRESH_FLAG_SQL = """
UPDATE products
SET low_stock = CASE
    WHEN low_stock_threshold IS NOT NULL AND stock < low_stock_threshold THEN 1 ELSE 0 END
"""


class CatalogDb:
    def __init__(self, path: str) -> None:
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Adiciona as colunas de estoque baixo em bases criadas antes delas."""
        columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(products)")}
        with self.conn:
            if "low_stock_threshold" not in columns:
                self.conn.execute(
                    "ALTER TABLE products ADD COLUMN low_stock_threshold INTEGER "
                    "CHECK (low_stock_threshold >= 0)"
                )
            if "low_stock" not in columns:
                self.conn.execute(
                    "ALTER TABLE products ADD COLUMN low_stock INTEGER NOT NULL DEFAULT 0"
                )
                self.conn.execute(_REFRESH_FLAG_SQL)

    def create_product(
        self,
        name: str,
        price_cents: int,
        stock: int,
        low_stock_threshold: int | None = None,
    ) -> sqlite3.Row:
        product_id = str(uuid4())
        with self.conn:
            self.conn.execute(
                "INSERT INTO products "
                "(id, name, price_cents, stock, low_stock_threshold, low_stock) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    product_id,
                    name,
                    price_cents,
                    stock,
                    low_stock_threshold,
                    0,
                ),
            )
        return self.get_product(product_id)

    def refresh_low_stock(self, product_id: str) -> bool:
        """Única decisão de estoque baixo: recalcula e grava o flag do produto.

        Retorna True somente na transição normal→baixo (a que deve gerar aviso).
        """
        with self.conn:
            row = self.conn.execute(
                "SELECT stock, low_stock_threshold, low_stock FROM products WHERE id = ?",
                (product_id,),
            ).fetchone()
            if row is None:
                return False
            threshold = row["low_stock_threshold"]
            is_low = threshold is not None and row["stock"] < threshold
            if is_low != bool(row["low_stock"]):
                self.conn.execute(
                    "UPDATE products SET low_stock = ? WHERE id = ?", (int(is_low), product_id)
                )
        return is_low and not row["low_stock"]

    def get_product(self, product_id: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM products WHERE id = ?", (product_id,)
        ).fetchone()

    def list_products(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM products ORDER BY name").fetchall()

    def update_product(
        self,
        product_id: str,
        name: str | None = None,
        price_cents: int | None = None,
        stock: int | None = None,
        low_stock_threshold: int | None = None,
        set_threshold: bool = False,
    ) -> sqlite3.Row | None:
        """`set_threshold` distingue limite ausente (preserva) de nulo (remove)."""
        with self.conn:
            self.conn.execute(
                """
                UPDATE products
                SET name = COALESCE(?, name),
                    price_cents = COALESCE(?, price_cents),
                    stock = COALESCE(?, stock)
                WHERE id = ?
                """,
                (name, price_cents, stock, product_id),
            )
            if set_threshold:
                self.conn.execute(
                    "UPDATE products SET low_stock_threshold = ? WHERE id = ?",
                    (low_stock_threshold, product_id),
                )
        return self.get_product(product_id)

    def reserve_stock(self, items: list[tuple[str, int]]) -> list[str] | None:
        """Reserva todos os itens ou nenhum.

        Retorna None se rejeitada; senão, os produtos que cruzaram para estoque baixo.
        """
        with self.conn:
            for product_id, quantity in items:
                updated = self.conn.execute(
                    "UPDATE products SET stock = stock - ? WHERE id = ? AND stock >= ?",
                    (quantity, product_id, quantity),
                )
                if updated.rowcount == 0:
                    self.conn.rollback()
                    return None
        crossed: list[str] = []
        for product_id in dict.fromkeys(product_id for product_id, _ in items):
            if self.refresh_low_stock(product_id):
                crossed.append(product_id)
        return crossed

    def mark_processed(self, event_id: str) -> bool:
        """Retorna False se o evento já foi processado."""
        with self.conn:
            inserted = self.conn.execute(
                "INSERT OR IGNORE INTO processed_events (event_id) VALUES (?)", (event_id,)
            )
        return inserted.rowcount == 1
