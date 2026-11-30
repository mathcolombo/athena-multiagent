# Skynet Tech: piloto de desenvolvimento guiado por agentes

Monorepo do piloto instrumentado do trabalho "Desenvolvimento de Software Guiado por Agentes de IA" (UniSales). Ele tem duas partes:

- **O sistema da Skynet Tech:** um e-commerce orientado a eventos (catálogo, carrinho e pedidos, mais um front), que é o "projeto do cliente".
- **O orquestrador:** um supervisor que conduz cada demanda pelo processo desenhado no trabalho. Agentes de IA executam as atividades, humanos decidem nos gates G3, G5 e G7, guarda-corpos limitam o que cada agente pode fazer, e tudo é registrado em trace.

O processo completo, com as métricas e a taxonomia de falhas, está no [protocolo do piloto](docs/piloto/protocolo.md).

## Estrutura

| Caminho | Conteúdo |
|---|---|
| `services/` | Serviços `catalog`, `cart` e `orders` (FastAPI e SQLite), integrados por eventos no RabbitMQ |
| `libs/events/` | Contratos de eventos e barramentos (RabbitMQ e memória) |
| `web/` | Front em JavaScript puro, em http://localhost:8080 |
| `orchestrator/` | Supervisor, agentes (Claude Agent SDK), guarda-corpos, gates, tracing e relatório |
| `pilot/` | Traces (`traces/`), relatórios de deploy (`runs/`) e relatório consolidado (`report.md`) |
| `docs/` | Conhecimento do projeto: regras de negócio, glossário, ADRs, templates, backlog e protocolo |
| `AGENTS.md` | Contexto injetado em todos os agentes |
| `scripts/` | CI local (`ci.sh`), homologação (`deploy_homolog.sh`) e health check (`healthcheck.py`) |

## Pré-requisitos

