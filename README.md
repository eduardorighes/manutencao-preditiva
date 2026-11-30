# Manutenção preditiva de motores com IoT e IA (NASA C-MAPSS)

Projeto acadêmico da disciplina **Internet das Coisas e Aplicações de IA** (Unisinos). Ele simula, com containers Docker, fábricas que enviam leituras de sensores de motores turbofan para uma "nuvem" via MQTT. A nuvem guarda os dados no MongoDB, treina um modelo **LightGBM** que prevê a **vida útil remanescente** (RUL, *Remaining Useful Life*) de cada motor e toma **ações preventivas** quando um motor se aproxima da falha: cria um alerta, cria uma ordem de manutenção e envia um comando à fábrica. Os dados vêm do conjunto público **C-MAPSS** da NASA (subconjunto FD001). Treino e inferência rodam **somente na nuvem**; os gateways só coletam, guardam em buffer e enviam.

```
  BORDA (rede "borda")                         NUVEM (rede "nuvem")
 ┌──────────────────────┐                ┌────────────────────────────────────────────┐
 │ gateway f0 (histórico)│──┐             │  ingestao ──► MongoDB ◄── treino (lote)    │
 │ gateway f1 (ao vivo)  │──┤  MQTT+TLS   │                 ▲  │          │            │
 │ gateway f2 (ao vivo)  │──┼──► broker ──┼──► inferencia ──┘  ▼          ▼            │
 │ gateway f3 (ao vivo)  │◄─┘  (Mosquitto)│      ▲ ▲         dashboard  /modelos       │
 └──────────────────────┘   ◄── comando ──┼──────┘ └──── carrega modelo (confere hash) │
                                          └────────────────────────────────────────────┘
```

O diagrama completo está em [`relatorio/figuras/arquitetura.png`](relatorio/figuras/arquitetura.png) e o relatório técnico em [`relatorio/relatorio.pdf`](relatorio/relatorio.pdf). Como gerar o relatório está explicado em [`relatorio/README.md`](relatorio/README.md); este README trata só de instalar e rodar o software.

---

## 1. Softwares necessários

| Software | Para quê | Obrigatório? |
|---|---|---|
| **Git** | clonar o repositório | sim |
| **Docker** (com Docker Compose) | rodar a simulação | sim |
| **uv** | instala o Python 3.12 e as dependências, e roda as ferramentas | sim |
| **libomp** (só macOS) | biblioteca OpenMP exigida pelo LightGBM fora do Docker (testes) | sim, no macOS |

### Windows (10/11)

Abra o **PowerShell** e rode:

```powershell
# Git
winget install --id Git.Git -e --source winget

# WSL 2 (o Docker Desktop usa o WSL 2; reinicie o computador depois)
wsl --install

# Docker Desktop
winget install -e --id Docker.DockerDesktop

# uv (instalador oficial)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
# alternativa: winget install --id=astral-sh.uv -e
```

Depois da instalação, **abra o Docker Desktop** pelo menu Iniciar e espere aparecer "Engine running". Feche e abra o terminal para o `uv` entrar no PATH.

### macOS

