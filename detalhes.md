# Detalhamento da interface e dos cálculos

Documento de referência do **Monitor de Fadiga** — TCC de Engenharia de Computação,
IBMEC. Descreve exatamente o que aparece na tela, como cada número é calculado, de
onde vem cada limiar, quando cada alerta dispara e o que já foi (e o que ainda não
foi) medido.

> **ATUALIZADO na iteração de precisão.** Mudanças que invalidam versões
> anteriores deste texto: todos os limiares de duração passaram de contagem de
> frames para SEGUNDOS; o PERCLOS agora tem duas versões (P80 contínuo e simples
> por limiar); existe um Índice de Fadiga composto 0–100; frames de baixa
> qualidade são descartados das métricas; e há perfil persistente por usuário.
> As seções abaixo já refletem o código atual.

Tudo aqui foi extraído do código-fonte. Onde houver divergência entre este texto e
o código, o código é a verdade — e este documento deve ser corrigido.

---

## 1. Mapa da tela

```
┌──────────────────────────────────────────────────────────────────────┐
│  ███ BANNER DE ALERTA (4 s, vermelho, largura total) ███             │  ← §6
├──────────────────────────────────────────────────────────────────────┤
│ ┌────────────────────────┐                                   ●       │  ← §5 semáforo
│ │  PAINEL DE LEGENDA     │                                 PAUSA     │
│ │  OLHOS                 │                                           │
│ │  EAR / PERCLOS /       │        ┌───────────────────┐              │
│ │  Piscadas              │        │  enquadramento    │              │  ← §7
│ │  BOCA                  │        │  ┌──┐      ┌──┐   │              │
│ │  MAR / Bocejos         │        │  │olho│    │olho│ │              │
│ │  POSTURA CERVICAL      │        │  └──┘      └──┘   │              │
│ │  Pitch / Roll          │        │      ┌──────┐     │              │
│ │  AMBIENTE              │        │      │ boca │     │              │
│ │  Luz                   │        └───────────────────┘              │
│ │  SISTEMA               │                                           │
│ │  Latência / Sessão     │                                           │
│ └────────────────────────┘                                           │
├──────────────────────────────────────────────────────────────────────┤
│ ╱╲╱╲ MINI-GRÁFICO DO EAR — últimos 10 s      - - - limiar 0.182 - - -│  ← §8
└──────────────────────────────────────────────────────────────────────┘
```

Durante a calibração, uma **barra de progresso** (§9) ocupa o centro da tela e o
painel mostra apenas "Calibrando o EAR...".

Todo o desenho vive em `src/hud.py`. O `src/main.py` apenas monta um dicionário de
estado e chama `hud.desenhar(frame, estado)`.

---

## 2. Seção OLHOS

### 2.1 EAR — Eye Aspect Ratio

**O que é.** A razão entre a altura e a largura do olho. Quando a pálpebra desce, a
altura cai e a razão despenca — é isso que transforma "olho fechado" num número.

**Fórmula** (a mesma declarada no pré-TCC):

```
EAR = ( |p2 − p6| + |p3 − p5| ) / ( 2 × |p1 − p4| )
```

onde `p1..p6` são seis landmarks do contorno do olho: `p1` e `p4` são os cantos
(horizontal) e os pares `p2–p6` e `p3–p5` são as duas medidas verticais. As barras
indicam distância euclidiana em **pixels**, obtida multiplicando as coordenadas
normalizadas do MediaPipe pela largura e altura do frame.

**Índices usados** (topologia canônica de 478 pontos do Face Mesh), em `src/metricas.py`:

| Olho | Índices na ordem `[p1, p2, p3, p4, p5, p6]` |
|---|---|
| Esquerdo | `362, 385, 387, 263, 373, 380` |
| Direito | `33, 160, 158, 133, 153, 144` |

**O valor exibido é a média dos dois olhos.** Se a distância horizontal for zero
(rosto degenerado), a função devolve 0.0 em vez de dividir por zero.

**Calibração pessoal.** O EAR absoluto varia muito entre pessoas (formato do olho,
óculos, distância da câmera), então o limiar não é fixo: é derivado de você.

```
limiar = mediana(amostras de EAR coletadas com olhos abertos) × fator_limiar
```

- Duração da coleta: `calibracao.ear_segundos` = **10 s**
- Mínimo de amostras: `calibracao.ear_amostras_minimas` = **30**
- Fator: `calibracao.fator_limiar` = **0.75**

Usa-se a **mediana**, e não a média, justamente porque durante os 10 s você vai
piscar algumas vezes: a mediana ignora esses valores extremos, a média não. Se ao
fim dos 10 s houver menos de 30 amostras (rosto fora de quadro, luz ruim), a janela
é **reiniciada do zero** e a calibração recomeça.

Na tela: `abertura dos olhos - fechado abaixo de 0.182` — esse 0.182 é o seu limiar
calibrado, não um valor de tabela.

