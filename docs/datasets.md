# Validação com bases públicas de sonolência

Este documento explica como validar o Monitor de Fadiga contra datasets públicos,
obtendo matriz de confusão, acurácia, precisão, revocação e F1-score **sem
depender das sessões presenciais com voluntários**.

Isso não substitui a Etapa D do cronograma — mede coisas diferentes. O dataset
mede o detector contra rótulos de terceiros, em condições de gravação que não são
as suas. As sessões presenciais medem o sistema no contexto de uso real, com o
seu equipamento e a sua iluminação. **A monografia fica mais forte com as duas**,
e a validação por dataset pode ser feita agora, antes de recrutar voluntários.

> **Nenhuma base é baixada automaticamente.** Todas exigem cadastro e aceite de
> termo de uso. Baixe manualmente e coloque em `datasets/`, que está no
> `.gitignore` — vídeos de terceiros não entram no repositório do TCC.

---

## Estrutura de pastas esperada

```
tcc-fadiga/
├── datasets/                 (no .gitignore — não versionar)
│   ├── uta-rldd/
│   │   ├── 01/  0.mp4  5.mp4  10.mp4
│   │   ├── 02/  0.mp4  5.mp4  10.mp4
│   │   └── ...
│   ├── nthu-ddd/
│   └── yawdd/
└── docs/datasets/            (saídas: telemetria_*.csv, predicoes_*.csv)
```

---

## As três bases

### UTA-RLDD — *Real-Life Drowsiness Dataset* (recomendada para começar)

A mais adequada ao escopo deste TCC: são vídeos de **webcam**, gravados pelos
próprios participantes em ambiente doméstico, exatamente a condição de uso do
sistema. 60 participantes × 3 vídeos de ~10 min = cerca de 30 h.

- **Rótulos:** por vídeo inteiro, em três níveis — `0` alert, `5` low vigilant,
  `10` drowsy (nos nomes de arquivo o dígito aparece como sufixo).
- **Onde obter:** Universidade do Texas em Arlington, laboratório de pesquisa
  em visão computacional (grupo de Vassilis Athitsos). O acesso é concedido
  mediante formulário de solicitação acadêmica e aceite do termo de uso.
- **Citação:** Ghoddoosian, R.; Galib, M.; Athitsos, V. *"A Realistic Dataset and
  Baseline Temporal Model for Early Drowsiness Detection."* CVPR Workshops, 2019.
- **Licença:** uso exclusivamente acadêmico/pesquisa. Não redistribuir os vídeos.

**Sobre o nível intermediário:** o script de avaliação **descarta** as janelas de
vídeos "low vigilant". Não é conveniência — forçá-las para `alerta` ou `fadigado`
introduziria erro de ROTULAGEM na matriz de confusão, que se confundiria com erro
do detector. Descartar o intermediário é prática usual na literatura que usa esta
base em configuração binária. **Declare na monografia quantas janelas foram
removidas por esse motivo** — o script imprime esse número.

### NTHU-DDD — *Driver Drowsiness Detection Dataset*

Motoristas em simulador, com e sem óculos, incluindo cenas em infravermelho
noturno. Útil para testar o comportamento com **óculos**, que é uma limitação
conhecida deste sistema.

- **Rótulos:** anotação por frame (sonolência, bocejo, piscada, direção do olhar).
- **Onde obter:** Computer Vision Lab, National Tsing Hua University (Taiwan);
  acesso mediante solicitação acadêmica.
- **Citação:** Weng, C.-H.; Lai, Y.-H.; Lai, S.-H. *"Driver Drowsiness Detection
  via a Hierarchical Temporal Deep Belief Network."* ACCV Workshops, 2016.
- **Atenção:** as cenas em infravermelho têm características muito diferentes de
  webcam RGB. Reporte os resultados de IR **separadamente** dos de luz visível,
  ou o número agregado não significará nada.

### YawDD — *Yawning Detection Dataset*

Específica para **bocejo**, que é justamente o detector menos validado deste
projeto — na sessão-piloto de 42 min, zero bocejos foram contados apesar de o MAR
ter atingido 1,037.

- **Rótulos:** por vídeo (normal, falando/cantando, bocejando).
- **Onde obter:** publicada por Abtahi et al. via IEEE DataPort.
- **Citação:** Abtahi, S.; Omidyeganeh, M.; Shirmohammadi, S.; Hariri, B.
  *"YawDD: A Yawning Detection Dataset."* ACM Multimedia Systems, 2014.
- **Uso sugerido:** ajustar `mar_bocejo` e `bocejo_segundos` no `config.json`.
  A categoria "falando/cantando" é o teste de **falso positivo** que falta ao
  projeto: boca aberta que não é bocejo.

---

## Como rodar

### 1. Processar um vídeo

```bash
python src/avaliacao/rodar_dataset.py datasets/uta-rldd/01/10.mp4
```

