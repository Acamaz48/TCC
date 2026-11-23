# Detalhamento do `src/main.py`

O `src/main.py` é o **ponto de entrada e o laço principal** do monitor de fadiga por visão computacional. Ele não implementa nenhum algoritmo de detecção sozinho: liga os módulos do projeto num pipeline executado a cada quadro da webcam.

```
captura → Face Mesh → qualidade → métricas (EAR/MAR/postura) → índice → alertas → telemetria → HUD
```

Meta de desempenho: **≤ 50 ms por quadro**, medida pelo `MedidorLatencia`.

---

## 1. Como executar

```bash
python src/main.py                    # pergunta o apelido no terminal
python src/main.py --usuario arthur   # carrega o perfil salvo e pula a calibração
python src/main.py --anonimo          # não usa nem grava perfil
```

| Argumento   | Efeito |
|-------------|--------|
| `--usuario` | Apelido do perfil. Se o perfil existir e estiver calibrado, a calibração é dispensada. |
| `--anonimo` | Desliga os perfis: o usuário vira `"anonimo"` e nada é gravado em `perfis/`. |

---

## 2. Módulos que o `main.py` orquestra

| Módulo | O que fornece | Papel no laço |
|--------|---------------|---------------|
| `deteccao_face.DetectorFacial` | Landmarks faciais (MediaPipe Face Mesh) | Encontra o rosto em cada quadro |
| `qualidade.AvaliadorQualidade` | `avaliar()` → `{"utilizavel": ...}` | Descarta quadros ruins antes de calcular as métricas |
| `metricas` | `calcular_ear`, `calcular_mar`, `CalibradorEAR`, `MonitorFadiga` | Abertura dos olhos, bocejo, piscadas, PERCLOS, microssono |
| `postura` | `estimar_angulos`, `MonitorPostura` | Pitch/roll/yaw da cabeça e postura cervical ruim sustentada |
| `indice.calcular` | Índice de fadiga consolidado | Combina métricas, postura e desvio de piscada |
| `alertas.GerenciadorAlertas` | `emitir()` com controle de repetição | Dispara alertas (devolve `True` quando o alerta é efetivamente emitido) |
| `armazenamento.Telemetria` | `registrar()` | Grava periodicamente os dados numéricos da sessão |
| `latencia.MedidorLatencia` | `inicio()`, `fim()`, `estatisticas()` | Mede o tempo de processamento por quadro e estima o FPS |
| `perfil` | `Perfil`, `obter_usuario` | Linha de base individual (EAR, postura neutra, duração de piscada) |
| `hud` | `HUD`, `medir_brilho`, `classificar_brilho` | Todo o desenho na tela e a medição de iluminação |

Todo o desenho de tela fica em `src/hud.py`. O `main.py` só monta um dicionário de estado e chama `hud.desenhar()`, o que permite desligar a interface inteira num único ponto (modo headless, por exemplo num Raspberry Pi).

---

## 3. Funções auxiliares

### `carregar_config()`
Lê o `config.json` da raiz do projeto. Câmera, limiares, calibração, HUD, telemetria, LGPD, perfil e índice vêm todos daí.

### `_texto_consentimento(usuario)`
Monta o termo de consentimento de uso de imagem (LGPD) exibido no terminal. O termo explica:
- **para que** a imagem é usada: EAR/PERCLOS, piscadas, bocejos (MAR) e postura cervical, com finalidade acadêmica;
- **como a LGPD é atendida**: nenhum quadro é gravado (minimização, art. 6º, III); só persistem índices numéricos ligados a um apelido; o consentimento é revogável (art. 8º, §5º);
- **o que acontece com cada resposta**: *sim* mostra o rosto normalmente; *não* mostra o rosto **borrado**, e o monitoramento continua igual.

### `borrar_rosto(frame, landmarks, margem=0.25)`
Modo de privacidade. Calcula a caixa delimitadora dos landmarks, aumenta 25% de margem e aplica um `GaussianBlur` forte (71×71) nessa região. **Se nenhum rosto for detectado, borra o quadro inteiro**, para que o rosto não apareça nos quadros em que a detecção falha. Isso afeta **apenas a exibição**: as métricas já foram calculadas antes, sobre o quadro original.

