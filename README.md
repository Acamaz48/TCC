# Sistema de Visão Computacional para Monitoramento de Fadiga

TCC — Engenharia de Computação, IBMEC. Autor: Arthur Camaz Pinto.

Sistema não invasivo de detecção de fadiga ocupacional em tempo real usando
MediaPipe Face Mesh, com processamento no próprio computador do usuário e
privacidade por design (LGPD): nenhum frame é gravado nem sai da máquina;
apenas telemetria numérica.

> **Edge computing é trabalho futuro.** Hoje o sistema roda num computador
> comum (Windows/Linux) com webcam. Levá-lo para um dispositivo de borda
> (Raspberry Pi 4 / Jetson Nano) está no roadmap, não implementado. Algumas
> decisões já preparam esse caminho, como o modo headless (`hud.habilitado:
> false`) e as métricas medidas em segundos em vez de frames.

## Origem do código (citar no TCC)

| Componente | Origem |
|---|---|
| EAR, calibração, PERCLOS, piscadas | Adaptado de github.com/beatrizfugiki/monitoramento-emocional-teletrabalho |
| MQTT + persistência MySQL | Adaptado de github.com/mariaclaudiafreitas/Projeto-Reconhecimento-do-comportamento-humano (branch arthur) |
| MAR (bocejo), postura cervical, medição de latência, validação experimental | Contribuição original deste TCC |
| Índice de Fadiga, qualidade do sinal, perfil por usuário, HUD, alarme sonoro, painel HTML | Contribuição original deste TCC |

## Fluxo de uma sessão

Toda interação com o usuário acontece em **janelas** (PyQt5). O terminal fica
só com os logs.

1. **Apelido**: escolha um perfil existente, digite um novo ou entre como anônimo.
2. **Termo de Consentimento (LGPD)**: os botões só liberam depois de marcar
   "Li e compreendi o termo". *Sim* exibe o rosto na janela; *Não* exibe o
   rosto **borrado**. O monitoramento roda igual nos dois casos. A decisão fica
   registrada no perfil e não é perguntada de novo (para revogar, apague o
   perfil em `perfis/`).
3. **Calibração** de 10 s (dispensada se o perfil já estiver calibrado).
4. **Monitoramento**: HUD sobre o vídeo, alertas com bip e, se habilitado, MQTT.
5. **Fim da sessão**: uma janela oferece abrir o **relatório**. Ele é gerado em
   `docs/resultados/painel.html` só com as sessões deste usuário (no modo
   anônimo, só a sessão atual) e abre no navegador.

Sem PyQt5 ou sem tela, nada é perguntado: o sistema entra como anônimo, com o
rosto borrado e **nenhum** consentimento registrado.

## A tela

Os números à direita apontam a seção do [`detalhes.md`](detalhes.md) que explica
cada elemento.

```
┌──────────────────────────────────────────────────────────────────────┐
│  ███ BANNER DE ALERTA (4 s, vermelho, largura total) ███             │  ← §6
├──────────────────────────────────────────────────────────────────────┤
│ ┌────────────────────────┐                                   ●       │  ← §5.1 semáforo
│ │  PAINEL DE LEGENDA     │                                 PAUSA     │
│ │  ÍNDICE DE FADIGA      │                                           │  ← §5.2
│ │  OLHOS                 │        ┌───────────────────┐              │  ← §2
│ │  EAR / PERCLOS /       │        │  enquadramento    │              │  ← §7
│ │  Piscadas              │        │  ┌──┐      ┌──┐   │              │
│ │  BOCA                  │        │  │olho│    │olho│ │              │  ← §3
│ │  MAR / Bocejos         │        │  └──┘      └──┘   │              │
│ │  POSTURA CERVICAL      │        │      ┌──────┐     │              │  ← §4
│ │  Pitch / Roll          │        │      │ boca │     │              │
│ │  AMBIENTE E SINAL      │        └───────────────────┘              │  ← §8, §10.1
│ │  Luz / Qualidade /     │                                           │
│ │  Latência / Sessão     │                                           │
│ └────────────────────────┘                                           │
├──────────────────────────────────────────────────────────────────────┤
│ ╱╲╱╲ MINI-GRÁFICO DO EAR — últimos 10 s      - - - limiar 0.182 - - -│  ← §7
└──────────────────────────────────────────────────────────────────────┘
```

Durante a calibração, uma barra de progresso ocupa o centro da tela e o painel
mostra "Calibrando o EAR...". A janela pode ser redimensionada ou maximizada: o
vídeo acompanha o tamanho, mantendo a proporção. A tecla `l` troca o painel pela versão compacta (só
os números).

