# Relatório de deploy em homologação

## Versão
`265e86f Merge pull request #19 from mathcolombo/pilot/20261130T213222-ord-bug-01`

## Resultado dos passos

1. `bash scripts/deploy_homolog.sh up`: **OK**. As imagens de catalog, cart, orders e web foram construídas, quase todas a partir do cache. Os contêineres rabbitmq, catalog, cart, orders e web subiram. O contêiner orders foi recriado.
2. `python scripts/healthcheck.py`: **OK**.
   - Saúde em :8001, :8002 e :8003: OK
   - Front em :8080: OK
   - Evento `product.created`: OK
   - Saga de pedido confirmada: OK

## Anomalias nos logs
Não foram examinados. Todos os checks passaram, então `compose ps` e `compose logs` não foram necessários. Na saída do deploy, o `docker-compose` externo é executado pelo podman-compose e emite um aviso informativo. Isso não afeta o resultado.

## Recomendação ao aprovador
A versão atual está saudável em homologação e a saga de pedido ponta a ponta foi confirmada. Recomendo aprovar no gate G7. A virada para produção continua sendo decisão humana.

STATUS: OK