Com o [Homebrew](https://brew.sh) instalado:

```bash
brew install git
brew install --cask docker-desktop     # Docker Desktop (abra o app uma vez depois de instalar)
curl -LsSf https://astral.sh/uv/install.sh | sh    # ou: brew install uv
brew install libomp                    # exigido pelo LightGBM no macOS
```

### Linux (Ubuntu/Debian; em outras distribuições, use o gerenciador equivalente)

```bash
sudo apt-get update && sudo apt-get install -y git curl

# Docker Engine + plugin Compose (script oficial; veja https://docs.docker.com/engine/install/)
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
sudo usermod -aG docker $USER      # para usar docker sem sudo; saia e entre de novo na sessão

# uv
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Confira a instalação:

```bash
git --version
docker version
docker compose version
uv --version
```

---

## 2. Como usar

Todos os comandos abaixo funcionam igual no Windows (PowerShell), no macOS e no Linux.

### 2.1 Preparar

```bash
git clone https://github.com/eduardorighes/manutencao-preditiva.git manutencao-preditiva
cd manutencao-preditiva/src

uv sync                  # cria o ambiente com Python 3.12 e instala as dependências (uv.lock)
uv run baixar-dados      # baixa o C-MAPSS da NASA para src/dados/
uv run preparar          # gera senhas, CA e certificados TLS, arquivo passwd do Mosquitto e checa o Docker
```

**Se o download falhar**, a ferramenta explica o que fazer. Resumo:
1. Abra o [NASA PCoE Data Set Repository](https://www.nasa.gov/intelligent-systems-division/discovery-and-systems-health/pcoe/pcoe-data-set-repository/) e baixe o item **"6. Turbofan Engine Degradation Simulation"** (link direto: <https://phm-datasets.s3.amazonaws.com/NASA/6.+Turbofan+Engine+Degradation+Simulation+Data+Set.zip>).
2. Coloque o `.zip` baixado em `src/dados/` e rode `uv run baixar-dados` de novo; ele extrai os arquivos. Também dá para extrair à mão: o `.zip` contém o `CMAPSSData.zip`, de onde saem `train_FD001.txt`, `test_FD001.txt`, `RUL_FD001.txt` e `readme.txt`, que devem ficar em `src/dados/`.

### 2.2 Rodar a simulação

```bash
docker compose up --build -d
```

Abra o dashboard em **<http://localhost:8501>**. Telas: Frota, Motor, Alertas e ordens, Modelo e Sistema. Para abrir uma tela direto: `http://localhost:8501/?tela=Modelo`.

O que acontece:
1. O gateway histórico (f0) envia 30 motores de uma vez; o `treino` gera o modelo **v1**.
2. Os gateways f1, f2 e f3 começam a enviar 70 motores ao vivo (2 ciclos/s por motor, 4 motores por fábrica ao mesmo tempo).
3. A `inferencia` prevê o RUL a cada leitura e, quando ele fica abaixo de 30 ciclos por 2 ciclos seguidos, cria alerta, ordem de manutenção e comando para a fábrica.
4. A cada 10 motores que falham, o `treino` gera uma nova versão, que só entra em produção se tiver RMSE menor.

A simulação completa leva **cerca de 13 minutos**. Para acompanhar pelo terminal:

```bash
docker compose logs -f treino inferencia
docker compose ps
```

Ela terminou quando o log do `treino` mostrar um modelo com `100 motores`.

### 2.3 Testes de resiliência e de segurança (com a simulação no ar)

```bash
uv run simular-queda --fabrica f2 --segundos 30   # tira o gateway f2 da rede e verifica que nada se perdeu
uv run testar-seguranca                          # senha errada, ACL, TLS, redes, banco só leitura, hash do modelo
uv run simular-queda --fabrica f3 --segundos 45   # 2ª queda, com motores perto do fim da vida
```

Cada ferramenta mostra o resultado no terminal e o grava em `relatorio/resultados/`. A ordem e o momento certos de cada teste para o relatório estão em [`relatorio/README.md`](relatorio/README.md).

### 2.4 Testes automatizados

```bash
uv run pytest
```

### 2.5 Encerrar e limpar

```bash
docker compose down          # para os containers (mantém os dados)
docker compose down -v       # para e APAGA os volumes: banco, modelos, buffers e fila do broker
```

Para recomeçar do zero, use `docker compose down -v` e depois `docker compose up --build -d`. As senhas e os certificados em `src/secrets/` e `src/broker/certs/` continuam valendo. Se rodar `uv run preparar --forcar` para gerar senhas novas, apague antes o volume do banco com `docker compose down -v`, porque os usuários do MongoDB só são criados na primeira inicialização.

---

## 3. Estrutura do repositório

```
.
├── README.md
├── relatorio/
│   ├── README.md              # como gerar o relatório
│   ├── relatorio.typ, relatorio.pdf
│   ├── figuras/, resultados/  # gráficos e métricas medidas (não usados para rodar o software)
│   └── referencias/           # material de consulta
└── src/
    ├── pyproject.toml         # raiz do workspace uv
    ├── uv.lock
    ├── docker-compose.yml
    ├── comum/                 # config, leitura do C-MAPSS, features, métricas, esquemas, clientes MQTT/Mongo
    ├── gateway/               # gateway da fábrica (sem IA): replay, buffer SQLite, LWT, comandos
    ├── ingestao/              # validação e gravação idempotente no MongoDB
    ├── inferencia/            # predição contínua, ações preventivas, verificação do hash do modelo
    ├── treino/                # treino em lote, validação por motor, promoção de modelos
    ├── dashboard/             # Streamlit (usuário só de leitura)
    ├── ferramentas/           # baixar-dados, preparar, treinar-offline, simular-queda, testar-seguranca, ...
    ├── broker/                # mosquitto.conf e acl (passwd e certs/ são gerados pelo preparar)
    ├── mongo/init/            # criação dos usuários do MongoDB
    ├── tests/                 # pytest
    ├── dados/                 # C-MAPSS (baixado, não versionado)
    └── secrets/               # senhas geradas (não versionado)
```

| Ferramenta (`uv run ...`) | Função |
|---|---|
| `baixar-dados` | baixa e extrai o C-MAPSS |
| `preparar` | verifica pré-requisitos; gera senhas, CA, certificado do broker e `passwd` do Mosquitto |
| `simular-queda` | teste de resiliência (desconecta um gateway da rede) |
| `testar-seguranca` | testes de segurança |

As ferramentas do relatório (`explorar-dados`, `treinar-offline`, `coletar-resultados`, `gerar-relatorio` e `gerar-diagrama`) estão descritas em [`relatorio/README.md`](relatorio/README.md).

Observações de implementação:
- O arquivo `passwd` do Mosquitto é gerado em Python, no mesmo formato do `mosquitto_passwd` (PBKDF2-SHA512), para não depender de comandos externos.
- As leituras ficam numa coleção comum do MongoDB, e não numa *time series collection*, porque esta não aceita índice único, e o índice único (motor, ciclo) é o que torna a gravação idempotente com QoS 1 (veja `relatorio/resultados/mongodb_indice_unico_timeseries.txt`).

---

## 4. Solução de problemas

| Problema | O que fazer |
|---|---|
| `Cannot connect to the Docker daemon` / `docker info` falha | O Docker não está rodando. Windows/macOS: abra o Docker Desktop e espere "Engine running". Linux: `sudo systemctl start docker`. Sem `sudo`, confira se seu usuário está no grupo `docker`. |
| `port is already allocated` (8501 ou 8883) | Outro programa usa a porta. Feche-o ou troque o lado esquerdo do mapeamento em `docker-compose.yml` (ex.: `"8502:8501"`) e acesse a nova porta. |
| `baixar-dados` falha | Sem internet ou o link mudou. Siga as instruções de download manual da seção 2.1. |
| Problemas ao gerar o relatório | Veja a seção "Solução de problemas" de [`relatorio/README.md`](relatorio/README.md). |
| Containers reiniciando, lentidão ou `exit code 137` | Pouca memória. Dê ao Docker pelo menos 4 GB (Docker Desktop → Settings → Resources) e feche outros programas. |
| `Library not loaded: libomp.dylib` (macOS) | Instale a OpenMP: `brew install libomp`. |
| Erro ao importar `lightgbm` no Windows | Instale o "Microsoft Visual C++ Redistributable" mais recente. Só afeta as ferramentas fora do Docker. |
| Dashboard vazio | Espere 1 minuto: o primeiro modelo só é treinado depois que os 30 motores do histórico chegam. Confira `docker compose logs treino`. |
| `Authentication failed` no MongoDB depois de `preparar --forcar` | O volume do banco tem as senhas antigas. Rode `docker compose down -v` e suba de novo. |
| Mudou o código e nada aconteceu | Rode `docker compose up --build -d` para reconstruir as imagens. |