## Estrutura

Interface, fórmulas, limiares, alertas, teclas e **todas as flags do
`config.json`** estão detalhados em [`detalhes.md`](detalhes.md).

```
tcc-fadiga/
├── config.json                 # limiares e parâmetros do sistema (ver detalhes.md §14)
├── pyproject.toml / uv.lock    # dependências fixadas e configuração do ruff
├── .pre-commit-config.yaml     # hooks: ruff, checagens de arquivo, barreiras LGPD
├── detalhes.md                 # referência da tela, cálculos, alertas e teclas
├── db/schema.sql               # tabelas MySQL de telemetria
├── src/
│   ├── main.py                 # loop principal (captura → métricas → alerta)
│   ├── deteccao_face.py        # wrapper do MediaPipe Face Mesh (478 pontos)
│   ├── metricas.py             # EAR, MAR, PERCLOS, piscadas, micro-sono
│   ├── postura.py              # inclinação cervical via solvePnP + baseline neutra
│   ├── indice.py               # Índice de Fadiga composto 0-100 (BAIXO..CRITICO)
│   ├── qualidade.py            # score de confiabilidade do sinal por frame
│   ├── perfil.py               # PerfilService: regras e persistência do perfil
│   ├── parsers.py              # saneamento de entradas (apelido → nome de arquivo)
│   ├── janelas.py              # janelas PyQt5: apelido, termo LGPD, fim de sessão
│   ├── consentimento.py        # texto do Termo de Consentimento (fonte única)
│   ├── hud.py                  # toda a interface desenhada sobre o vídeo
│   ├── som.py                  # alarme sonoro do índice e bip dos alertas
│   ├── latencia.py             # medição de latência por frame (meta ≤ 50 ms)
│   ├── alertas.py              # alertas de pausa: console, bip e MQTT
│   ├── armazenamento.py        # telemetria → MySQL e CSV
│   ├── dto/                    # objetos de transferência de dados (imutáveis)
│   │   ├── perfil_dto.py       #   PerfilDTO — perfil persistido em perfis/
│   │   ├── metricas_dto.py     #   MetricasFadigaDTO — olhos e boca do frame
│   │   ├── postura_dto.py      #   PosturaDTO — ângulos e alerta de postura
│   │   ├── indice_dto.py       #   IndiceDTO — índice, nível e componentes
│   │   ├── qualidade_dto.py    #   QualidadeDTO — score e motivo de descarte
│   │   └── latencia_dto.py     #   LatenciaDTO — média, p95, FPS
│   └── avaliacao/
│       ├── anotador.py         # marcação manual de ground truth (avaliador externo)
│       ├── validacao.py        # matriz de confusão real + acurácia/precisão/revocação/F1
│       ├── relatorio.py        # figuras + tabela-resumo de uma sessão (offline)
│       ├── dashboard.py        # painel HTML interativo da telemetria
│       ├── painel/             # fontes do painel (painel.css, painel.js, modelo.html)
│       ├── rodar_dataset.py    # processa vídeo de base pública -> telemetria + predições
│       └── avaliar_dataset.py  # cruza predições com rótulos -> matriz de confusão
├── datasets/                   # bases públicas (no .gitignore, não versionar)
├── perfis/                     # perfis por usuário (no .gitignore)
└── docs/
    ├── datasets.md             # como obter e validar com UTA-RLDD, NTHU-DDD, YawDD
    ├── resultados/             # PNGs, resumos e painel.html (este no .gitignore)
    └── ...                     # TCLE, protocolo experimental, etc.
```

### Camadas

- **DTO** (`src/dto/`): só os campos, sem regra nem I/O. Os dados de cada frame
  (`MetricasFadigaDTO`, `PosturaDTO`, `IndiceDTO`, `QualidadeDTO`, `LatenciaDTO`)
  são imutáveis, então quem os recebe não altera o resultado de quem os produziu.
- **Service** (`PerfilService` em `perfil.py`): regras do perfil (calibração
  válida, expiração, mescla de calibrações, consentimento) e persistência.
- **Parser** (`parsers.py`): tudo o que vem de fora (CLI, campo de texto) é
  saneado aqui antes de chegar às regras.
- **Interface** (`janelas.py`, `hud.py`): nenhum módulo de regra faz `input()`
  ou desenha na tela.

## Instalação

