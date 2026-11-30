# Relatório de deploy em homologação

Data: 2026-11-30

## Versão
`c4c875b Merge pull request #20 from mathcolombo/pilot/20261130T214136-ord-feat-01`

## Resultado dos passos

1. `bash scripts/deploy_homolog.sh up`: **sucesso**.
   - As imagens catalog, cart, orders e web foram construídas.
   - Os contêineres catalog, cart, orders e web foram recriados e iniciados.
   - O rabbitmq já estava em execução e foi mantido.
2. `python scripts/healthcheck.py`: **sucesso**. Todas as verificações passaram.
   - Saúde de catalog (8001), cart (8002) e orders (8003): OK.
   - Front (8080): OK.
   - Evento `product.created`: OK.
   - Saga de pedido confirmada: OK.
3. Não foi preciso examinar `ps` nem os logs, porque nenhum passo falhou.

## Anomalias nos logs
Nenhuma observada. Os logs dos serviços não foram inspecionados porque o healthcheck passou.

## Recomendação ao aprovador
O deploy em homologação está saudável e a saga ponta a ponta funcionou. Recomendo aprovar no gate G7. A virada para produção continua sendo decisão humana.

STATUS: OK
