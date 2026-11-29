# CAT-FEAT-01: Aviso de estoque baixo no catálogo

Regra: RN-07

Regra nova (RN-07, a aprovar no G3): cada produto pode ter um limite de estoque baixo opcional (inteiro ≥ 0). O produto está com estoque baixo quando tem limite e estoque < limite (igual ao limite não é baixo). O catálogo publica `stock.low` uma vez a cada cruzamento para baixo, qualquer que seja a origem da queda (alteração manual, reserva de pedido ou configuração de um limite acima do estoque atual). Enquanto o produto permanecer baixo, não há novo aviso; ao voltar a estoque ≥ limite (ou sem limite), o produto volta ao normal e um novo cruzamento avisa de novo. Produto sem limite nunca avisa.

## História
Como equipe de compras e operador da loja, quero que o catálogo avise quando o estoque de um produto cair abaixo de um limite configurado, para reagir antes que o produto zere.

## Critérios de aceitação

Cenário: Cadastrar produto com limite
  Dado que informo nome, preço, estoque 10 e limite 5
  Quando cadastro o produto
  Então a consulta do produto retorna `low_stock_threshold` 5 e `low_stock` falso
  E nenhum `stock.low` é publicado

Cenário: Cadastrar produto sem limite
  Dado que não informo limite
  Quando cadastro o produto
  Então `low_stock_threshold` é nulo e `low_stock` é falso

Cenário: Cadastrar produto já abaixo do limite
  Dado estoque 2 e limite 5 no cadastro
  Quando cadastro o produto
  Então `low_stock` é verdadeiro e um `stock.low` é publicado com estoque 2 e limite 5

Cenário: Alteração manual cruza o limite para baixo
  Dado um produto com estoque 10 e limite 5
  Quando altero o estoque para 4
  Então um `stock.low` é publicado com product_id, nome, estoque 4 e limite 5
  E a consulta informa `low_stock` verdadeiro

Cenário: Estoque igual ao limite não é baixo
  Dado um produto com estoque 10 e limite 5
  Quando altero o estoque para 5
  Então nenhum `stock.low` é publicado e `low_stock` é falso

Cenário: Reserva de pedido cruza o limite para baixo
  Dado um produto com estoque 10 e limite 5
  Quando chega `order.created` que reserva 6 unidades
  Então `stock.reserved` é publicado
  E um `stock.low` é publicado com estoque 4 e limite 5, com o mesmo `correlation_id` do pedido

Cenário: Reserva rejeitada não avisa
  Dado um produto com estoque 3 e limite 5, normal ou já baixo
  Quando chega `order.created` com quantidade acima do estoque
  Então `stock.rejected` é publicado, o estoque não muda e nenhum `stock.low` é publicado

Cenário: Sem repetição enquanto continua baixo
  Dado um produto já em estoque baixo (estoque 4, limite 5)
  Quando o estoque cai para 2 por alteração manual ou reserva
  Então nenhum novo `stock.low` é publicado

Cenário: Reposição e novo cruzamento voltam a avisar
  Dado um produto em estoque baixo (estoque 4, limite 5)
  Quando o estoque é reposto para 5 ou mais e depois cai abaixo de 5
  Então `low_stock` volta a falso na reposição
  E um novo `stock.low` é publicado na nova queda

Cenário: Limite maior que o estoque atual gera aviso
  Dado um produto com estoque 3 e sem limite
  Quando configuro o limite 5
  Então `low_stock` é verdadeiro e um `stock.low` é publicado com estoque 3 e limite 5

Cenário: Alterar limite sem mudar a situação
  Dado um produto em estoque baixo (estoque 3, limite 5)
  Quando altero o limite para 8
  Então nenhum novo `stock.low` é publicado

Cenário: Alterar limite para baixo do estoque
  Dado um produto em estoque baixo (estoque 3, limite 5)
  Quando altero o limite para 2
  Então `low_stock` é falso e nenhum `stock.low` é publicado

Cenário: Remover o limite
  Dado um produto com limite 5 em estoque baixo
  Quando envio `low_stock_threshold` nulo
  Então o limite é removido, `low_stock` é falso e nenhum `stock.low` é publicado
  E novas quedas de estoque nunca avisam

Cenário: Limite inválido é rejeitado
  Dado um limite negativo ou não inteiro, no cadastro ou na alteração
  Quando envio a requisição
  Então a API responde 422 e nada muda

Cenário: Alterar outros campos preserva o limite
  Dado um produto com limite 5
  Quando altero só o preço (PATCH sem `low_stock_threshold`)
  Então o limite continua 5

Cenário: Reentrega do mesmo order.created não duplica o aviso
  Dado um `order.created` que fez o produto cruzar o limite
  Quando o mesmo evento é reentregue
  Então nenhum novo `stock.low` nem nova reserva ocorre

Cenário: Consulta informa limite e situação
  Dado produtos com e sem limite, baixos e normais
  Quando consulto `GET /products` e `GET /products/{id}`
  Então cada produto traz `low_stock_threshold` (inteiro ou nulo) e `low_stock` (booleano)

Cenário: Toast ao passar a ficar baixo na sessão
  Dado a tela aberta e um produto normal
  Quando o estoque ou o limite é alterado pela tela, ou a atualização periódica detecta que o produto passou a baixo
  Então aparece um toast no canto superior direito com "Estoque baixo: <nome> — <estoque> un. (limite <limite>)"
  E o toast tem `role="status"`, `aria-live="polite"`, botão "×" e some após 5 segundos

