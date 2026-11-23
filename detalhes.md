# Detalhamento da interface e dos cálculos

Referência do **Monitor de Fadiga** (TCC — Engenharia de Computação, IBMEC): o que
aparece na tela, como cada número é calculado, quando cada alerta dispara e o que
já foi medido. Tudo foi extraído do código; se houver divergência, **o código é a
verdade** e este texto deve ser corrigido. Os valores entre parênteses são os
padrões do `config.json` (lista completa no §12).

---

## 1. Mapa da tela

O mapa da tela, com a indicação da seção que explica cada elemento, está no
[README](README.md#a-tela). Todo o desenho vive em `src/hud.py`; o `main.py` só
monta o estado e chama `hud.desenhar(frame, estado)`.

---

## 2. Olhos

### 2.1 EAR — Eye Aspect Ratio

Razão entre altura e largura do olho: quando a pálpebra desce, a razão despenca.

```
EAR = ( |p2 − p6| + |p3 − p5| ) / ( 2 × |p1 − p4| )
```

`p1`/`p4` são os cantos; `p2–p6` e `p3–p5`, as duas medidas verticais. Distâncias
em **pixels** (coordenadas normalizadas × tamanho do frame). O valor exibido é a
**média dos dois olhos**; largura zero devolve 0.0 em vez de dividir por zero.

| Olho | Índices `[p1, p2, p3, p4, p5, p6]` (Face Mesh, 478 pontos) |
|---|---|
| Esquerdo | `362, 385, 387, 263, 373, 380` |
| Direito | `33, 160, 158, 133, 153, 144` |

**Calibração pessoal.** O EAR absoluto varia entre pessoas (formato do olho,
óculos, distância), então o limiar é derivado de cada usuário:

```
limiar = mediana(EAR com olhos abertos durante 10 s) × fator_limiar (0,75)
```

A **mediana** ignora as piscadas da coleta; a média não. Com menos de 30 amostras
ao fim dos 10 s (rosto fora de quadro, luz ruim), a coleta recomeça do zero e a
barra volta a 0 %. O `ear_default` (0,22) só vale até a calibração terminar. Na
tela, "fechado abaixo de 0.182" mostra o limiar **calibrado**, não um valor fixo.

**Suavização e histerese.** O EAR passa por média móvel exponencial
(`ear_ema_alfa` 0,4), e a transição tem banda morta: fecha em `limiar` e só reabre
acima de `limiar × 1,08` (`ear_histerese_fator`). Sem isso, um EAR oscilando no
limiar vira uma cascata de falsas piscadas — nos dados-piloto, PERCLOS de 99 %
coexistiu com 94 piscadas/min. Teste de regressão: 10 s de EAR tremendo ±0,004 no
limiar produzem **0 piscadas**.

### 2.2 PERCLOS — duas versões em paralelo

Fração do tempo recente com os olhos fechados; a métrica de fadiga ocular mais
consolidada na literatura, por medir um estado sustentado e não um evento.

- **`perclos_p80`** (definição Wierwille / FHWA) — usa a abertura relativa
  `abertura = limita(EAR_suave / EAR_base, 0, 1)` e conta o tempo com
  `abertura < 0,20`, ou seja, olho **≥ 80 % fechado**. Janela de 60 s, alerta em
  15 %. É a que alimenta alertas, semáforo e Índice de Fadiga.
- **`perclos_simples`** — tempo com EAR abaixo do limiar de piscada. Mantida só
  para comparação na monografia (também gravada como `perclos_pct` no CSV).

**Não são intercambiáveis.** O limiar de piscada equivale a `abertura < 0,75`; o
P80 exige `abertura < 0,20`:

| abertura | 1,00 | 0,80 | 0,60 | 0,40 | 0,25 | 0,18 | 0,10 |
|---|---|---|---|---|---|---|---|
| `perclos_p80` | 0 % | 0 % | 0 % | 0 % | 0 % | 100 % | 100 % |
| `perclos_simples` | 0 % | 0 % | 100 % | 100 % | 100 % | 100 % | 100 % |

Olhos semicerrados saturam o simples sem mover o P80: o sistema ficou **mais
conservador**. Se a validação mostrar revocação baixa, ajuste
`perclos_p80_abertura` (ex.: 0,20 → 0,30), não `perclos_alerta_pct`.

Ambas somam o **intervalo real entre amostras**, não a contagem de frames: com FPS
instável, contar frames superestimaria os trechos processados mais rápido.

### 2.3 Piscadas e micro-sono

```
fechamento com 0 < duração < 0,5 s   → +1 piscada   (contador dos últimos 60 s)
olhos fechados continuamente ≥ 0,5 s → micro-sono   (microsono_segundos)
```

Assim um micro-sono nunca é contado como piscada. Alerta de piscadas acima de
25/min. A **mediana da duração** das piscadas (publicada a partir de 5 piscadas)
alimenta o perfil (§10.3): a duração cresce com a fadiga, e comparar com a típica
*da própria pessoa* é mais sensível que com um valor de tabela.

O micro-sono não tem linha própria: aparece no EAR vermelho, no semáforo, no
índice e no banner. Os episódios dos últimos 5 min ficam guardados para o índice,
para a fadiga acumulada não sumir quando o usuário reabre os olhos.

**Limiares em segundos, não em frames.** Verificado: a 15, 30 e 147 fps o
micro-sono dispara na mesma duração real (0,50–0,53 s, dentro de um frame).

---

## 3. Boca — MAR e bocejos

Análogo do EAR para a boca (contribuição original deste TCC):

```
MAR = ( |a↑−a↓| + |b↑−b↓| + |c↑−c↓| ) / ( 2 × |canto_esq − canto_dir| )
```

Três pares verticais, para não depender de um único landmark instável; a
normalização pela largura torna o valor independente da distância à câmera.

| Papel | Cantos | Par 1 | Par 2 | Par 3 |
|---|---|---|---|---|
| Índices | `61` / `291` | `81` / `178` | `13` / `14` | `311` / `402` |

**Bocejo:** MAR > 0,60 por ≥ 1,0 s contínuo. Uma trava impede recontar o mesmo
bocejo até o MAR voltar abaixo do limiar; o contador é cumulativo na sessão.
Diferente do EAR, o limiar do MAR **não é calibrado** (ver §11, limitação 4).

---

## 4. Postura cervical

Orientação 3D da cabeça por `cv2.solvePnP` (contribuição original): dado um modelo
3D genérico de rosto e os pontos 2D na imagem, resolve a rotação da cabeça.

| Ponto | Landmark | Modelo 3D (mm) |
|---|---|---|
| Ponta do nariz | `1` | `(0, 0, 0)` |
| Queixo | `152` | `(0, −63.6, −12.5)` |
| Canto do olho esq. / dir. | `263` / `33` | `(∓43.3, 32.7, −26.0)` |
| Canto da boca esq. / dir. | `291` / `61` | `(∓28.9, −28.9, −24.1)` |

**Câmera assumida:** focal = largura do frame, centro óptico no centro, sem
distorção (a webcam não foi calibrada). Serve para detectar *variação*; os ângulos
absolutos têm viés, por isso os ângulos são **relativos à postura neutra** medida
na calibração e guardada no perfil. Euler por `cv2.Rodrigues` + `arctan2`, com
tratamento de *gimbal lock*.

- **Pitch** — inclinação frontal (positivo = cabeça caindo para frente).
- **Roll** — inclinação lateral.
- **Yaw** — calculado, mas não usado em regra nem exibido.

```
postura_ruim   = |pitch| > 20°  OU  |roll| > 15°
alerta_postura = postura_ruim contínua por ≥ 10 s   (um frame bom zera o cronômetro)
```

---

## 5. Semáforo e Índice de Fadiga

### 5.1 Semáforo (canto superior direito)

Círculo com **rótulo sempre visível** — a cor nunca comunica sozinha (daltonismo,
capturas em preto e branco). A regra é a função pura `nivel_fadiga`
(`src/hud.py`), testável e citável na monografia.

| Estado | Rótulo | Condição (basta uma) |
|---|---|---|
| 🔴 | `PAUSA` | micro-sono **ou** PERCLOS P80 ≥ 15 % **ou** alerta de postura |
| 🟡 | `ATENCAO` | PERCLOS P80 ≥ 7,5 % **ou** ≥ 2 bocejos **ou** postura ruim ainda sem alerta |
| 🟢 | `OK` | nenhuma das anteriores |
| ⚪ | `SEM ROSTO` | nenhum rosto no frame (decidido no desenho, não na função) |

Verificação: `uv run src/hud.py --autoteste` (10 casos, incluindo as bordas).

### 5.2 Índice de Fadiga composto (`src/indice.py`)

Índice contínuo **0–100**: **BAIXO** (<25), **MODERADO** (25–50), **ALTO** (50–75),
**CRÍTICO** (≥75). Cada componente é a medida dividida pelo seu limiar de alerta
(1,0 = "sozinho já está no ponto de alerta"), e o índice é a média ponderada dos
componentes **ativos**:

```
indice = 100 × Σ(peso_i × componente_i) / Σ(peso_i ativos)
```

| Componente | Peso | Normalizado por |
|---|---|---|
| `perclos` | 0,35 | PERCLOS P80 / 15 % |
| `microsono` | 0,25 | 1,0 se ativo; senão episódios recentes / 3 |
| `postura` | 0,20 | segundos em postura ruim / 10 s |
| `piscadas` | 0,10 | piscadas por minuto / 25 |
| `bocejos` | 0,10 | bocejos na sessão / 6 |
| `desvio_piscada` | 0,10 | desvio da duração típica do usuário / 100 % |

Dividir pelos pesos **ativos** deixa ligar e desligar componentes sem reescrever os
outros: o `desvio_piscada` só existe quando o perfil tem histórico e, ao entrar,
rebalanceia o resto (verificado: 35,0 sem ele → 40,9 com ele). Nenhum componente
satura o índice sozinho (micro-sono isolado = 25); o alerta imediato de micro-sono
segue em paralelo. Sem rosto, o índice fica **sem sinal** (ausência de dado não é
ausência de fadiga).

**Os pesos não são derivados de dados** — são uma hipótese que prioriza PERCLOS e
micro-sono, os indicadores mais consolidados. Ajustá-los com a validação é um
resultado esperado do TCC. Verificação: `uv run src/indice.py --autoteste` (7 casos).

**Alarme sonoro** (`src/som.py`). Na transição para ALTO toca um bip-bip único. Em
CRÍTICO o alarme **escala com o tempo**, com um som diferente em cada degrau:

| Degrau | Tempo em CRÍTICO | Som | Repete a cada |
|---|---|---|---|
| 1 | ao entrar | dois tons descendo | 30 s |
| 2 | 20 s | três bipes agudos | 15 s |
| 3 | 45 s | rajada rápida de bipes | 8 s |
| 4 | 90 s | sirene de dois tons | 4 s |

Sair do CRÍTICO por até 5 s não zera a contagem (índice oscilando em torno de 75
não reinicia a escalada). Reentrar no CRÍTICO dentro de 60 s
(`cooldown_segundos`) não repete o som de entrada, mas a escalada continua
contando. O banner mostra o degrau ("ALARME 3/4 — Índice CRÍTICO há 47 s").
Verificação: `uv run src/som.py` (23 casos numa linha do tempo simulada).

---

## 6. Alertas e banner

| Tipo | Dispara quando | Mensagem na tela |
|---|---|---|
| `microsono` | micro-sono ativo | PAUSA RECOMENDADA — sinal de micro-sono |
| `perclos` | PERCLOS P80 ≥ 15 % | PAUSA RECOMENDADA — fadiga ocular (PERCLOS) |
| `piscadas` | piscadas/min > 25 | ATENÇÃO — frequência de piscadas elevada |
| `postura` | alerta de postura ativo | ATENÇÃO — ajuste a postura cervical |

Cada alerta emitido aparece no log, toca um bip curto e, se houver broker, vai
para o MQTT. **Cooldown de 120 s por tipo** (`GerenciadorAlertas.COOLDOWN_S`);
tipos diferentes têm cronômetros independentes. O banner (4 s) só aparece quando
`emitir()` devolve `True`, então tela, broker e log mostram exatamente os mesmos
eventos.

---

## 7. Enquadramento, gráfico e calibração

- **Enquadramento** — caixa de todos os landmarks (margem 12 px) **na cor do
  semáforo**, e caixas azuis fixas nos pontos que alimentam o EAR e o MAR (úteis
  para diagnosticar detecção ruim). Pontos individuais são opcionais
  (`desenhar_landmarks`, +0,04 ms).
- **Mini-gráfico do EAR** — últimos 10 s, com o limiar calibrado tracejado; a
  escala sempre inclui o limiar. Cada piscada é um vale cruzando a linha: o jeito
  mais direto de ver se a detecção funciona. É o elemento mais caro do HUD
  (1,6 ms de ~4,9 ms).
- **Barra de calibração** — `progresso = min(1, (agora − início) / 10 s)`; volta a
  zero se a coleta reiniciar.

---

## 8. Ambiente e sistema

**Iluminação.** A metodologia compara **300–500 lux** com **100–150 lux**, então a
luz é registrada com cada amostra (`brilho_medio`):

```
brilho = média( cinza( frame[::4, ::4] ) )   → 0 a 255, medido a cada 15 frames
```

Classes: `BAIXA` < 80 ≤ `ADEQUADA` ≤ 180 < `ALTA`. **Não é lux**: depende do ganho
automático da webcam e da cena. Serve para comparar condições no mesmo setup; nas
sessões, anote o lux do luxímetro e correlacione.

**Latência.** `time.perf_counter` do fim da captura ao fim do processamento
(brilho → Face Mesh → EAR → MAR → PERCLOS/piscadas/micro-sono → postura → regras).
**Não inclui** captura, desenho do HUD nem `imshow`: é métrica de processamento.
Estatísticas numa janela de 900 amostras (~30 s). Requisito: **50 ms/frame**.

Medido (PC, 1280×720, 40 frames reais, 6 repetições; média / p95):

| Configuração | HUD isolado | Processamento |
|---|---|---|
| HUD completo, legenda detalhada | 4,89 / 6,16 ms | 6,7 / 8,6 ms |
| HUD completo, legenda compacta | 3,80 / 4,89 ms | 6,5 / 8,5 ms |
| sem `grafico_ear` | 2,94 / 3,21 ms | 6,9 / 9,2 ms |
| com `desenhar_landmarks` | 4,93 / 6,26 ms | 6,6 / 9,0 ms |
| HUD desligado | 0 ms | 6,6 / 8,0 ms |

**Total por frame ≈ 11,5 ms** com tudo ligado (menos de ¼ do orçamento). Na
monografia, deixe claro qual coluna está sendo citada.

**FPS** = `1000 / latência média`: é o que o processamento sustentaria, não a taxa
de exibição (limitada pela webcam, 30 fps). Por isso pode aparecer "147 fps".
**Cronômetro** usa `time.monotonic()`, imune a ajustes do relógio.

---

## 9. Teclas

| Tecla | Ação |
|---|---|
| `q` | Encerra (fecha câmera, MQTT e telemetria) e oferece abrir o relatório |
| `c` | Recalibra EAR e postura neutra — ao trocar de usuário, óculos ou posição |
| `p` | Liga/desliga o borrão do rosto (só para quem consentiu; quem recusou fica borrado) |
| `h` | Liga/desliga o HUD (para comparar latência na mesma sessão) |
| `l` | Alterna legenda detalhada / painel compacto |

Uma **mini-legenda** no canto direito, abaixo do semáforo, lista as teclas com o
estado atual de cada alternância ("p privacidade: LIGADA", "h HUD: ligado", "l
legenda: detalhada") e muda na hora em que a tecla é pressionada. Sem
consentimento, mostra "privacidade: SEMPRE LIGADA". Ela continua visível com o HUD
desligado pela tecla `h`, para mostrar como religá-lo (`hud.legenda_teclas`).

Com `hud.habilitado: false` no config não há janela nem teclas; Ctrl+C encerra de
forma limpa. As fontes do OpenCV não têm acentos, então o texto da tela é convertido para
ASCII ("ATENCAO", "Sessao"); logs e MQTT mantêm o português acentuado.

---

## 10. Qualidade, perfil e validação

### 10.1 Qualidade do sinal (`src/qualidade.py`)

Cada frame recebe um score 0–1; abaixo de **0,5** ele é **descartado das
métricas** (não entra no PERCLOS, nas piscadas nem no índice) e a tela avisa
"sinal ruim ... métricas pausadas".

| Componente | Peso | O que mede |
|---|---|---|
| `estabilidade` | 0,30 | tremor dos pontos-chave, relativo ao tamanho do rosto (zera em 2 %) |
| `brilho` | 0,25 | quanto o brilho está na faixa adequada |
| `enquadramento` | 0,25 | se o rosto encosta nas bordas do quadro |
| `continuidade` | 0,20 | fração dos últimos 30 frames com rosto |

Números errados são piores que números ausentes: nos pilotos, luz baixa produziu
0 piscadas em 24 min e reflexo de óculos produziu PERCLOS de 99 % com 94
piscadas/min. Custo: **0,45 ms/frame** (p95 0,69 ms). A telemetria registra
`qualidade_media` e `pct_frames_descartados`.

### 10.2 Validação com bases públicas

`src/avaliacao/rodar_dataset.py` processa vídeo sem HUD, com o tempo vindo do **FPS
do vídeo** (e não do relógio), calibra nos primeiros 10 s e prediz em janelas de
30 s (`fadigado` com índice ≥ 50). `avaliar_dataset.py` cruza com os rótulos e gera
a matriz de confusão. Passo a passo em [`docs/datasets.md`](docs/datasets.md).

### 10.3 Perfil por usuário (`src/perfil.py`)

Guarda `ear_base`, `ear_limiar`, `pitch_neutro`, `roll_neutro`,
`piscada_mediana_s`, data da última calibração, nº de sessões e a decisão de
consentimento. Com perfil calibrado, a calibração é **dispensada**. Recalibrar
mescla **70 % histórico, 30 % novo**, para uma calibração ruim não jogar a linha
de base fora; perfis com mais de **30 dias** são recalibrados. Só um apelido e
números — nada que identifique a pessoa fora do sistema. Apagar o arquivo em
`perfis/` apaga o histórico.

---

## 11. Precisão — o que foi e o que não foi medido

**A acurácia do sistema ainda NÃO foi medida. Não cite números de acurácia antes
das sessões anotadas.**

**Já validado:** latência (§8, 100 % das amostras dentro de 50 ms); semáforo e
índice (autotestes); detecção facial em 100 % das amostras de uma sessão real de
42 min.

**Falta:** acurácia, precisão, revocação e F1 exigem *ground truth* — um avaliador
externo marcando o estado real em paralelo. A infraestrutura existe
(`anotador.py`, `validacao.py`), mas nenhuma sessão anotada foi coletada: é a
Etapa D (15 voluntários, 18–40 anos, sessões de 2 h com TCLE).

**Limitações observadas na sessão-piloto de 42 min:**

1. **Inversões do solvePnP** — 49 amostras com `|pitch| > 60°`, ambiguidade de sinal
   do PnP com pontos ruidosos, não movimento real. Falta rejeição de outliers ou
   filtragem temporal.
2. **Viés angular da webcam** — o pitch absoluto ficava em +15 a +20° e o roll em
   +15° (ângulo da câmera). *Mitigado* pela postura neutra da calibração (§4).
3. **Piscadas não detectadas em luz baixa** — 0 piscadas/min em 24 min: os landmarks
   palpebrais respondem pouco e o EAR não cruza o limiar. *Mitigado* pelo descarte
   por qualidade (§10.1), que pausa as métricas em vez de registrar zero.
4. **Bocejos nunca disparam** — zero em 42 min, com MAR chegando a 1,037. Falta um
   teste controlado com bocejos deliberados para separar "limiar errado" de
   "duração errada" (hoje 0,60 por 1,0 s).
5. *Resolvidos:* contagem inflada de piscadas (EMA + histerese, §2.1) e limiares em
   frames (agora em segundos, §2.3).

**Inconsistência conhecida:** piscadas disparam alerta e banner, mas não entram no
semáforo — dá para ver o banner de piscadas com o semáforo verde. (Elas entram no
Índice de Fadiga.)

---

## 12. Parâmetros do `config.json`

A legenda da tela lê os limiares do `config.json`: mudar `perclos_alerta_pct` para
12 faz o painel dizer "alerta > 12 %" sozinho.

| Seção | Chave = padrão | Ver |
|---|---|---|
| `limiares` | `ear_default` 0,22 · `ear_ema_alfa` 0,4 · `ear_histerese_fator` 1,08 | §2.1 |
| | `perclos_janela_segundos` 60 · `perclos_p80_abertura` 0,20 · `perclos_alerta_pct` 15 | §2.2 |
| | `microsono_segundos` 0,5 · `piscadas_min_alerta` 25 | §2.3 |
| | `mar_bocejo` 0,6 · `bocejo_segundos` 1,0 | §3 |
| | `inclinacao_frontal_graus` 20 · `inclinacao_lateral_graus` 15 · `postura_segundos_alerta` 10 | §4 |
| | `latencia_max_ms` 50 | §8 |
| `calibracao` | `ear_segundos` 10 · `ear_amostras_minimas` 30 · `fator_limiar` 0,75 | §2.1 |
| `indice` | `pesos` · `niveis` 25/50/75 · `bocejos_por_hora_max` 6 · `microsono_episodios_max` 3 · `microsono_janela_segundos` 300 · `usar_desvio_piscada` | §5.2 |
| `qualidade` | `minima` 0,5 · `pesos` · `jitter_max_rel` 0,02 · `continuidade_frames` 30 | §10.1 |
| `perfil` | `diretorio` perfis · `peso_historico` 0,7 · `validade_dias` 30 | §10.3 |
| `dataset` | `calibracao_segundos` 10 · `janela_predicao_segundos` 30 · `indice_corte_fadigado` 50 · `qualidade_minima_janela` 0,5 | §10.2 |
| `alarme` | `nivel_minimo` ALTO · `cooldown_segundos` 60 · `repetir_em_critico` (liga a escalada) · `escalonamento_segundos` 0/20/45/90 · `repeticao_segundos` 30/15/8/4 · `tolerancia_saida_segundos` 5 | §5.2 |
| `lgpd` | `exigir_consentimento` · `gravar_frames` false | §13 |
| `camera`, `mqtt`, `banco`, `telemetria` | dispositivo e resolução; broker; MySQL (senha em `TCC_DB_SENHA`); CSV e intervalo de 5 s | — |

**`hud`** — cada elemento pode ser desligado; os custos são os do §8:

| Flag | Padrão | Controla |
|---|---|---|
| `habilitado` | `true` | HUD e janela de vídeo (`false` = sem janela) |
| `painel_lateral` · `semaforo` · `banner_alerta` · `barra_calibracao` | `true` | elementos do §1 |
| `grafico_ear` | `true` | mini-gráfico (1,6 ms) |
| `desenhar_enquadramento` · `desenhar_landmarks` | `true` · `false` | caixas · pontos (+0,04 ms) |
| `legenda_detalhada` | `true` | legenda explicada vs. compacta (+1,1 ms) |
| `aviso_qualidade` | `true` | aviso "sinal ruim" |
| `legenda_teclas` | `true` | mini-legenda das teclas com o estado atual (§9) |
| `janela_redimensionavel` | `true` | janela redimensionável/maximizável; o vídeo acompanha o tamanho mantendo a proporção (~4–5 ms em Full HD, fora da latência medida) |
| `banner_segundos` · `grafico_segundos` · `altura_grafico_px` | 4 · 10 · 120 | tempos e tamanho |
| `intervalo_brilho_frames` · `brilho.baixa_max` · `brilho.adequada_max` | 15 · 80 · 180 | §8 |

---

## 13. Privacidade (LGPD)

- Frames existem **só em RAM** e são descartados no frame seguinte; não há
  `imwrite`, `VideoWriter` nem envio de imagem.
- Persistem só **índices numéricos** (EAR, MAR, PERCLOS, piscadas, bocejos,
  micro-sono, pitch, roll, latência, brilho, índice).
- O **Termo de Consentimento** aparece numa janela após a escolha do apelido; os
  botões só liberam depois de "Li e compreendi". *Não* mantém o monitoramento com
  o rosto **borrado**. A decisão fica no perfil (no modo anônimo, só o aceite vai
  para `consentimento.flag`); apagar o perfil revoga.
- O relatório do fim da sessão mostra só as sessões do próprio usuário.
- Senha do MySQL só por variável de ambiente (`TCC_DB_SENHA`).

---

## 14. Onde cada coisa está no código

| Elemento | Arquivo |
|---|---|
| Loop principal, regras de alerta, teclas | `src/main.py` |
| EAR, MAR, PERCLOS, piscadas, micro-sono, bocejo, calibração | `src/metricas.py` |
| Postura (solvePnP) | `src/postura.py` |
| Face Mesh | `src/deteccao_face.py` |
| Índice de Fadiga | `src/indice.py` |
| Qualidade do sinal | `src/qualidade.py` |
| HUD, `nivel_fadiga`, brilho | `src/hud.py` |
| Janelas (apelido, termo, fim de sessão) e texto do termo | `src/janelas.py`, `src/consentimento.py` |
| Perfil e saneamento do apelido | `src/perfil.py`, `src/parsers.py` |
| Objetos de dados (DTOs) | `src/dto/` |
| Alertas e som | `src/alertas.py`, `src/som.py` |
| Latência | `src/latencia.py` |
| Telemetria CSV/MySQL | `src/armazenamento.py`, `db/schema.sql` |
| Relatório, painel HTML, validação | `src/avaliacao/` |
| Parâmetros | `config.json` |