O `ear_default` = 0.22 do `config.json` é apenas o valor provisório usado antes de a
calibração terminar.

### 2.2 PERCLOS — duas versões calculadas em paralelo

**O que é.** *PERcentage of eye CLOSure* — a fração do tempo recente em que os olhos
estiveram fechados. É a métrica de fadiga ocular mais consolidada na literatura,
porque mede um estado sustentado em vez de um evento isolado.

O sistema calcula **duas definições ao mesmo tempo**, e a diferença entre elas é
material de discussão para a monografia.

#### `perclos_p80` — a definição original (Wierwille / FHWA)

Baseia-se na **abertura ocular relativa**, uma medida contínua:

```
abertura = limita( EAR_suavizado / EAR_base , 0 , 1 )
```

onde `EAR_base` é a mediana da calibração (olhos abertos). Assim, `abertura = 1.0`
é o olho totalmente aberto e `0.0` totalmente fechado.

```
PERCLOS P80 = fração do tempo da janela em que abertura < 0.20
```

ou seja, o tempo com o olho **80% ou mais fechado**. É contínuo: não depende do
limiar binário de piscada.

- Janela: `limiares.perclos_janela_segundos` = **60 s**
- Corte de abertura: `limiares.perclos_p80_abertura` = **0.20**
- Alerta: `limiares.perclos_alerta_pct` = **15 %**

#### `perclos_simples` — a versão anterior, por limiar binário

Fração do tempo em que o EAR ficou abaixo do limiar de piscada (com histerese).
Mantida **apenas para comparação** na monografia; não alimenta o Índice de Fadiga.

#### As duas NÃO são intercambiáveis — e a diferença é grande

Com `fator_limiar = 0.75`, o limiar de piscada corresponde a `abertura < 0.75`,
enquanto o P80 exige `abertura < 0.20`. **O P80 é muito mais restritivo.**
Medição real do comportamento das duas:

| abertura | `perclos_p80` | `perclos_simples` |
|---|---|---|
| 1.00 | 0 % | 0 % |
| 0.80 | 0 % | 0 % |
| 0.60 | 0 % | 100 % |
| 0.40 | 0 % | 100 % |
| 0.25 | 0 % | 100 % |
| 0.18 | 100 % | 100 % |
| 0.10 | 100 % | 100 % |

Consequência prática: **olhos semicerrados sustentados fazem o `perclos_simples`
saturar sem mover o P80**. Como o alerta e o Índice agora usam o P80, o sistema
ficou **mais conservador** — dispara menos, e só com fechamento quase completo.
Se a validação mostrar revocação baixa, o parâmetro a ajustar é
`perclos_p80_abertura` (0.20 → 0.30, por exemplo), não o `perclos_alerta_pct`.

#### Ponderação por tempo, não por frames

Ambas as versões somam o **intervalo real entre amostras consecutivas**, não a
contagem de frames. Com FPS instável — o caso do Raspberry Pi — contar frames
superestimaria os trechos processados mais rápido.

### 2.3 Piscadas: contagem e duração

**Como uma piscada é contada.** Conta-se a **transição de fechado para aberto**, e
só quando o fechamento durou pouco:

```
se 0 < duração_do_fechamento < microsono_segundos  então  +1 piscada
```

Com `limiares.microsono_segundos` = **0,5 s**, um fechamento de até meio segundo é
piscada; acima disso deixa de ser piscada e passa a ser micro-sono. Isso impede que
um episódio de micro-sono seja contabilizado como piscada.

O contador exibido é a quantidade de piscadas nos **últimos 60 s**.

- Alerta: `limiares.piscadas_min_alerta` = **25/min**

**Duração da piscada.** O sistema guarda a duração de cada piscada e expõe a
**mediana**, que alimenta o perfil do usuário (§13). A duração da piscada aumenta
com a fadiga, e comparar a duração atual com a típica *da própria pessoa* é mais
sensível que compará-la com um valor de tabela. São necessárias pelo menos 5
piscadas antes de a mediana ser publicada.

**Suavização e histerese.** Antes de qualquer decisão, o EAR passa por média móvel
exponencial (`limiares.ear_ema_alfa` = **0,4**), e a transição aberto/fechado tem
banda morta: fecha em `limiar`, mas só reabre acima de `limiar × ear_histerese_fator`
(**1,08**). Sem os dois, um EAR oscilando em torno do limiar vira uma cascata de
falsas piscadas — foi o que aconteceu nos dados-piloto, com PERCLOS de 99 %
coexistindo com 94 piscadas/min. Teste de regressão: 10 s de EAR tremendo ±0,004
em torno do limiar produzem **0 piscadas**.

### 2.4 Micro-sono

Não tem linha própria no painel — manifesta-se pelo **EAR ficar vermelho**, pelo
semáforo, pelo Índice de Fadiga e pelo banner.

```
micro-sono = olhos fechados continuamente por ≥ limiares.microsono_segundos
```

- `limiares.microsono_segundos` = **0,5 s**