### `obter_consentimento(cfg, usuario, perfil) -> bool`
Decide se o rosto pode ser exibido. Ordem de verificação:
1. `lgpd.exigir_consentimento = false` → `True` (não pergunta).
2. O perfil já tem decisão registrada (`consentimento_em`) → reutiliza `consentimento_imagem`.
3. Modo anônimo e já existe `consentimento.flag` → `True`.
4. Caso contrário, mostra o termo e pergunta até receber `s/sim` ou `n/nao/não`.

Onde a decisão fica registrada:
- **Com perfil**: no perfil, com data e hora (sim ou não). Não é perguntada de novo.
- **Anônimo**: apenas o *sim* é gravado em `consentimento.flag`. O *não* vale só para a sessão atual.

### `novo_calibrador(cfg)`
Cria um `CalibradorEAR` com `ear_segundos`, `ear_amostras_minimas` e `fator_limiar` da seção `calibracao`. Também é chamado quando o usuário aperta **`c`** para recalibrar.

### `aplicar_perfil(perfil, cal, monitor, postura)`
Injeta a linha de base salva (EAR base/limiar e pitch/roll neutros) no calibrador, no monitor de fadiga e no monitor de postura. Com isso, a calibração da sessão é dispensada.

---

## 4. Fluxo da função `main()`

### 4.1 Inicialização

1. **Argumentos e configuração**: lê a linha de comando e o `config.json`.
2. **Perfil do usuário** (o apelido vem **antes** do consentimento):
   - define se perfis estão em uso (`perfil.habilitado` e não `--anonimo`);
   - obtém o apelido (`obter_usuario`, interativo se necessário);
   - carrega o perfil de `perfis/`;
   - se o perfil passou da **validade** (`validade_dias`, padrão 30), apaga `ear_base`/`ear_limiar` para forçar a recalibração;
   - se não existe perfil, cria um novo.
3. **Consentimento LGPD**: chama `obter_consentimento`. Se for negado, registra no log que o rosto será borrado. A decisão é **salva no perfil imediatamente**, para não se perder se a sessão cair.
4. **Câmera**: abre `cv2.VideoCapture` com índice, largura, altura e FPS do config. Se não abrir, sai com **código 1**.
5. **Componentes**: instancia o detector, o monitor de fadiga, o monitor de postura, o calibrador, o avaliador de qualidade, o medidor de latência, os alertas, a telemetria (com `sessao_id` aleatório de 8 caracteres hexadecimais) e o HUD.
6. **Perfil calibrado**: se existir, aplica a linha de base e registra os valores no log. A calibração é pulada.
7. **Parâmetros do laço**: `mostrar_janela`, intervalo de amostragem do brilho (padrão a cada 15 quadros), faixas de brilho, intervalo da telemetria.

### 4.2 Laço principal (por quadro)

| Etapa | O que acontece |
|-------|----------------|
| **Captura** | `cap.read()`. Se falhar, registra o erro e encerra o laço. |
| **Latência** | `medidor.inicio()` marca o começo do processamento do quadro. |
| **Face Mesh** | `detector.processar(frame)` devolve os landmarks ou `None`. |
| **Iluminação** | A cada `intervalo_brilho` quadros (não em todos, para economizar), mede o brilho médio e o classifica (baixa / adequada / alta). |
| **Qualidade do sinal** | `qualidade.avaliar(...)` roda **antes** das métricas: um quadro ruim é descartado em vez de contaminar o PERCLOS, as piscadas e o índice. |
| **Métricas** | Só se houver rosto **e** o quadro for utilizável: calcula EAR, MAR e ângulos da cabeça, e envia o EAR ao HUD (gráfico). |
| ↳ *Calibrando* | Enquanto não há limiar, alimenta o calibrador de EAR e coleta amostras de postura neutra. Quando o limiar fica pronto, define a base no monitor, consolida a postura neutra e registra os valores no log. |
| ↳ *Monitorando* | `monitor.atualizar()` gera as métricas de fadiga (`m`) e `postura.atualizar()` gera a postura (`p`). Com perfil, calcula também o **desvio da duração da piscada** em relação à mediana pessoal. |
| **Índice** | `calcular_indice(m, p, limiares, cfg_indice, desvio_piscada)` produz o índice de fadiga consolidado. |
| **Alertas** | Ver a tabela abaixo. |
| **Latência** | `medidor.fim()` devolve `lat_ms` do quadro. |
| **Telemetria** | A cada `intervalo_registro_segundos`, grava métricas, postura, latência, brilho, índice, qualidade média, % de quadros descartados e desvio de piscada. Depois zera o acumulado de qualidade. |
| **Interface** | No modo headless, pula para o próximo quadro. Caso contrário: borra o rosto se não houver consentimento, monta o dicionário de estado, chama `hud.desenhar()` e exibe a janela *"Monitor de Fadiga - TCC"*. |
| **Teclado** | `q` sai · `c` recalibra · `h` liga/desliga o HUD · `l` alterna a legenda compacta/detalhada. |

