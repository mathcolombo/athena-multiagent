import assert from "node:assert/strict";
import { test } from "node:test";

import {
  canCancelOrder,
  cancelPrompt,
  errorMessage,
  orderReason,
  orderStatusClass,
  requestInit,
  shortId,
} from "../public/lib.js";

test("Cenário 'Botão Cancelar na tela por status': só PENDING e CONFIRMED são canceláveis", () => {
  assert.equal(canCancelOrder("PENDING"), true);
  assert.equal(canCancelOrder("CONFIRMED"), true);
  assert.equal(canCancelOrder("REJECTED"), false);
  assert.equal(canCancelOrder("CANCELLED"), false);
  assert.equal(canCancelOrder(undefined), false);
});

test("Cenário 'Botão Cancelar na tela por status': CANCELLED usa a classe status-CANCELLED", () => {
  assert.equal(orderStatusClass("CANCELLED"), "status-CANCELLED");
  assert.equal(orderStatusClass("PENDING"), "status-PENDING");
});

test("Cenário 'Cancelar pela tela': prompt usa o id curto do pedido", () => {
  const id = "0123456789abcdef-uuid";
  assert.equal(cancelPrompt(id), "Motivo do cancelamento do pedido 01234567");
  assert.equal(cancelPrompt(id), `Motivo do cancelamento do pedido ${shortId(id)}`);
});

test("Cenário 'Cancelar pela tela': tooltip mostra o motivo do cancelamento", () => {
  assert.equal(orderReason({ status: "CANCELLED", cancel_reason: "cliente desistiu" }), "cliente desistiu");
});

test("Cenário 'Cancelar pela tela': tooltip preserva motivo de rejeição e fica vazio sem motivo", () => {
  assert.equal(orderReason({ status: "REJECTED", rejection_reason: "sem estoque" }), "sem estoque");
  assert.equal(orderReason({ status: "CONFIRMED" }), "");
  assert.equal(orderReason({ status: "CANCELLED", cancel_reason: null, rejection_reason: null }), "");
});

test("Cenário 'Cancelar pela tela': a requisição de cancelamento é um POST JSON com o motivo", () => {
  const init = requestInit("POST", { reason: "cliente desistiu" });
  assert.equal(init.method, "POST");
  assert.equal(init.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(init.body), { reason: "cliente desistiu" });
});

test("Cenário 'Erro da API na tela': mensagem de 409 retornada pela API é exibida", () => {
  assert.equal(errorMessage(409, { detail: "Pedido não pode ser cancelado" }), "Pedido não pode ser cancelado");
});

test("Cenário 'Erro da API na tela': detalhe estruturado de 422 vira texto legível", () => {
  const detail = [{ loc: ["body", "reason"], msg: "String should have at least 1 character" }];
  const message = errorMessage(422, { detail });
  assert.ok(message.includes("String should have at least 1 character"));
  assert.equal(message, JSON.stringify(detail));
});

test("Cenário 'Erro da API na tela': sem corpo, usa o status HTTP", () => {
  assert.equal(errorMessage(409, null), "HTTP 409");
});