**Este limiar é em segundos, não em frames** — foi a mudança mais importante da
iteração de precisão. Em frames, o mesmo código detectaria micro-sono com
sensibilidades diferentes no PC e no Raspberry Pi. Verificado: a 15, 30 e 147 fps o
micro-sono dispara na mesma duração real (0,50–0,53 s, dentro de um frame de
tolerância).

O sistema também guarda os **episódios dos últimos 5 minutos**
(`indice.microsono_janela_segundos`), usados pelo Índice de Fadiga para que a
fadiga acumulada não desapareça no instante em que o usuário reabre os olhos.

## 3. Seção BOCA

### 3.1 MAR — Mouth Aspect Ratio

**O que é.** O análogo do EAR para a boca: mede a abertura vertical em relação à
largura. Contribuição original deste TCC, pelo mesmo princípio geométrico do EAR.

**Fórmula:**

```
MAR = ( |a↑−a↓| + |b↑−b↓| + |c↑−c↓| ) / ( 2 × |canto_esq − canto_dir| )
```

São **três** pares verticais (não um só) para que a medida não dependa de um único
landmark instável, e a normalização pela largura da boca torna o valor independente
da distância até a câmera.

**Índices** (`src/metricas.py`):

| Papel | Índice |
|---|---|
| Canto esquerdo / direito | `61` / `291` |
| Par vertical 1 | `81` / `178` |
| Par vertical 2 | `13` / `14` |
| Par vertical 3 | `311` / `402` |

### 3.2 Bocejos

Um bocejo é contado quando o MAR se mantém alto por tempo suficiente:

```
se MAR > mar_bocejo por ≥ bocejo_segundos contínuos → +1 bocejo
```

- `limiares.mar_bocejo` = **0.60**
- `limiares.bocejo_segundos` = **1,0 s** (também em segundos, não em frames)

Há uma **trava de estado**: enquanto o MAR não voltar abaixo do limiar, o mesmo
bocejo não é recontado. O contador é cumulativo na sessão e nunca é zerado.

Diferente do EAR, o limiar do MAR **não é calibrado** — é um valor fixo do
`config.json`. Ver §13 sobre por que isso é um problema em aberto.

---

## 4. Seção POSTURA CERVICAL

**O que é.** A orientação 3D da cabeça, estimada por geometria clássica a partir dos
landmarks 2D. Contribuição original deste TCC.

**Como é calculado.** Usa-se `cv2.solvePnP` (*Perspective-n-Point*): dado um modelo 3D
genérico de rosto humano e as posições 2D correspondentes na imagem, o algoritmo
resolve qual rotação e translação da cabeça produziriam aquela projeção.

**Os 6 pontos de correspondência** (`src/postura.py`):

| Ponto anatômico | Landmark | Coordenada 3D do modelo (mm) |
|---|---|---|
| Ponta do nariz | `1` | `(0, 0, 0)` |
| Queixo | `152` | `(0, −63.6, −12.5)` |
| Canto do olho esquerdo | `263` | `(−43.3, 32.7, −26.0)` |
| Canto do olho direito | `33` | `(43.3, 32.7, −26.0)` |
| Canto da boca esquerdo | `291` | `(−28.9, −28.9, −24.1)` |
| Canto da boca direito | `61` | `(28.9, −28.9, −24.1)` |

**Câmera assumida:** distância focal = largura do frame em pixels, centro óptico no
centro da imagem, **coeficientes de distorção nulos**. É uma aproximação — a webcam
não foi calibrada com padrão de xadrez. Isso é aceitável para detectar *variação* de
postura, mas significa que os ângulos absolutos têm viés.

**Conversão para ângulos.** O vetor de rotação vira matriz via `cv2.Rodrigues`, e os
ângulos de Euler saem por `arctan2` sobre os elementos da matriz, com tratamento do
caso degenerado (*gimbal lock*, quando `sy ≤ 1e−6`).

- **Pitch** — inclinação frontal. Positivo = cabeça caindo para frente (indicador
  clássico de sonolência).
- **Roll** — inclinação lateral (cabeça pendendo para o ombro).
- **Yaw** — rotação horizontal. É calculado mas **não é usado** em nenhuma regra nem
  exibido no painel.

**Regras de postura:**

```
postura_ruim   = |pitch| > inclinacao_frontal_graus  OU  |roll| > inclinacao_lateral_graus
alerta_postura = postura_ruim contínua por ≥ postura_segundos_alerta
```

- `limiares.inclinacao_frontal_graus` = **20°**
- `limiares.inclinacao_lateral_graus` = **15°**
- `limiares.postura_segundos_alerta` = **10 s**

Qualquer frame com postura adequada **zera o cronômetro** — o alerta exige 10 s
ininterruptos.

Na tela: `frontal ate +-20, lateral ate +-15`. Quando o alerta está ativo, aparece a
linha extra `inadequada ha mais de 10s`.

---

