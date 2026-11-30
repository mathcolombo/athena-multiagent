# ORD-FEAT-01: Cancelamento de pedidos

Regra: RN-08

Nova regra (a aprovar no G3): **RN-08** — Só pedidos `PENDING` ou `CONFIRMED` podem ser cancelados, mediante motivo obrigatório (1 a 200 caracteres sem contar espaços nas pontas). O pedido passa a `CANCELLED`, guarda o motivo e publica `order.cancelled`. `CANCELLED` é estado final: eventos tardios do estoque (`stock.reserved`/`stock.rejected`) não alteram o pedido nem publicam `order.confirmed`/`order.rejected`.

## História
Como atendente de suporte, quero cancelar um pedido pendente ou confirmado informando o motivo, pela API e pela tela, para atender clientes que desistem da compra e permitir que outros sistemas reajam ao cancelamento.

## Critérios de aceitação

Cenário: Cancelar pedido pendente
  Dado um pedido `PENDING`
  Quando faço `POST /orders/{id}/cancel` com motivo válido
  Então responde 200, o pedido fica `CANCELLED` com o motivo guardado
  E é publicado `order.cancelled` com `previous_status` `PENDING`

Cenário: Cancelar pedido confirmado
  Dado um pedido `CONFIRMED`
  Quando faço `POST /orders/{id}/cancel` com motivo válido
  Então responde 200, o pedido fica `CANCELLED` com o motivo guardado
  E é publicado `order.cancelled` com `previous_status` `CONFIRMED`

Cenário: Evento carrega dados do pedido e correlação
  Dado um pedido com itens e total
  Quando ele é cancelado
  Então `order.cancelled` contém `order_id`, `customer_id`, `items`, `total_cents`, `reason` e `previous_status`
  E propaga o `correlation_id` do pedido

Cenário: Motivo com espaços nas pontas é normalizado
  Dado um pedido cancelável
  Quando envio o motivo "  cliente desistiu  "
  Então o motivo guardado e publicado é "cliente desistiu"

Cenário: Pedido inexistente
  Dado um identificador sem pedido
  Quando tento cancelá-lo
  Então responde 404 e nenhum evento é publicado

Cenário: Pedido rejeitado não pode ser cancelado
  Dado um pedido `REJECTED`
  Quando tento cancelá-lo
  Então responde 409, o status não muda e nenhum evento é publicado

Cenário: Cancelar duas vezes
  Dado um pedido já cancelado por uma primeira chamada
  Quando tento cancelá-lo de novo
  Então responde 409, o motivo original é mantido e nenhum segundo `order.cancelled` é publicado

Cenário: Motivo ausente ou vazio
  Dado um pedido cancelável
  Quando envio o corpo sem motivo, com motivo vazio ou só com espaços
  Então responde 422, o pedido mantém o status e nenhum evento é publicado

Cenário: Motivo acima de 200 caracteres
  Dado um pedido cancelável
  Quando envio motivo com 201 caracteres (após remover espaços das pontas)
  Então responde 422, o pedido mantém o status e nenhum evento é publicado
  E um motivo com exatamente 200 caracteres é aceito

Cenário: Estoque responde depois do cancelamento
  Dado um pedido `PENDING` cancelado antes da resposta do estoque
  Quando chega `stock.reserved` ou `stock.rejected` para o pedido
  Então o pedido continua `CANCELLED`
  E não são publicados `order.confirmed` nem `order.rejected`

Cenário: Consulta mostra status e motivo
  Dado um pedido cancelado
  Quando consulto `GET /orders/{id}` e `GET /orders`
  Então o status é `CANCELLED` e o motivo do cancelamento é exibido

Cenário: Botão Cancelar na tela por status
  Dado a lista do painel Pedidos
  Quando renderizada
  Então pedidos `PENDING` e `CONFIRMED` mostram o botão "Cancelar" (classe `ghost`, à direita)
  E pedidos `REJECTED` e `CANCELLED` não mostram

Cenário: Cancelar pela tela
  Dado um pedido `PENDING` ou `CONFIRMED` na lista
  Quando clico em "Cancelar" e informo o motivo na caixa "Motivo do cancelamento do pedido <id curto>"
  Então a tela chama a API, mostra "Pedido cancelado." no aviso e atualiza a lista, com `CANCELLED` em vermelho e o motivo ao passar o mouse

