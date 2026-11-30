// Funções puras do front, sem acesso ao DOM, para serem testadas com `node --test`.

export const CART_OPEN = "OPEN";

export function formatMoney(cents) {
  return (cents / 100).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
}

/** Aceita "150", "150,5", "1.234,56" e "150.50"; retorna NaN para texto inválido. */
export function parseMoneyToCents(text) {
  const raw = String(text).trim().replace(/^R\$\s*/, "");
  if (!/^\d{1,3}(\.\d{3})*(,\d{1,2})?$|^\d+([.,]\d{1,2})?$/.test(raw)) return NaN;
  const normalized = raw.includes(",") ? raw.replace(/\./g, "").replace(",", ".") : raw;
  return Math.round(Number(normalized) * 100);
}

export function parseQuantity(text) {
  const value = Number(String(text).trim());
  return Number.isInteger(value) && value >= 0 ? value : NaN;
}

/** Limite de estoque baixo: vazio = remover (null); inteiro >= 0; NaN se inválido. */
export function parseThreshold(text) {
  const raw = String(text ?? "").trim();
  return raw === "" ? null : parseQuantity(raw);
}

export const MAX_LOW_STOCK_TOASTS = 3;
export const LOW_STOCK_TOAST_MS = 5000;

/** Mapa id -> estoque baixo, usado como referência para detectar transições. */
export function lowStockState(products) {
  return new Map(products.map(p => [p.id, Boolean(p.low_stock)]));
}

/**
 * Produtos que passaram de normal para baixo desde `previous`.
 * Sem referência anterior (primeira carga) não há avisos.
 */
export function newlyLowProducts(previous, products) {
  if (!previous) return [];
  return products.filter(p => p.low_stock && previous.get(p.id) !== true);
}

export function lowStockMessage(product) {
  return `Estoque baixo: ${product.name} — ${product.stock} un. (limite ${product.low_stock_threshold})`;
}

/** Mantém apenas os `max` itens mais recentes (os mais antigos saem primeiro). */
export function limitToasts(items, max = MAX_LOW_STOCK_TOASTS) {
  return items.slice(Math.max(0, items.length - max));
}

export function shortId(id) {
  return String(id).slice(0, 8);
}

export function orderStatusClass(status) {
  return `status-${status}`;
}

export function canCancelOrder(status) {
  return status === "PENDING" || status === "CONFIRMED";
}

export function cancelPrompt(orderId) {
  return `Motivo do cancelamento do pedido ${shortId(orderId)}`;
}

/** Motivo exibido no tooltip da linha: cancelamento ou rejeição. */
export function orderReason(order) {
  return order.cancel_reason || order.rejection_reason || "";
}

export function nextQuantity(cart, productId) {
  const current = cart.items.find(item => item.product_id === productId)?.quantity ?? 0;
  return current + 1;
}

export function errorMessage(status, data) {
  if (data?.detail === undefined) return `HTTP ${status}`;
  return typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
}

export function requestInit(method = "GET", body) {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  };
}