#### Regras de alerta (objetivo específico 3)

Avaliadas apenas quando há métricas (`m`), ou seja, depois da calibração. Quando o `GerenciadorAlertas` aceita a emissão, um **banner** também é acionado no HUD.

| Tipo | Condição | Mensagem do banner |
|------|----------|--------------------|
| `microsono` | `m["microsono"]` verdadeiro | PAUSA RECOMENDADA: sinal de microssono |
| `perclos` | `perclos_p80 ≥ perclos_alerta_pct` | PAUSA RECOMENDADA: fadiga ocular (PERCLOS) |
| `piscadas` | `piscadas_por_min > piscadas_min_alerta` | ATENÇÃO: frequência de piscadas elevada |
| `postura` | `p["alerta_postura"]` (postura ruim sustentada) | ATENÇÃO: ajuste a postura cervical |

Cada alerta leva um contexto numérico (EAR, PERCLOS, piscadas/min ou pitch/roll) para registro.

#### Estado enviado ao HUD

`m`, `p`, `landmarks`, `latencia_ms`, `fps`, `luz` (classe e valor), `calibrando`, `progresso` da calibração, `sessao_s` (tempo de sessão), `ear_limiar`, `qualidade`, `indice`, `usuario`, `desvio_piscada_pct`.

### 4.3 Encerramento (`finally`)

Executado sempre, seja ao sair com `q`, por falha de captura ou por `Ctrl+C`:

1. **Atualização do perfil**: só acontece se **esta sessão realmente calibrou** (limiar e base definidos). Os novos valores (EAR base/limiar, pitch/roll neutros, mediana da duração de piscada) são combinados com o histórico usando `peso_historico` (padrão 0,7), e o perfil é salvo.
2. Registra no log as estatísticas finais de latência.
3. Libera a câmera, fecha as janelas do OpenCV, o detector, os alertas e a telemetria.
4. Retorna `0` (`raise SystemExit(main())`).

---

## 5. Privacidade by design (LGPD)

- Os quadros existem **apenas em RAM** e são descartados após o processamento. Nenhuma imagem ou vídeo é gravado ou transmitido.
- Persistem somente **vetores numéricos e índices** (telemetria) e um **perfil** com apelido e números derivados.
- O consentimento controla **só a exibição** do rosto. Com recusa, a janela mostra o rosto borrado, ou o quadro inteiro borrado se a detecção falhar. O monitoramento funciona da mesma forma nos dois casos.
- A revogação é feita apagando o perfil em `perfis/` (ou o `consentimento.flag` no modo anônimo).

---

## 6. Decisões de projeto relevantes

- **Qualidade antes das métricas**: quadros ruins não entram no cálculo, o que evita falsos positivos de piscada e PERCLOS inflado.
- **Calibração individual com reaproveitamento**: o limiar de EAR varia de pessoa para pessoa. O perfil evita recalibrar a cada sessão e expira após `validade_dias`.
- **Brilho amostrado**: medido a cada N quadros para não pesar na meta de 50 ms.
- **Interface desacoplada**: com `hud.habilitado = false`, o laço não desenha nada e roda em modo headless (base para a futura execução em dispositivos de borda, como o Raspberry Pi).
- **Perfil só é regravado se houve calibração**: uma sessão que apenas reutilizou o perfil não o sobrescreve.
- **Robustez no encerramento**: o bloco `try/finally` garante que os recursos sejam liberados e o perfil salvo mesmo com `Ctrl+C`.