## 5. Semáforo de fadiga (canto superior direito)

Círculo de raio 28 px com **rótulo textual sempre visível** — a cor nunca comunica
sozinha, para não excluir leitores daltônicos nem quebrar as capturas em
preto-e-branco da monografia.

A regra é uma **função pura** (`nivel_fadiga` em `src/hud.py`), sem relógio nem estado
global, o que a torna testável e reprodutível. É esse o "índice agregado" citável na
monografia.

| Estado | Rótulo | Condição (basta uma) |
|---|---|---|
| 🔴 Vermelho | `PAUSA` | micro-sono ativo **ou** PERCLOS ≥ 15 % **ou** alerta de postura ativo |
| 🟡 Amarelo | `ATENCAO` | PERCLOS ≥ 7,5 % (metade do limiar) **ou** ≥ 2 bocejos na sessão **ou** postura ruim ainda sem completar 10 s |
| 🟢 Verde | `OK` | nenhuma das anteriores |
| ⚪ Cinza | `SEM ROSTO` | nenhum rosto detectado no frame |

O estado cinza é decidido no desenho, não na função pura — `nivel_fadiga` recebe
`m = None` e devolve `"verde"`, e o HUD sobrepõe o cinza. Isso mantém a função com
exatamente os três estados especificados.

**Verificação:** `python src/hud.py --autoteste` roda 10 casos de sanidade cobrindo
cada ramo da regra, incluindo as bordas (PERCLOS exatamente no limiar, exatamente um
bocejo, postura ruim com e sem alerta).

---

## 6. Banner de alerta

Faixa vermelha semitransparente (alpha 0,72) na largura total do topo, exibida por
`hud.banner_segundos` = **4 s**.

| Tipo | Dispara quando | Mensagem na tela |
|---|---|---|
| `microsono` | `microsono` ativo | PAUSA RECOMENDADA — sinal de micro-sono |
| `perclos` | PERCLOS **>** 15 % | PAUSA RECOMENDADA — fadiga ocular (PERCLOS) |
| `piscadas` | piscadas/min **>** 25 | ATENÇÃO — frequência de piscadas elevada |
| `postura` | `alerta_postura` ativo | ATENÇÃO — ajuste a postura cervical |

**Cooldown de 120 s por tipo.** O `GerenciadorAlertas` (`src/alertas.py`) guarda o
instante do último alerta de cada tipo e suprime repetições dentro de
`COOLDOWN_S = 120`. Tipos diferentes têm cronômetros independentes — um alerta de
postura não bloqueia um de micro-sono.

**O banner e o MQTT compartilham o mesmo cooldown.** O método `emitir()` devolve
`True` apenas quando o alerta realmente passou, e o `main.py` só aciona o banner nesse
caso. Não existe um segundo controle de tempo que pudesse divergir do primeiro — a
tela mostra exatamente os eventos que foram para o broker e para o log.

O texto é sempre reescrito sem acentos na hora de desenhar (ver §12), mas a mensagem
publicada no MQTT mantém a acentuação correta.

---

## 7. Enquadramento do rosto

Três retângulos, desenhados só quando há rosto detectado:

- **Retângulo do rosto** — caixa envolvente de todos os 478 landmarks, com margem de
  12 px. **A cor acompanha o semáforo** (verde/amarelo/vermelho), então o estado de
  fadiga é legível mesmo sem olhar o painel.
- **Retângulos dos olhos** — caixas dos 6 landmarks de cada olho, margem 6 px, azul.
- **Retângulo da boca** — caixa dos 8 landmarks do MAR, margem 6 px, azul.

Os retângulos azuis são fixos: servem para mostrar *quais pontos* estão alimentando o
EAR e o MAR, o que é útil para diagnosticar detecção ruim.

**Landmarks individuais** (círculos de 1 px sobre os pontos dos olhos e da boca) são
opcionais, desligados por padrão em `hud.desenhar_landmarks`. Custo medido:
**+0,04 ms/frame** — desprezível, porque são ~20 pontos, não os 478.

---

## 8. Mini-gráfico do EAR (rodapé)

Faixa escura (alpha 0,60) de 120 px na largura total, plotando os **últimos 10 s** de
EAR com `cv2.polylines`.

- A série é alimentada **a cada frame** com rosto detectado, inclusive durante a
  calibração.
- A **linha tracejada vermelha** marca o limiar calibrado, rotulada com o valor.
- A escala vertical é automática e **sempre inclui o limiar**, para que a linha
  tracejada nunca saia do quadro mesmo quando o EAR fica inteiramente acima ou
  abaixo dela.
- Cada piscada aparece como um **vale descendo e cruzando a linha tracejada** — é a
  forma mais direta de verificar visualmente se a detecção de piscadas está
  funcionando.

É o elemento mais caro do HUD: **1,6 ms** dos ~4,9 ms totais. Tem flag própria
(`hud.grafico_ear`) porque é o primeiro corte previsto para o Raspberry Pi.

