# Sistema de Visão Computacional para Monitoramento de Fadiga

TCC — Engenharia de Computação, IBMEC. Autor: Arthur Camaz Pinto.

Sistema não invasivo de detecção de fadiga ocupacional em tempo real usando
MediaPipe Face Mesh, com processamento local (edge computing) e privacidade
por design (LGPD): nenhum frame é gravado; apenas telemetria numérica.

## Origem do código (citar no TCC)

| Componente | Origem |
|---|---|
| EAR, calibração, PERCLOS, piscadas | Adaptado de github.com/beatrizfugiki/monitoramento-emocional-teletrabalho |
| MQTT + persistência MySQL | Adaptado de github.com/mariaclaudiafreitas/Projeto-Reconhecimento-do-comportamento-humano (branch arthur) |
| MAR (bocejo), postura cervical, medição de latência, validação experimental | Contribuição original deste TCC |

## Estrutura

Interface, fórmulas, limiares, alertas e teclas estão detalhados em
[`detalhes.md`](detalhes.md).

```
tcc-fadiga/
├── config.json                 # todos os limiares e parâmetros
├── detalhes.md                 # referência da tela, cálculos, alertas e teclas
├── requirements.txt
├── db/schema.sql               # tabelas MySQL de telemetria
├── src/
│   ├── main.py                 # loop principal (captura → métricas → alerta)
│   ├── deteccao_face.py        # wrapper do MediaPipe Face Mesh (478 pontos)
│   ├── metricas.py             # EAR, MAR, PERCLOS, piscadas, micro-sono
│   ├── postura.py              # inclinação cervical via solvePnP + baseline neutra
│   ├── indice.py               # Índice de Fadiga composto 0-100 (BAIXO..CRITICO)
│   ├── qualidade.py            # score de confiabilidade do sinal por frame
│   ├── perfil.py               # linha de base pessoal persistida entre sessões
│   ├── hud.py                  # toda a interface desenhada sobre o vídeo
│   ├── latencia.py             # medição de latência por frame (meta ≤ 50 ms)
│   ├── alertas.py              # publicação MQTT de alertas de pausa
│   ├── armazenamento.py        # telemetria → MySQL (fallback CSV)
│   └── avaliacao/
│       ├── anotador.py         # marcação manual de ground truth (avaliador externo)
│       ├── validacao.py        # matriz de confusão real + acurácia/precisão/revocação/F1
│       ├── relatorio.py        # figuras + tabela-resumo de uma sessão (offline)
│       ├── rodar_dataset.py    # processa vídeo de base pública -> telemetria + predições
│       └── avaliar_dataset.py  # cruza predições com rótulos -> matriz de confusão
├── datasets/                   # bases públicas (no .gitignore, não versionar)
├── perfis/                     # perfis por usuário (no .gitignore)
└── docs/
    ├── datasets.md             # como obter e validar com UTA-RLDD, NTHU-DDD, YawDD
    ├── resultados/             # PNGs e resumos gerados por relatorio.py
    └── ...                     # TCLE, protocolo experimental, etc.
```

## Instalação

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python src/main.py                    # pergunta o apelido do perfil
python src/main.py --usuario arthur   # carrega o perfil e pula a calibração
python src/main.py --anonimo          # não usa nem grava perfil
```

MQTT e MySQL são **opcionais**: se indisponíveis, o sistema roda normalmente
e grava telemetria em CSV. Ideal para começar só com a webcam.

## Validação com bases públicas

Sem depender das sessões presenciais, é possível medir acurácia/F1 contra
UTA-RLDD, NTHU-DDD ou YawDD — passo a passo em [`docs/datasets.md`](docs/datasets.md):

```bash
python src/avaliacao/rodar_dataset.py datasets/uta-rldd/01/10.mp4
python src/avaliacao/avaliar_dataset.py docs/datasets/ --formato uta
```

## Teclas (janela de vídeo)

- `q` — sair
- `c` — recalibrar EAR e postura neutra do usuário atual
- `h` — ligar/desligar o HUD
- `l` — alternar entre legenda detalhada e painel compacto

## Roadmap (alinhado ao cronograma do pré-TCC)

- [x] M3–M4: protótipo base — captura, Face Mesh, EAR calibrado, latência
- [x] M4: MAR (bocejo) e postura por geometria (solvePnP)
- [ ] M4–M6: CNN TensorFlow para classificação da postura cervical (ver `postura.py` TODO)
- [ ] M5: empacotar para Raspberry Pi 4 / Jetson Nano (trocar visualização por headless)
- [ ] M6–M7: coleta com 15 voluntários (TCLE em docs/) + anotação ground truth
- [ ] M7–M8: validação estatística com `src/avaliacao/validacao.py`
