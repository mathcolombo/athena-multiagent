# Regras de negócio

| ID | Regra |
|---|---|
| RN-01 | Todo preço é não negativo e expresso em centavos. |
| RN-02 | Alterações de preço devem chegar ao carrinho, que sempre usa o preço vigente até o checkout. |
| RN-03 | A reserva de estoque é tudo ou nada para os itens do pedido. |
| RN-04 | Um pedido só é confirmado depois da reserva de estoque. |
| RN-05 | Cada checkout gera exatamente um pedido. |
| RN-06 | Carrinho finalizado não aceita alterações. |
| RN-07 | O produto pode ter limite de estoque baixo opcional (inteiro ≥ 0); com limite e estoque menor que ele, o produto está com estoque baixo. O catálogo publica `stock.low` uma vez a cada cruzamento para baixo, de qualquer origem, e só volta a avisar depois que o estoque voltar ao limite ou acima. Sem limite, nunca avisa. |
| RN-08 | Só pedidos `PENDING` ou `CONFIRMED` podem ser cancelados, com motivo obrigatório de 1 a 200 caracteres (sem contar espaços nas pontas). O pedido passa a `CANCELLED`, guarda o motivo e publica `order.cancelled`. `CANCELLED` é final: `stock.reserved` ou `stock.rejected` tardios não alteram o pedido nem publicam `order.confirmed`/`order.rejected`. |