---

## 9. Barra de progresso da calibração

Aparece apenas enquanto `calibrador.limiar is None`, centralizada, com a mensagem
"Calibrando: mantenha postura confortável e olhos abertos" e a porcentagem numérica.

O progresso vem da propriedade `CalibradorEAR.progresso` (`src/metricas.py`):

```
progresso = min(1.0, (agora − início) / duracao_s)
```

Se a calibração for **reiniciada** por falta de amostras, `_inicio` é redefinido e a
barra **volta a zero** — o que é o comportamento correto, porque a coleta de fato
recomeçou.

---

## 10. Seção AMBIENTE — indicador de iluminação

**Por que existe.** A metodologia do TCC compara o desempenho do sistema em
**300–500 lux** contra **100–150 lux**. Sem registrar a condição de luz junto com cada
amostra, não há como atribuir uma variação de desempenho à iluminação.

**Como é medido.**

```
brilho = média( escala_de_cinza( frame[::4, ::4] ) )      → valor de 0 a 255
```

A sub-amostragem de 4 em 4 pixels usa 1/16 dos pixels: estatisticamente equivalente
para uma média global e muito mais barata. Além disso, a medição só roda a cada
`hud.intervalo_brilho_frames` = **15 frames** (~0,5 s), não a cada frame.

**Classificação** (`hud.brilho` no `config.json`):

| Classe | Faixa | Cor no painel |
|---|---|---|
| `BAIXA` | < 80 | amarelo |
| `ADEQUADA` | 80 a 180 | branco |
| `ALTA` | > 180 | amarelo |

**Atenção metodológica:** este valor é **brilho médio da imagem (0–255)**, não lux. Não
é uma medida fotométrica: depende do ganho automático da webcam, do que está no
quadro e da cor da parede. Serve para *registrar e comparar* condições dentro do mesmo
setup, não para substituir o luxímetro. Nas sessões experimentais, anote o lux medido
e correlacione-o com este valor.

O brilho é gravado na telemetria na coluna **`brilho_medio`** (`src/armazenamento.py`
e `db/schema.sql`).

---

## 11. Seção SISTEMA

### 11.1 Latência

**O que é medido.** O relógio (`time.perf_counter`) é iniciado logo após a captura do
frame e parado depois do processamento. O intervalo cobre:

> medição de brilho → Face Mesh → EAR → MAR → PERCLOS/piscadas/micro-sono → postura
> (solvePnP) → avaliação das regras de alerta

**O que NÃO está incluído:** a captura em si (`cap.read()`), o desenho do HUD e o
`cv2.imshow`. Isso é deliberado e herdado do código original — a métrica é de
*processamento*, não de exibição, porque é o processamento que vai para o Raspberry Pi
em modo headless.

**Estatísticas** (`src/latencia.py`) sobre uma janela deslizante de **900 amostras**
(~30 s a 30 fps): média, p95, máximo, % dentro do limiar e FPS estimado.

- Requisito do projeto: `limiares.latencia_max_ms` = **50 ms/frame**

**Resultados medidos** (PC, 1280×720, 40 frames reais, 6 repetições):

| Configuração | HUD isolado (média / p95) | Processamento (média / p95) |
|---|---|---|
| HUD completo, legenda detalhada | 4,89 / 6,16 ms | 6,7 / 8,6 ms |
| HUD completo, legenda compacta | 3,80 / 4,89 ms | 6,5 / 8,5 ms |
| sem `grafico_ear` | 2,94 / 3,21 ms | 6,9 / 9,2 ms |
| com `desenhar_landmarks` | 4,93 / 6,26 ms | 6,6 / 9,0 ms |
| HUD desligado | 0 ms | 6,6 / 8,0 ms |

**Total real por frame** = processamento + HUD ≈ **11,5 ms** com tudo ligado, ou seja,
menos de um quarto do orçamento de 50 ms. Ao citar a latência na monografia, deixe
explícito qual das duas colunas está sendo usada.

### 11.2 FPS

Derivado da latência média da janela: `1000 / média_ms`. **Não é a taxa real de
exibição** — é a taxa que o processamento sustentaria se nada mais limitasse. A taxa
real é limitada pela webcam (`camera.fps` = 30) e pelo `cv2.waitKey`. Por isso o
painel pode exibir "147 fps" numa câmera de 30 fps.

### 11.3 Cronômetro da sessão

Tempo desde o início do loop, em `mm:ss`, a partir de `time.monotonic()` — imune a
mudanças do relógio do sistema.

---

## 12. Teclas

| Tecla | Ação |
|---|---|
| `q` | Encerra o sistema (fecha câmera, MQTT, telemetria e imprime a latência final) |
| `c` | Recalibra o EAR do zero — use ao trocar de usuário, de óculos ou de posição |
| `h` | Liga/desliga o HUD inteiro em tempo real (para comparar latência na mesma sessão) |
| `l` | Alterna entre a legenda detalhada e o painel compacto |