Cenário: Desistir do cancelamento na tela
  Dado a caixa de motivo aberta
  Quando cancelo a caixa ou deixo o motivo vazio
  Então nenhuma chamada à API é feita

Cenário: Erro da API na tela
  Dado que a API responde 409 ou 422 ao cancelar
  Quando a tela recebe o erro
  Então a mensagem retornada aparece no aviso

Cenário: Catálogo não consome o evento
  Dado que `order.cancelled` é publicado
  Quando o catálogo está em execução
  Então o estoque dos produtos não muda (devolução fica fora do escopo)

## Eventos
| Tipo | Campos | Novo ou alterado |
|---|---|---|
| `order.cancelled` | `order_id: str`, `customer_id: str`, `items: list[LineItem]`, `total_cents: int`, `reason: str`, `previous_status: "PENDING" \| "CONFIRMED"` | Novo |

## Questões em aberto
- O corpo do cancelamento usa o campo `reason`? Rota proposta: `POST /orders/{id}/cancel`, resposta 200 com o pedido. A confirmar com o tech lead.
- Nome do campo do motivo na consulta do pedido: proposto `cancel_reason`, distinto do motivo de rejeição existente. A confirmar.
- Estoque já reservado de pedido `CONFIRMED` cancelado não volta ao catálogo nesta demanda (fora do escopo); a confirmação de que isso é aceitável para o negócio fica com o PO.
- Pedido `PENDING` cancelado cujo `stock.reserved` chega depois: o estoque fica baixado sem pedido ativo (consequência da mesma limitação; a demanda futura deve tratá-lo).

## Tasks

### T1: Contrato do evento `order.cancelled`
Cenários: Evento carrega dados do pedido e correlação
Arquivos: `libs/events/skynet_events/contracts.py`, `libs/events/skynet_events/__init__.py`, `libs/events/tests/`
Pronto quando: `OrderCancelled` (`EVENT_TYPE = "order.cancelled"`) existe, exportada em `__init__.py`, com `previous_status` restrito a `PENDING`/`CONFIRMED`, e o teste de contrato (serialização e rejeição de status inválido) passa.

### T2: Cancelamento de pedido na API de pedidos
Cenários: Cancelar pedido pendente; Cancelar pedido confirmado; Evento carrega dados do pedido e correlação; Motivo com espaços nas pontas é normalizado; Pedido inexistente; Pedido rejeitado não pode ser cancelado; Cancelar duas vezes; Motivo ausente ou vazio; Motivo acima de 200 caracteres; Consulta mostra status e motivo
Arquivos: `services/orders/orders_service/app.py`, `services/orders/orders_service/db.py`, `services/orders/tests/test_orders.py`
Pronto quando: a rota de cancelamento aplica 200/404/409/422, grava `CANCELLED` e o motivo de forma atômica, publica `order.cancelled` uma única vez com `correlation_id`, `GET /orders` e `GET /orders/{id}` mostram status e motivo, e `pytest services/orders/tests` passa.

### T3: Saga ignora respostas do estoque em pedido cancelado
Cenários: Estoque responde depois do cancelamento; Catálogo não consome o evento
Arquivos: `services/orders/orders_service/app.py`, `services/orders/orders_service/db.py`, `services/orders/tests/test_orders.py`
Pronto quando: `stock.reserved`/`stock.rejected` em pedido `CANCELLED` mantêm o status, não publicam eventos e continuam idempotentes (`mark_processed`); o catálogo permanece sem consumidor de `order.cancelled`; `bash scripts/ci.sh orders` passa.

### T4: Botão e fluxo de cancelamento na tela
Cenários: Botão Cancelar na tela por status; Cancelar pela tela; Desistir do cancelamento na tela; Erro da API na tela
Arquivos: `web/public/app.js`, `web/public/lib.js`, `web/tests/lib.test.js`
Pronto quando: a lista exibe "Cancelar" (classe `ghost`) só para `PENDING`/`CONFIRMED`; o prompt "Motivo do cancelamento do pedido <id curto>" chama a API via `api()` em `/api/orders/`; mostra "Pedido cancelado." e recarrega a lista; erros aparecem no aviso; `CANCELLED` usa `status-CANCELLED` com o motivo no tooltip; DOM montado sem `innerHTML` com dados da API; `styles.css` inalterado; `node --test "web/tests/*.test.js"` passa.