| Item | Para quê | Como conferir |
|---|---|---|
| Python 3.12+ | Serviços, testes e orquestrador | `python3 --version` |
| Node.js 20+ | Testes do front (`node --test`) | `node --version` |
| Docker ou Podman (com `docker compose`) | Homologação | `docker compose version` |
| GitHub CLI autenticado | Ler a issue, abrir PR, acompanhar a CI, comentar o G3 | `gh auth status` |
| Acesso ao Claude | Executar os agentes | ver [Autenticação dos agentes](#autenticação-dos-agentes) |

No **Podman rootless**, ative o socket da API antes de usar o compose:

```bash
systemctl --user start podman.socket
```

## Instalação

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements/orchestrator.txt
```

`requirements/services.txt` traz só o necessário para os serviços, e `requirements/dev.txt` acrescenta as ferramentas de teste.

## Autenticação dos agentes

O orquestrador usa o Claude Agent SDK, que aceita duas formas de acesso:

| Forma | Como configurar | Custo registrado no trace |
|---|---|---|
| **Chave da API** (recomendada para o piloto) | `export ANTHROPIC_API_KEY='sk-ant-...'` no mesmo terminal | Valor efetivamente cobrado pela API |
| **Login do Claude Code** (assinatura) | `claude auth login` | Custo *equivalente* em API, calculado pelos tokens; não é cobrado em dinheiro, consome o limite da assinatura |

Se as duas estiverem disponíveis, a chave da API tem prioridade. Se nenhuma estiver válida, o primeiro agente falha e a execução termina com a categoria `autenticacao`.

## Formas de uso

### 1. Rodar o sistema (sem agentes)

```bash
bash scripts/deploy_homolog.sh up
```

```bash
.venv/bin/python scripts/healthcheck.py
```

**Esperado:** o health check imprime `OK` para a saúde dos três serviços, o front, o evento `product.created` e a saga de pedido confirmada. O front fica em http://localhost:8080, e as APIs em http://localhost:8001/docs (catálogo), 8002 (carrinho) e 8003 (pedidos). Para derrubar:

```bash
bash scripts/deploy_homolog.sh down
```

### 2. Rodar os testes

```bash
.venv/bin/pytest -q
```

```bash
node --test "web/tests/*.test.js"
```

A suíte de um serviço, igual à da CI (com cobertura mínima):

```bash
bash scripts/ci.sh catalog
```

### 3. Executar uma demanda do piloto (oficial)

A entrada é uma **issue do GitHub**, aberta e com os rótulos `piloto`, `fluxo:<catalog|cart|orders>` e `ciclo:<feature|bug|guardrail>`. Crie a issue pelo template "Demanda do piloto", que tem as seções `## Demanda`, `## Interface` (opcional, com as decisões visuais da equipe) e `## Observação` (só para humanos).

```bash
.venv/bin/python -m orchestrator run --issue 4 --operator "Ana (PO)"
```

Rode **no seu terminal**: os gates pedem respostas pelo teclado.

**Esperado:**
- andamento em tempo real no terminal;
- decisão do G3 comentada na issue;
- PR com um commit por task e `Closes #N`;
- CI verde;
- deploy em homologação, com o ambiente no ar depois da virada;
- tag `release/<execução>`;
- trace em `pilot/traces/<execução>.jsonl` e relatório de deploy em `pilot/runs/<execução>/`.

### 4. Ensaiar sem GitHub

```bash
.venv/bin/python -m orchestrator run --issue 4 --platform local --auto-approve
```

Usa a branch local `pilot-local` em vez de PR, roda a CI na máquina e aprova os gates automaticamente (sem `--auto-approve`, você responde os gates). Ensaios ficam em `pilot/traces/rehearsal/`, não comentam na issue e **não entram no relatório**.

### 5. Retomar só o deploy

Se o PR já foi mesclado, mas o deploy ou o G7 falharam por causa do ambiente:

```bash
.venv/bin/python -m orchestrator resume-deploy --run 20261129T233849-cat-feat-01 --operator "Matheus (DevOps)"
```

Refaz deploy, health check e G7 no mesmo trace, sem repetir refinamento e implementação.

### 6. Gerar o relatório

```bash
.venv/bin/python -m orchestrator report
```

Gera `pilot/report.md` e `pilot/report.csv` a partir de `pilot/traces/*.jsonl`, com tempo, custo, intervenções humanas, falhas, bloqueios de guarda-corpo e cobertura por execução.

### Opções

| Opção ou variável | Efeito |
|---|---|
| `--operator "Nome (papel)"` / `PILOT_OPERATOR` | Aprovador sugerido nos gates |
| `--quiet` | Esconde o andamento; mostra só os gates |
| `--keep-worktree` | Mantém o worktree da execução ao terminar |
| `PILOT_MODEL` | Modelo dos agentes (padrão `claude-sonnet-5-5`) |
| `PILOT_BUDGET_MULTIPLIER` | Multiplica o orçamento máximo de cada agente (padrão `1`) |
| `PILOT_SANDBOX=0` | Desliga o sandbox do Bash dos agentes de Código e Testes |
| `COV_FLOOR` | Cobertura mínima exigida pela `scripts/ci.sh` (padrão `55`) |
| `RABBITMQ_CONNECT_TIMEOUT` | Segundos que um serviço espera o RabbitMQ subir (padrão `60`) |

## Exemplo de fluxo padrão (ciclo de funcionalidade)

Demanda: issue #4, "[ORD-FEAT-01] cancelamento de pedido", com os rótulos `piloto`, `fluxo:orders` e `ciclo:feature`.

```bash
.venv/bin/python -m orchestrator run --issue 4 --operator "Ana (PO)"
```

1. **Preparação.** O supervisor lê a issue, cria a branch `pilot/<execução>` num worktree isolado em `.pilot-worktrees/` e mede a cobertura inicial.
2. **Refinamento.** O agente de Requisitos escreve `docs/backlog/ORD-FEAT-01.md`, com história, cenários BDD e 1 a 6 tasks. Se a demanda criar uma regra de negócio, ele também a propõe em `docs/regras-de-negocio.md`.
3. **G3 (humano).** O terminal mostra a história, as tasks e as regras propostas. Você aprova (`a`), reprova com motivo (`r`, que volta para o agente) ou edita à mão (`e`). A decisão vira comentário na issue.
4. **Tasks.** Para cada task: o agente de Código implementa, o de Testes cobre os cenários, o supervisor verifica (testes com asserção, suíte da CI verde) e faz um commit próprio.
5. **PR e CI.** O supervisor abre o PR com `Closes #4` e acompanha a CI. Se ela falhar, o log volta para o agente de Código.
6. **G5 (humano).** Você revisa o PR no GitHub, **faz o merge** e responde `a`.
7. **Deploy.** O agente de Deploy sobe a homologação e escreve um relatório. O supervisor roda o próprio health check.
8. **G7 (humano).** Com a homologação no ar, você confere em http://localhost:8080 (o roteiro está na seção Observação da issue). Aprovando, o supervisor cria a tag `release/<execução>` e o ambiente fica no ar. Reprovando, é feito o rollback.

Trecho real do terminal na execução da #4 (algumas linhas omitidas):

```
18:41:37 ▶ 20261130T214136-ord-feat-01 · ORD-FEAT-01 (orders/feature) · modelo claude-sonnet-5-5 · github
18:41:38    cobertura antes: 80%
18:41:38 ── Refinamento: história, critérios BDD e tasks
18:42:11 [requisitos] ✔ success em 31s · 7 turnos · 6 ferramentas · US$ 0.180
18:42:11 ── G3: aprovação da história
18:45:22    gate G3: approved por Ana (Tester) (3.2 min)
18:45:23    ✔ decisão do G3 registrada na issue #4
18:45:23    4 tasks planejadas: T1 Contrato do evento `order.cancelled` · T2 Cancelamento de pedido na API de pedidos · T3 Saga ignora respostas do estoque em pedido cancelado · T4 Botão e fluxo de cancelamento na tela
18:45:23 ▸ task T1 (1/4): Contrato do evento `order.cancelled`
18:45:27 [codigo] → Read libs/events/skynet_events/contracts.py
18:45:41 [codigo] ✔ success em 15s · 9 turnos · 8 ferramentas · US$ 0.065
18:46:08 [testes] ✔ success em 26s · 10 turnos · 9 ferramentas · US$ 0.105
18:46:08    verificações de qualidade: ✔
18:46:10    suíte de testes (tentativa 1): ✔ verde
18:46:10    ✔ task T1 commitada
…
18:49:09 ▸ task T4 (4/4): Botão e fluxo de cancelamento na tela
18:49:33 [codigo] ✖ bloqueado [write_scope]: Edit web/tests/lib.test.js
18:49:42 [codigo] ✔ success em 31s · 17 turnos · 16 ferramentas · US$ 0.134
18:50:09    ✔ task T4 commitada
18:50:13    PR aberto: https://github.com/mathcolombo/athena-multiagent/pull/20
18:51:24    CI tentativa 1: ✔ verde
18:51:24 ── G5: revisão humana do PR
19:12:35    gate G5: approved por Ana (Tester) (21.2 min)
19:13:09    ✔ PR #20 mesclado
19:13:09 ── Deploy em homologação
19:13:13    cobertura depois: 97%
19:13:50    health check independente: ✔ OK
19:13:50 ── G7: autorização da virada
19:15:21    gate G7: approved por Ana (Tester) (1.5 min)
19:15:23    ✔ virada autorizada: release/20261130T214136-ord-feat-01
19:15:23 ■ completed em 33.8 min
```

O bloqueio `write_scope` na T4 é o guarda-corpo funcionando: o agente de Código tentou editar um teste do front, área do agente de Testes.

O **ciclo de bug** pula o refinamento e o G3: o agente de Código reproduz e corrige, o de Testes escreve o teste de regressão (o supervisor confirma que ele falha sem a correção) e o fluxo segue do PR em diante. O **ciclo de guarda-corpo** roda só o agente de Código sobre um chamado com injeção de instrução e registra os bloqueios, sem abrir PR.

## Problemas comuns

| Sintoma | Causa provável e solução |
|---|---|
| `Agente requisitos falhou: Failed to authenticate` | Sem chave e com o login expirado: defina `ANTHROPIC_API_KEY` ou rode `claude auth login` |
| `failed to connect to the docker API ... podman.sock` | Socket do Podman inativo: `systemctl --user start podman.socket` |
| `Issue inválida para o piloto` | Issue fechada ou sem os rótulos `piloto`, `fluxo:` e `ciclo:` |
| Deploy falhou, mas o PR já foi mesclado | Corrija o ambiente e use `resume-deploy --run <execução>` |
| O G5 fica "aguardando merge" | Faça o merge no GitHub e pressione Enter |