Gera em `docs/datasets/`:
- `telemetria_10.csv` — uma amostra por segundo de vídeo, com todas as métricas
- `predicoes_10.csv` — uma linha por janela de 30 s, com o Índice de Fadiga médio
  e a predição `alerta`/`fadigado`

Opções úteis:

| Opção | Para quê |
|---|---|
| `--limiar-ear 0.21` | pula a calibração automática e usa um limiar fixo |
| `--intervalo 0.5` | amostra a telemetria a cada 0,5 s de vídeo (padrão 1 s) |
| `--rotulo drowsy` | grava o rótulo real junto das predições |
| `--saida pasta/` | muda o diretório de saída |
| `--silencioso` | sem barra de progresso |

Para uma pasta inteira, no PowerShell:

```powershell
Get-ChildItem datasets\uta-rldd -Recurse -Filter *.mp4 | ForEach-Object {
    python src\avaliacao\rodar_dataset.py $_.FullName --silencioso
}
```

### 2. Avaliar contra os rótulos

```bash
# UTA-RLDD: o nível vem do nome do arquivo
python src/avaliacao/avaliar_dataset.py docs/datasets/ --formato uta

# Qualquer outra base, ou anotação própria
python src/avaliacao/avaliar_dataset.py docs/datasets/ --formato csv --rotulos meus_rotulos.csv

# Quando o rótulo já foi gravado com --rotulo
python src/avaliacao/avaliar_dataset.py docs/datasets/ --formato embutido
```

O formato genérico de rótulos é um CSV com quatro colunas:

```csv
video,inicio_s,fim_s,estado
sujeito01.mp4,0,180,alerta
sujeito01.mp4,180,420,fadigado
```

Cada janela de predição recebe o rótulo do intervalo com que **mais se sobrepõe**.
Janelas sem nenhuma sobreposição ficam sem rótulo e são descartadas — um trecho
não anotado não é evidência de nada.

---

## Como o sistema decide `alerta` vs `fadigado`

1. Cada frame produz um Índice de Fadiga 0–100 (`src/indice.py`).
2. As janelas de 30 s (`dataset.janela_predicao_segundos`) recebem a média do
   índice.
3. Média ≥ `dataset.indice_corte_fadigado` (padrão **50**) → `fadigado`.

**O corte de 50 é uma hipótese, não um resultado.** O procedimento correto para a
monografia é varrê-lo (30, 40, 50, 60, 70), registrar precisão e revocação de cada
valor e escolher justificadamente — tipicamente maximizando F1, ou privilegiando
revocação, já que deixar de detectar sonolência é mais custoso que um alarme falso.
Essa curva é, por si só, um resultado do trabalho.

---

## Limitações que devem constar na monografia

1. **Calibração assume sujeito alerta no início.** Os primeiros
   `dataset.calibracao_segundos` do vídeo definem a linha de base do EAR. Num
   vídeo rotulado como "drowsy" desde o primeiro segundo, essa premissa é falsa e
   a base sai contaminada. Contorno: `--limiar-ear` com um valor derivado do
   vídeo "alert" do mesmo sujeito.

2. **Granularidade dos rótulos.** O UTA-RLDD rotula o vídeo inteiro, mas as
   predições são por janela de 30 s. Toda janela herda o rótulo do vídeo, o que
   significa que trechos alertas dentro de um vídeo "drowsy" contam como erro do
   detector quando podem ser acerto. Isso **subestima** o desempenho real.

3. **Condições de captura são do dataset, não suas.** Resolução, iluminação,
   ângulo de câmera e compressão diferem do seu setup. O script reporta a
   qualidade média do sinal por janela justamente para você poder dizer se um
   resultado ruim veio do detector ou do material.

4. **Sem baseline de postura confiável.** A postura neutra é derivada dos
   primeiros segundos do vídeo. Se o sujeito já começa mal posicionado, o
   componente de postura do índice fica deslocado durante todo o vídeo.

5. **Comparação com a literatura exige cuidado.** Os trabalhos que reportam
   acurácia nessas bases usam divisões treino/teste, protocolos e às vezes
   definições de classe diferentes. Não compare o seu número com o do paper sem
   verificar se o protocolo é o mesmo.

---

## Conformidade e LGPD

Os vídeos das bases são material de terceiros já publicado para pesquisa, e o
sistema apenas os **lê** do disco: nenhum frame é gravado, reproduzido ou
transmitido, e a saída é exclusivamente numérica. Isso preserva a mesma postura
de privacidade adotada com os dados dos voluntários.

Os termos de uso das três bases restringem o uso a fins acadêmicos e **proíbem a
redistribuição dos vídeos**. Por isso `datasets/` está no `.gitignore`: o
repositório do TCC não deve conter nenhum vídeo dessas bases. Cite as três fontes
conforme as referências acima em qualquer resultado publicado.