Em modo headless (`hud.habilitado: false` no `config.json`) não há janela e portanto
não há teclas: encerra-se com **Ctrl+C**, que é tratado e faz o encerramento limpo.

**Nota sobre acentuação:** as fontes Hershey do OpenCV não possuem caracteres
acentuados. Todo texto passa por uma conversão para ASCII no momento de desenhar
(travessões viram hífen, acentos são removidos) — por isso a tela mostra "ATENCAO" e
"Sessao". O código, os logs e as mensagens publicadas no MQTT mantêm o português
acentuado correto.

---

## 13. Precisão — o que já foi medido e o que não foi

**Esta é a seção mais importante para a banca, e a resposta honesta é: a acurácia do
sistema ainda NÃO foi medida.**

### O que já está validado

- **Latência**: medida e reprodutível (§11.1). 100 % das amostras dentro dos 50 ms.
- **Índice agregado** (`nivel_fadiga`): 10 casos de sanidade automatizados, todos
  passando, cobrindo cada ramo e as bordas dos limiares.
- **Detecção facial**: em sessão real de 42 min, rosto detectado em 100 % das amostras
  de telemetria.

### O que ainda falta

Acurácia, precisão, revocação e F1-score exigem **ground truth** — um avaliador externo
marcando o estado real (alerta / fadigado) em paralelo à execução. A infraestrutura
existe (`src/avaliacao/anotador.py` e `src/avaliacao/validacao.py`), mas **nenhuma
sessão anotada foi coletada ainda**. Isso é a Etapa D do cronograma: 15 voluntários,
18–40 anos, sessões de 2 h com TCLE.

**Não cite nenhum número de acurácia até que essas sessões sejam rodadas.**

### Limitações conhecidas, observadas em dados reais

Da sessão-piloto de 42 min já coletada:

1. **Inversões do solvePnP.** 49 amostras registraram `|pitch| > 60°`, o que não
   corresponde a movimento real da cabeça — é ambiguidade de sinal do PnP com pontos
   2D ruidosos. Recomenda-se rejeição de outliers ou filtragem temporal.
2. **Viés angular da webcam.** Em regime estável o pitch fica fixo em torno de +15 a
   +20° e o roll em +15°, que é o ângulo da câmera, não da cabeça. Uma **baseline de
   postura neutra** capturada na calibração corrigiria isso.
3. **Piscadas não detectadas em luz baixa.** Em 24 min de sessão o contador ficou em
   0,0 piscadas/min — fisiologicamente impossível. Em iluminação baixa os landmarks
   palpebrais respondem pouco e o EAR não chega a cruzar o limiar.
4. **Contagem inflada em regime instável.** Em outro trecho, PERCLOS de 99 % coexistiu
   com 94 piscadas/min, o que é contraditório: é o EAR oscilando em torno do limiar e
   cada oscilação sendo contada. **Suavização (EMA) e histerese** resolvem esse padrão.
5. **Bocejos nunca disparam.** Zero bocejos em 42 min, embora o MAR tenha atingido
   1,037 (limiar 0,60) — o MAR cruza o limiar, mas não por 12 frames consecutivos.
   Precisa de um teste controlado com bocejos deliberados para separar "limiar errado"
   de "duração errada".
6. ~~**Limiares em frames, não em segundos.**~~ **RESOLVIDO** na iteração de
   precisão: micro-sono e bocejo passaram a ser medidos em segundos, verificados
   como idênticos a 15, 30 e 147 fps.

### Duas inconsistências entre o semáforo e os alertas

Documentadas aqui porque afetam a interpretação da tela:

1. ~~**PERCLOS exatamente no limiar.**~~ **CORRIGIDO**: `main.py` e `nivel_fadiga`
   agora usam ambos `>=` sobre o **mesmo** PERCLOS (o P80), de modo que semáforo,
   alerta e banner não podem mais divergir.
2. **Piscadas não entram no índice agregado.** A frequência de piscadas dispara alerta
   e banner, mas **não** é considerada por `nivel_fadiga`. É possível ver o banner de
   "frequência de piscadas elevada" com o semáforo ainda verde.

---

## 14. Todas as flags do `config.json`

Seção `"hud"` — tudo pode ser desligado, porque no Raspberry Pi o desenho não existe:

| Flag | Padrão | O que controla |
|---|---|---|
| `habilitado` | `true` | HUD inteiro e a janela de vídeo. `false` = modo headless |
| `painel_lateral` | `true` | Painel de legenda (§2–§11) |
| `semaforo` | `true` | Círculo de estado (§5) |
| `grafico_ear` | `true` | Mini-gráfico do rodapé (§8) — o mais caro, 1,6 ms |
| `barra_calibracao` | `true` | Barra de progresso (§9) |
| `banner_alerta` | `true` | Banner vermelho no topo (§6) |
| `desenhar_enquadramento` | `true` | Retângulos de rosto, olhos e boca (§7) |
| `desenhar_landmarks` | `false` | Pontos individuais dos olhos e boca (+0,04 ms) |
| `legenda_detalhada` | `true` | Legenda explicada vs. painel compacto (+1,1 ms) |
| `aviso_qualidade` | `true` | Aviso "sinal ruim" quando o frame é descartado (§14-B) |
| `banner_segundos` | `4.0` | Duração do banner na tela |
| `grafico_segundos` | `10.0` | Janela temporal do mini-gráfico |
| `altura_grafico_px` | `120` | Altura da faixa do gráfico |
| `intervalo_brilho_frames` | `15` | De quantos em quantos frames o brilho é medido |
| `brilho.baixa_max` | `80.0` | Fronteira BAIXA / ADEQUADA |
| `brilho.adequada_max` | `180.0` | Fronteira ADEQUADA / ALTA |

### Demais seções

| Chave | Padrão | O que faz |
|---|---|---|
| `limiares.ear_ema_alfa` | `0.4` | Peso do frame novo na suavização do EAR (§2.3) |
| `limiares.ear_histerese_fator` | `1.08` | Banda morta: só reabre acima de `limiar × fator` |
| `limiares.microsono_segundos` | `0.5` | Duração de olhos fechados que caracteriza micro-sono |
| `limiares.bocejo_segundos` | `1.0` | Duração de MAR alto que caracteriza bocejo |
| `limiares.perclos_p80_abertura` | `0.20` | Abertura abaixo da qual o olho conta como fechado no P80 |
| `qualidade.minima` | `0.5` | Score abaixo do qual o frame é descartado |
| `qualidade.jitter_max_rel` | `0.02` | Tremor (relativo ao tamanho do rosto) que zera a estabilidade |
| `qualidade.continuidade_frames` | `30` | Janela usada no componente de continuidade |
| `perfil.diretorio` | `perfis` | Onde os perfis são gravados |
| `perfil.peso_historico` | `0.7` | Peso do histórico ao mesclar uma recalibração |
| `perfil.validade_dias` | `30` | Idade a partir da qual o perfil é recalibrado |
| `indice.usar_desvio_piscada` | `true` | Liga o componente de desvio de piscada |
| `indice.bocejos_por_hora_max` | `6.0` | Taxa de bocejos que satura esse componente |
| `indice.microsono_episodios_max` | `3` | Episódios recentes que saturam esse componente |
| `indice.microsono_janela_segundos` | `300` | Janela de memória dos episódios de micro-sono |
| `dataset.calibracao_segundos` | `10.0` | Trecho inicial do vídeo usado para calibrar |
| `dataset.janela_predicao_segundos` | `30.0` | Tamanho da janela de predição |
| `dataset.indice_corte_fadigado` | `50.0` | Índice a partir do qual a janela é `fadigado` |
| `dataset.qualidade_minima_janela` | `0.5` | Qualidade mínima para a janela ser considerada |

Os limiares restantes ficam em `"limiares"` e os da calibração em `"calibracao"`,
descritos nas seções correspondentes. **A legenda na tela lê esses valores do
`config.json`**, não os tem escritos no código: se você mudar `perclos_alerta_pct` para
12, o painel passa a dizer "alerta > 12%" sozinho.

---

## 14-A. Índice de Fadiga composto (`src/indice.py`)

Além do semáforo de três estados (§5), o sistema calcula um índice contínuo de
**0 a 100** com quatro níveis: **BAIXO** (<25), **MODERADO** (25–50), **ALTO**
(50–75) e **CRÍTICO** (≥75).

Cada componente é normalizado dividindo a medida pelo seu próprio limiar de
alerta — 1.0 significa "este indicador sozinho já está no ponto de alerta" — e o
índice é a média ponderada dos componentes **ativos**:

```
indice = 100 × Σ(peso_i × componente_i) / Σ(peso_i ativos)
```

| Componente | Peso | Normalizado por |
|---|---|---|
| `perclos` | 0.35 | PERCLOS P80 / 15 % |
| `microsono` | 0.25 | 1.0 se ativo; senão episódios recentes / 3 |
| `postura` | 0.20 | segundos em postura ruim / 10 s |
| `piscadas` | 0.10 | piscadas por minuto / 25 |
| `bocejos` | 0.10 | bocejos na sessão / 6 |
| `desvio_piscada` | 0.10 | desvio da duração típica do usuário / 100 % |

Normalizar pela soma dos pesos **ativos** é o que permite ligar e desligar
componentes sem reescrever os demais à mão: o `desvio_piscada` só existe depois
que o perfil acumula histórico, e ao entrar ele rebalanceia os outros sozinho
(verificado: 35,0 sem o componente → 40,9 com ele).

Nenhum componente satura o índice sozinho, por escolha de projeto: micro-sono
ativo leva o índice a 25 se todo o resto estiver zerado. O alerta imediato de
micro-sono continua sendo emitido em paralelo, sem depender do índice.