```bash
uv sync                                  # cria .venv e instala a partir do uv.lock
uv run prek install                      # ativa os hooks de pré-commit

uv run src/main.py                       # abre a janela de escolha do perfil
uv run src/main.py --usuario arthur      # carrega o perfil e pula a calibração
uv run src/main.py --anonimo             # não usa nem grava perfil
```

MQTT e MySQL são **opcionais**: se indisponíveis, o sistema roda normalmente
e grava telemetria em CSV. Ideal para começar só com a webcam.

O PyQt5 é instalado só no Windows e no Linux x86_64. Em plataformas ARM (como
o Raspberry Pi, alvo do trabalho futuro) não há pacote pronto e o sistema
seguiria sem janelas (ver "Fluxo de uma sessão").

## Testes rápidos (sem webcam)

```bash
uv run src/indice.py --autoteste         # Índice de Fadiga
uv run src/hud.py --autoteste            # semáforo do HUD
uv run src/som.py                        # lógica do alarme sonoro
uv run src/alertas.py                    # um alerta de cada tipo (bip + MQTT, se houver broker)
uv run src/janelas.py                    # mostra as três janelas; nada é gravado
```

## Qualidade de código

O ruff roda com **todas** as regras ligadas (`select = ["ALL"]`, incluindo as
em preview), com exceções curtas e justificadas no `pyproject.toml`. Os hooks
de pré-commit bloqueiam o commit se o lint ou a formatação falharem, e também
barram arquivos grandes e chaves privadas (segunda linha de defesa contra
telemetria entrando no repositório).

```bash
uv run ruff check .                      # lint
uv run ruff format .                     # formatação
uv run prek run --all-files              # todos os hooks
```

Convenções do projeto: nenhum `import` dentro de função; todo `# noqa` traz a
justificativa no próprio comentário.

## Validação com bases públicas

Sem depender das sessões presenciais, é possível medir acurácia/F1 contra
UTA-RLDD, NTHU-DDD ou YawDD — passo a passo em [`docs/datasets.md`](docs/datasets.md):

```bash
uv run src/avaliacao/rodar_dataset.py datasets/uta-rldd/01/10.mp4
uv run src/avaliacao/avaliar_dataset.py docs/datasets/ --formato uta
```

Para gerar o painel de qualquer CSV de telemetria fora de uma sessão:

```bash
uv run src/avaliacao/dashboard.py telemetria_fadiga.csv --abrir                   # todos os perfis
uv run src/avaliacao/dashboard.py telemetria_fadiga.csv --usuario gustavo --abrir # um perfil
```

Relatório de vários dias de um perfil (datas inclusivas, formato AAAA-MM-DD;
`--de` e `--ate` também funcionam sozinhos):

```bash
uv run src/avaliacao/dashboard.py telemetria_fadiga.csv --usuario arthur --de 2026-11-01 --ate 2026-11-30 --abrir
```

O painel abre com a seção **Evolução por dia**, uma tabela com uma linha por dia
(sessões, minutos, índice médio e pico, % do tempo em nível Alto ou acima,
PERCLOS, piscadas, micro-sonos e bocejos) e, abaixo, o detalhe de cada sessão,
com os gráficos, escolhida no seletor do topo. `--abrir` abre o navegador ao terminar.

## Teclas (janela de vídeo)

As teclas aparecem numa mini-legenda no canto direito da tela, com o estado atual
de cada uma (ex.: "p privacidade: LIGADA"), que muda na hora em que a tecla é
pressionada.

- `q` — sair (em seguida aparece a janela do relatório)
- `c` — recalibrar EAR e postura neutra do usuário atual
- `p` — ligar/desligar o borrão do rosto (só para quem consentiu exibir o rosto;
  quem recusou fica sempre borrado)
- `h` — ligar/desligar o HUD
- `l` — alternar entre legenda detalhada e painel compacto

## Roadmap (alinhado ao cronograma do pré-TCC)

- [x] M3–M4: protótipo base — captura, Face Mesh, EAR calibrado, latência
- [x] M4: MAR (bocejo) e postura por geometria (solvePnP)
- [x] Consentimento LGPD e escolha de perfil em janelas; relatório ao fim da sessão
- [ ] M4–M6: CNN TensorFlow para classificação da postura cervical (ver `postura.py` TODO)
- [ ] Trabalho futuro — edge computing: empacotar para Raspberry Pi 4 / Jetson Nano
  (rodando em modo headless)
- [ ] M6–M7: coleta com 15 voluntários (TCLE em docs/) + anotação ground truth
- [ ] M7–M8: validação estatística com `src/avaliacao/validacao.py`
