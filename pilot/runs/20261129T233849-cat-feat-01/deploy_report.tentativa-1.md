# Relatório de deploy em homologação

**Versão:** `3413ba6` Merge pull request #17 from mathcolombo/pilot/20261129T233849-cat-feat-01

## Resultado dos passos

1. `bash scripts/deploy_homolog.sh up`: **FALHA** (exit 1).
   - As imagens de catalog, cart, orders e web foram construídas sem erro.
   - Os contêineres dos serviços foram recriados.
   - O rabbitmq foi iniciado, mas o compose o marcou como *unhealthy*: `dependency failed to start: container skynet-homolog-rabbitmq-1 is unhealthy`.
   - Por isso os serviços que dependem dele não subiram.
2. `python scripts/healthcheck.py`: **FALHA** (`http://localhost:8001 indisponível`).
3. `docker compose -p skynet-homolog ps`: só o `rabbitmq-1` aparece, com status "Up 2 minutes". Catalog, cart, orders e web não estão em execução.

## Anomalias nos logs (rabbitmq, últimas 100 linhas)

- A inicialização do RabbitMQ termina normalmente. O log mostra "Server startup complete; 4 plugins started" e o listener TCP em 5672, em cerca de 4,6 s.
- Há dois avisos sem relação direta com a falha: reconstrução dos índices do message store persistente e uso de feature deprecada (`management_metrics_collection`).
- O log mostra "Will seed default virtual host and user" e "Created user 'guest'", ou seja, o broker iniciou com dados vazios. A imagem do contêiner tem 2 semanas.
- Não há erro nos logs. A causa provável é o healthcheck do compose para o rabbitmq, que pode ter expirado ou estar mal configurado durante o boot. Não consegui confirmar isso, porque não inspecionei o `docker-compose.yml` nem o resultado do healthcheck.

## Recomendação ao aprovador

**Não promover.** A homologação não está saudável e nenhum serviço de aplicação está no ar. Antes de nova tentativa, a equipe deve:
- Revisar o healthcheck do rabbitmq no compose (intervalo, tentativas e `start_period`).
- Rodar `deploy_homolog.sh up` de novo, já que o broker está de pé.
- Se a falha persistir, verificar se o ambiente é podman com docker-compose, como indica o aviso do compose provider.

Não alterei código nem toquei em produção.

STATUS: FALHA
