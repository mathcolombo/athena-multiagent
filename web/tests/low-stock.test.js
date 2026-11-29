import assert from "node:assert/strict";
import { test } from "node:test";

import {
  LOW_STOCK_TOAST_MS,
  MAX_LOW_STOCK_TOASTS,
  limitToasts,
  lowStockMessage,
  lowStockState,
  newlyLowProducts,
  parseThreshold,
} from "../public/lib.js";

const product = (id, over = {}) => ({
  id,
  name: `Produto ${id}`,
  stock: 10,
  low_stock_threshold: 5,
  low_stock: false,
  ...over,
});

// Cenário: Toast ao passar a ficar baixo na sessão
test("newlyLowProducts detecta produto que passou de normal para baixo", () => {
  const previous = lowStockState([product("a"), product("b")]);
  const next = [product("a", { stock: 4, low_stock: true }), product("b")];

  const result = newlyLowProducts(previous, next);

  assert.deepEqual(result.map(p => p.id), ["a"]);
});

test("newlyLowProducts avisa produto novo na lista que já chega baixo após a primeira carga", () => {
  const previous = lowStockState([product("a")]);
  const next = [product("a"), product("n", { stock: 1, low_stock: true })];

  assert.deepEqual(newlyLowProducts(previous, next).map(p => p.id), ["n"]);
});

test("newlyLowProducts avisa de novo após reposição e nova queda", () => {
  let state = lowStockState([product("a", { stock: 4, low_stock: true })]);
  assert.deepEqual(newlyLowProducts(state, [product("a", { stock: 4, low_stock: true })]), []);

  const replenished = [product("a", { stock: 8 })];
  assert.deepEqual(newlyLowProducts(state, replenished), []);
  state = lowStockState(replenished);

  const dropped = [product("a", { stock: 2, low_stock: true })];
  assert.equal(newlyLowProducts(state, dropped).length, 1);
});

test("newlyLowProducts não avisa enquanto o produto continua baixo", () => {
  const previous = lowStockState([product("a", { stock: 4, low_stock: true })]);
  const next = [product("a", { stock: 2, low_stock: true })];

  assert.deepEqual(newlyLowProducts(previous, next), []);
});

test("newlyLowProducts ignora produtos normais ou sem limite", () => {
  const previous = lowStockState([product("a")]);
  const next = [product("a", { stock: 5 }), product("b", { low_stock_threshold: null })];

  assert.deepEqual(newlyLowProducts(previous, next), []);
});

test("lowStockMessage segue o texto da interface", () => {
  const p = product("a", { name: "Teclado", stock: 4, low_stock_threshold: 5, low_stock: true });

  assert.equal(lowStockMessage(p), "Estoque baixo: Teclado — 4 un. (limite 5)");
});

test("toast dura 5 segundos", () => {
  assert.equal(LOW_STOCK_TOAST_MS, 5000);
});

// Cenário: Produto já baixo ao abrir a página não gera toast
test("primeira carga sem referência anterior não gera toasts", () => {
  const products = [product("a", { stock: 1, low_stock: true }), product("b", { stock: 0, low_stock: true })];

  assert.deepEqual(newlyLowProducts(null, products), []);
  assert.deepEqual(newlyLowProducts(undefined, products), []);
});

test("produto já baixo na primeira carga não avisa nas atualizações seguintes", () => {
  const initial = [product("a", { stock: 1, low_stock: true })];
  const state = lowStockState(initial);

  assert.deepEqual(newlyLowProducts(state, initial), []);
});

test("lowStockState mapeia id para booleano de estoque baixo", () => {
  const state = lowStockState([product("a", { low_stock: true }), product("b", { low_stock: undefined })]);

  assert.equal(state.get("a"), true);
  assert.equal(state.get("b"), false);
  assert.equal(state.has("zzz"), false);
});

// Cenário: Toasts empilhados limitados a três
test("limitToasts mantém no máximo três e descarta os mais antigos", () => {
  const result = limitToasts(["t1", "t2", "t3", "t4"]);

  assert.equal(MAX_LOW_STOCK_TOASTS, 3);
  assert.deepEqual(result, ["t2", "t3", "t4"]);
});

test("limitToasts não altera lista dentro do limite e respeita max informado", () => {
  assert.deepEqual(limitToasts(["t1", "t2"]), ["t1", "t2"]);
  assert.deepEqual(limitToasts([]), []);
  assert.deepEqual(limitToasts(["t1", "t2", "t3"], 2), ["t2", "t3"]);
});

test("limitToasts não modifica o array original", () => {
  const items = ["t1", "t2", "t3", "t4"];
  limitToasts(items);

  assert.equal(items.length, 4);
});

// Cenário: Configurar e remover limite pela tela
test("parseThreshold vazio ou só espaços significa remover o limite", () => {
  assert.equal(parseThreshold(""), null);
  assert.equal(parseThreshold("   "), null);
  assert.equal(parseThreshold(null), null);
  assert.equal(parseThreshold(undefined), null);
});

test("parseThreshold aceita inteiros não negativos, inclusive zero", () => {
  assert.equal(parseThreshold("5"), 5);
  assert.equal(parseThreshold(" 12 "), 12);
  assert.equal(parseThreshold("0"), 0);
});

test("parseThreshold rejeita negativo, decimal e texto", () => {
  assert.ok(Number.isNaN(parseThreshold("-1")));
  assert.ok(Number.isNaN(parseThreshold("2.5")));
  assert.ok(Number.isNaN(parseThreshold("abc")));
});
