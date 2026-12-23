# GATE-004 Trivy gerenciado para configuração de IaC no portão e scan de imagem na release

- **Data e estado:** 2026-12-20 · aceito. Pedido de Rodolfo Peixoto (dono): segurança analisada sempre, localmente, sem GitHub Actions.

- **Contexto:** os workflows que estão saindo dos projetos rodavam Trivy (imagem e filesystem) e Checkov (IaC). O portão já cobria dependências (osv-scanner), Dockerfile (hadolint) e as regras de IaC do opengrep. Faltavam duas coisas: checagem de configuração de IaC com política própria e scan da imagem construída. A [GATE-002](GATE-002-ferramentas.md) tinha descartado o Trivy porque ele duplicava a auditoria de dependências. Aqui ele entra só para o que as outras ferramentas não fazem: configuração de IaC e imagem. A auditoria de dependências do projeto continua com o osv-scanner.

- **Alternativas avaliadas (dezembro de 2026):**

  | | Trivy 0.77.0 | Checkov 3.4.15 | KICS 2.2.3 |
  |---|---|---|---|
  | Licença | Apache-2.0 | Apache-2.0 | Apache-2.0 |
  | Distribuição | binário Go único por plataforma, com `digest` sha256 na release do GitHub | pacote Python com 52 dependências diretas, difícil de fixar com hash e `--no-deps` | só imagem Docker; as releases recentes do GitHub não têm binários |
  | Tamanho | 48 a 54 MB por plataforma | centenas de MB no venv | imagem Docker |
  | Política de IaC | cerca de 560 checagens Rego embutidas no binário (Dockerfile, Kubernetes, Helm, Terraform, CloudFormation) e políticas próprias em Rego | cerca de 1000 checagens, políticas próprias em Python ou YAML | cerca de 2000 consultas Rego, inclusive Compose |
  | Compose | não tem scanner; aceita política própria sobre YAML | tem | tem |
  | Imagem e SBOM | vulnerabilidades, segredos e configuração da imagem; SBOM CycloneDX e SPDX | não escaneia imagem | não escaneia imagem |
  | Base de dados | checagens de IaC embutidas, sem rede; base de vulnerabilidades (1,9 GB) e base Java (1,6 GB) só para imagem | não precisa | não precisa |

  - **Checkov:** a análise de IaC é boa, mas o pacote não cabe no padrão do lock (wheel com hash, `--no-deps`) e não escaneia imagem. Teríamos duas ferramentas para substituir o que o Trivy faz sozinho.
  - **KICS:** cobre Compose, mas sem binário publicado só roda pelo Docker, que o usuário não tem na VPS (GATE-003). Também não escaneia imagem.
  - **Trivy (escolhido):** um binário fixado cobre a configuração de IaC no portão e a imagem na release. Segue o mesmo padrão das outras ferramentas. O Trivy teve releases e tags comprometidas em março de 2026, e por isso a quarentena de 7 dias e o sha256 do `digest` importam também aqui. A versão fixada (0.77.0) foi publicada em 01/12/2026, depois do incidente.