**Os pesos default não são derivados de dados** — são uma hipótese que prioriza
PERCLOS e micro-sono por serem os indicadores mais consolidados na literatura.
Ajustá-los com base na validação é um resultado esperado do TCC.

Verificação: `python src/indice.py --autoteste` (7 casos, cobrindo cada nível e
as bordas).

## 14-B. Qualidade do sinal (`src/qualidade.py`)

Nem todo frame em que o MediaPipe devolve landmarks é confiável. Cada frame
recebe um score 0–1, média ponderada de quatro componentes:

| Componente | Peso | O que mede |
|---|---|---|
| `estabilidade` | 0.30 | tremor dos pontos-chave entre frames, normalizado pelo tamanho do rosto |
| `brilho` | 0.25 | quanto o brilho está dentro da faixa adequada |
| `enquadramento` | 0.25 | se a caixa do rosto encosta nas bordas do quadro |
| `continuidade` | 0.20 | fração dos últimos 30 frames com rosto detectado |

Frames com score abaixo de `qualidade.minima` (**0.5**) são **descartados das
métricas** — não entram no PERCLOS, nas piscadas nem no índice — e a tela mostra
o aviso discreto "sinal ruim ... métricas pausadas". A telemetria registra
`qualidade_media` e `pct_frames_descartados` por intervalo.

Isso existe porque números errados são piores que números ausentes: nos
dados-piloto, luz baixa produziu 0 piscadas em 24 min e o reflexo dos óculos
produziu PERCLOS de 99 % com 94 piscadas/min. Ambos teriam contaminado a matriz
de confusão da validação. Custo medido: **0,45 ms/frame** (p95 0,69 ms).

## 14-C. Perfil por usuário (`src/perfil.py`)

Executar com `--usuario <apelido>` carrega a linha de base salva em
`perfis/<apelido>.json` e **pula a calibração**. A tecla `c` recalibra e atualiza
o perfil por média ponderada — **70 % histórico, 30 % novo** — para que uma
calibração feita em condições ruins não jogue a linha de base fora.

O perfil guarda: `ear_base`, `ear_limiar`, `pitch_neutro`, `roll_neutro`,
`piscada_mediana_s`, data da última calibração e nº de sessões. Perfis com mais de
`perfil.validade_dias` (**30**) são recalibrados automaticamente.

**LGPD:** guarda apenas um apelido escolhido pelo usuário e números derivados —
nenhum dado pessoal, nenhuma imagem, nada que identifique a pessoa fora deste
sistema. `perfis/` está no `.gitignore`; apagar o arquivo apaga o histórico.

## 14-D. Validação com bases públicas

`src/avaliacao/rodar_dataset.py` processa um vídeo de arquivo sem HUD, derivando
os timestamps do **FPS do vídeo** e não do relógio — essencial para que as
métricas por tempo meçam o tempo do sujeito filmado, e não o de processamento.
`src/avaliacao/avaliar_dataset.py` cruza as predições com os rótulos e produz a
matriz de confusão. Procedimento completo em [`docs/datasets.md`](docs/datasets.md).

## 15. Privacidade (LGPD)

Nada do que aparece na tela é gravado.

- Os frames existem **apenas em RAM** e são descartados no frame seguinte.
- O HUD desenha sobre o frame em memória, que vai direto para `cv2.imshow` e morre.
- **Não há nenhuma chamada de `cv2.imwrite`, `VideoWriter` ou envio de imagem** no
  caminho de execução do sistema.
- Persistem exclusivamente **índices numéricos**: EAR, MAR, PERCLOS, piscadas/min,
  bocejos, micro-sono (0/1), pitch, roll, latência e brilho médio.
- A senha do MySQL vem de variável de ambiente (`TCC_DB_SENHA`), nunca do arquivo de
  configuração.
- O consentimento é solicitado na primeira execução e registrado em
  `consentimento.flag`. Apagar esse arquivo faz o termo ser apresentado de novo.

---

## 16. Onde cada coisa está no código

| Elemento | Arquivo |
|---|---|
| Desenho do HUD, `nivel_fadiga`, brilho | `src/hud.py` |
| Loop principal, regras de alerta, teclas | `src/main.py` |
| EAR, MAR, PERCLOS, piscadas, micro-sono, bocejo, calibração | `src/metricas.py` |
| Postura (solvePnP), ângulos de Euler | `src/postura.py` |
| Face Mesh (478 landmarks) | `src/deteccao_face.py` |
| Medição e estatísticas de latência | `src/latencia.py` |
| Alertas, cooldown, MQTT | `src/alertas.py` |
| Telemetria CSV/MySQL | `src/armazenamento.py` |
| Tabela do banco | `db/schema.sql` |
| Figuras e tabela-resumo da monografia | `src/avaliacao/relatorio.py` |
| Ground truth e matriz de confusão | `src/avaliacao/anotador.py`, `src/avaliacao/validacao.py` |
| Todos os parâmetros | `config.json` |