Cenário: Produto já baixo ao abrir a página não gera toast
  Dado um produto em estoque baixo antes de a página abrir
  Quando a página carrega e atualiza a lista
  Então nenhum toast aparece e o estoque dele aparece na cor `--warn`

Cenário: Toasts empilhados limitados a três
  Dado quatro produtos que passam a baixo quase ao mesmo tempo
  Quando os toasts são exibidos
  Então no máximo 3 ficam visíveis, empilhados de cima para baixo, e o mais antigo sai primeiro

Cenário: Configurar e remover limite pela tela
  Dado a lista do catálogo
  Quando clico em "Limite" e informo um número, ou deixo vazio
  Então o limite é salvo ou removido via PATCH; entrada inválida mostra erro no aviso existente
  E o formulário de cadastro tem o campo opcional "Limite"

## Eventos
| Tipo | Campos | Novo ou alterado |
|---|---|---|
| `stock.low` | `product_id: str`, `product_name: str`, `stock: int` (≥ 0), `threshold: int` (≥ 0) | Novo (VERSION 1; publicado pelo catálogo) |

Os eventos existentes não mudam. Nome dos campos novos na API: `low_stock_threshold` (int ou nulo) e `low_stock` (bool).

## Questões em aberto
- Limite 0: estoque < 0 nunca ocorre, então o produto nunca fica baixo. Está correto, ou o limite deveria ser ≥ 1?
- Produtos existentes: assumo que ficam sem limite (nulo) na migração do SQLite. Confirmar.
- Se a publicação de `stock.low` falhar depois de gravar o estoque, o aviso se perde, pois o flag de "já avisado" já foi gravado. Aceita-se isso por ora (sem outbox)?
- O toast na "atualização periódica" exige que a tela faça polling de `GET /products`. Definir o intervalo (sugestão: 10 s).
- O nome do produto em `stock.low` usa o nome atual. Confirmar.

## Tasks

### T1: Contrato do evento `stock.low`
Cenários: (contrato; exercitado pelos cenários de aviso nas tasks seguintes)
Arquivos: `libs/events/skynet_events/contracts.py`, `libs/events/skynet_events/__init__.py`, `libs/events/tests/`
Pronto quando: `StockLow` existe com `EVENT_TYPE = "stock.low"`, é exportada, faz round-trip por `new_event`/`decode` num teste, e `pytest libs/events/tests` passa.

### T2: Limite por produto e consulta com `low_stock`
Cenários: Cadastrar produto com limite; Cadastrar produto sem limite; Limite inválido é rejeitado; Alterar outros campos preserva o limite; Remover o limite (sem aviso); Consulta informa limite e situação
Arquivos: `services/catalog/catalog_service/db.py`, `services/catalog/catalog_service/app.py`, `services/catalog/tests/test_catalog.py`
Pronto quando: coluna `low_stock_threshold` (nula) e flag persistido de estado baixo, com migração das bases existentes. POST e PATCH aceitam o limite (PATCH distingue ausente de nulo via `model_fields_set`). GET retorna `low_stock_threshold` e `low_stock`. Testes passam com `pytest services/catalog/tests --cov=catalog_service`.

### T3: Aviso `stock.low` em alteração manual e configuração de limite
Cenários: Cadastrar produto já abaixo do limite; Alteração manual cruza o limite para baixo; Estoque igual ao limite não é baixo; Sem repetição enquanto continua baixo; Reposição e novo cruzamento voltam a avisar; Limite maior que o estoque atual gera aviso; Alterar limite sem mudar a situação; Alterar limite para baixo do estoque
Arquivos: `services/catalog/catalog_service/db.py`, `services/catalog/catalog_service/app.py`, `services/catalog/tests/test_catalog.py`
Pronto quando: uma função única de transição (normal→baixo) decide o aviso e atualiza o flag, e POST e PATCH publicam `StockLow` só no cruzamento. Testes passam com `bash scripts/ci.sh catalog`.

### T4: Aviso `stock.low` na reserva de pedido
Cenários: Reserva de pedido cruza o limite para baixo; Reserva rejeitada não avisa; Reentrega do mesmo order.created não duplica o aviso; Sem repetição enquanto continua baixo
Arquivos: `services/catalog/catalog_service/db.py`, `services/catalog/catalog_service/app.py`, `services/catalog/tests/test_catalog.py`
Pronto quando: `on_order_created` publica `stock.reserved` e um `stock.low` por produto que cruzou, com `correlation_id` do evento de origem. Nada é publicado na rejeição, e a reentrega via `InMemoryBus.deliver` não duplica. `bash scripts/ci.sh catalog` passa.

### T5: Front: limite, destaque e toast de estoque baixo
Cenários: Toast ao passar a ficar baixo na sessão; Produto já baixo ao abrir a página não gera toast; Toasts empilhados limitados a três; Configurar e remover limite pela tela
Arquivos: `web/public/lib.js`, `web/public/app.js`, `web/public/index.html`, `web/public/styles.css`, `web/tests/lib.test.js`
Pronto quando: seguindo a seção Interface, há botão "Limite", campo "Limite" no cadastro, estoque baixo em `--warn` e toast (`role="status"`, `aria-live="polite"`, 5 s, "×", máx. 3). A tela só avisa nas transições normal→baixo na sessão, com polling da lista. A lógica pura (detecção de novos baixos, texto, parse do limite vazio = remover) fica em `lib.js` e é testada. `node --test "web/tests/*.test.js"` passa e o DOM é montado sem `innerHTML` com dados da API.