- **Decisão e justificativa:**
  - **Lock:** `tools-lock.json` ganha `trivy` 0.77.0 em `binaries`, com a URL, o sha256 e o membro `trivy` do `.tar.gz` de cada plataforma (Linux e macOS, x86_64 e arm64). O `lock_gate_tools.py` aplica a mesma quarentena de 7 dias. A instalação fica em `~/.cache/rogp-gate/bin/trivy-<versão>`, sem root. O binário só é instalado quando o projeto tem Dockerfile, Compose, manifests do Kubernetes, chart Helm ou Terraform, ou quando alguém roda `verify.py image`.
  - **No portão (`security:iac`, estágios `full` e `pre-push`):** `trivy config` reprova em HIGH e CRITICAL. O passo analisa uma cópia só dos arquivos do Git (rastreados e novos não ignorados), sem `.terraform/`, `node_modules` nem os caminhos de `exclude`. Roda sem rede por construção: as checagens vêm embutidas no binário fixado (`--skip-check-update`) e o processo recebe um proxy inalcançável. Assim, um módulo Terraform remoto nunca é baixado, e o resultado só muda quando o lock muda. Telemetria e checagem de versão ficam desligadas, e variáveis `TRIVY_*` e `GIT_*` do ambiente não passam para o processo. Um Trivy que não executa (`OSError`) reprova o passo com o motivo.
  - **Compose:** o Trivy não tem scanner de Compose. O kit leva seis políticas Rego próprias (`ROGP-COMPOSE-001` a `006`), avaliadas como YAML genérico só nos arquivos `compose*.yml` e `docker-compose*.yml`. Elas reprovam `privileged`, o socket do Docker, Podman ou containerd montado, namespaces do host (`network_mode`, `pid`, `ipc`, `userns_mode`, `cgroup`), capacidades perigosas, `security_opt` sem confinamento e pastas sensíveis do host montadas. As políticas ficam em `local_gate/iac.py` e são gravadas no cache, porque o instalador só copia `.py`, `.json` e `.md`.
  - **Sem reprovar duas vezes com o hadolint:** cada checagem de Dockerfile do Trivy foi comparada com o hadolint 2.16.1, um Dockerfile por par. Quando o hadolint tem a regra equivalente, a checagem do Trivy fica de fora por uma lista fixa do kit (`HADOLINT_EQUIVALENT`): são 22 pares, como DS-0029 e DL3015 ou DS-0021 e DL3014. Isso vale mesmo quando o hadolint classifica a regra como `info` e não reprova. A calibragem de higiene do Dockerfile é do hadolint, e um achado tem um só caminho de dispensa. O Trivy fica com o que o hadolint não tem: DS-0002 (imagem sem `USER` que não seja root), DS-0017 (`update` isolado do gerenciador de pacotes) e DS-0030 (`WORKDIR` em pasta do sistema). Com `USER root` explícito, DL3002 e DS-0002 reprovam juntos. Essa sobreposição foi aceita porque o DS-0002 cobre também a falta de `USER`, que o hadolint não vê, e o pre-commit só roda o hadolint.
  - **Dispensa:** por arquivo em `.trivyignore.yaml` na raiz (formato do Trivy, cada entrada com `id`, `paths` e `statement`; sem `paths` ou sem `statement` reprova o passo), ou por ID em `.trivyignore` na raiz, que vale no repositório inteiro. No `.trivyignore`, cada entrada precisa de um comentário com o motivo logo acima e de prazo em `exp:AAAA-MM-DD`. Uma entrada sem um dos dois reprova o passo, e uma entrada vencida deixa o achado reprovar de novo. O kit junta a própria lista do hadolint e os dois arquivos do projeto num `trivyignore.yaml` temporário, porque o Trivy aceita um arquivo só e só o YAML tem dispensa por arquivo. Os arquivos do projeto nunca são alterados.
  - **Fora do portão, na release (`verify.py image <imagem>`):** escaneia uma imagem construída localmente. Aceita um nome de imagem exportado pelo `docker` ou pelo `podman` do PATH (sem nunca baixar do registro), um tarball do `docker save` ou um tarball ou pasta OCI. Analisa vulnerabilidades, segredos e a configuração da imagem, reprova em HIGH e CRITICAL e grava um SBOM CycloneDX. Sai com 0 quando a imagem é aprovada, 1 quando reprova e 2 quando não conseguiu escanear.
  - **Bases como dado:** a base de vulnerabilidades do Trivy é atualizada quando tem mais de 24 h e há rede. Sem rede, o comando usa o cache e avisa a idade. Sem rede e sem cache, falha. A base Java (índice de JARs, 1,6 GB) só é baixada quando uma imagem com JAR a pede, e depois segue a mesma regra. O scan em si roda sem rede.

- **Consequências:**
  - Projetos com IaC baixam cerca de 50 MB a mais por máquina. O passo leva de 5 a 10 s, a maior parte carregando as checagens embutidas.
  - O primeiro `verify.py image` baixa 1,9 GB de base, e mais 1,6 GB se a imagem tiver JAR.
  - Módulos Terraform remotos não são analisados no portão, porque só o código do projeto entra. Recursos declarados dentro deles ficam de fora, e o resultado não depende de rede nem de `terraform init`.
  - As regras de IaC do opengrep continuam. O opengrep e o Trivy usam conjuntos de regras diferentes. No teste com um Compose inseguro, só o Trivy reprovou. Se um mesmo achado reprovar pelos dois, a dispensa é feita em cada ferramenta.
  - As checagens embutidas só mudam com o binário. Novas checagens chegam pela atualização mensal do lock, não por download no meio do portão.

- **Condições para revisão:**
  - `lock_gate_tools.py --check` acusa Trivy novo: revisar mensalmente, junto com as outras ferramentas. Depois de atualizar, refaça a comparação com o hadolint, porque as checagens DS podem mudar de número ou de alcance.
  - O Trivy ganha scanner de Compose: trocar as políticas do kit pelas embutidas.
  - O KICS volta a publicar binários com `digest`, ou o Checkov passa a ser instalável com hash: reavaliar.
  - Um mesmo achado de IaC passa a reprovar pelo opengrep e pelo Trivy com frequência: tirar as pastas de IaC do opengrep.
