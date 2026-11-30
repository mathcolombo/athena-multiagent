# Relatório de deploy em homologação

**Versão:** ae3c5d1 — Merge pull request #18 from mathcolombo/fix/homologacao-resume-deploy

## Resultados
1. `bash scripts/deploy_homolog.sh up`: sucesso. Imagens de catalog, cart, orders e web construídas (com cache) e contêineres (rabbitmq, catalog, cart, orders, web) iniciados.
2. `python scripts/healthcheck.py`: sucesso.
   - saúde catalog (8001), cart (8002) e orders (8003): OK
   - front (8080): OK
   - evento `product.created`: OK
   - saga de pedido confirmada: OK

## Anomalias
Nenhuma. Como não houve falha, não examinei `ps` nem logs dos serviços.

## Recomendação ao aprovador
Todas as verificações passaram. Recomendo aprovar o G7. A decisão de promover a produção é humana.

STATUS: OK
