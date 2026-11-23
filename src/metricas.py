# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""metricas.py — Métricas de fadiga a partir dos landmarks faciais.

EAR / calibração / PERCLOS: adaptados de
beatrizfugiki/monitoramento-emocional-teletrabalho.
MAR (bocejo), PERCLOS P80, suavização e histerese: contribuição original deste TCC.

Fórmula do pré-TCC:
    EAR = (|p2 − p6| + |p3 − p5|) / (2 × |p1 − p4|)

DECISÕES DESTA VERSÃO
---------------------
1. TODOS os limiares de duração são em SEGUNDOS, nunca em contagem de frames.
   Um limiar em frames muda de significado conforme a plataforma: 15 frames são
   0,5 s a 30 fps e 1,0 s a 15 fps, então o mesmo código detectaria micro-sono
   com sensibilidades diferentes no PC e no Raspberry Pi. Medindo em segundos, o
   comportamento é idêntico em qualquer taxa de captura.

2. O tempo entra por INJEÇÃO (`agora`), não é lido do relógio aqui dentro. Na
   webcam o chamador passa `time.monotonic()`; no modo dataset passa o timestamp
   derivado do FPS do vídeo. Assim o mesmo código processa vídeo acelerado sem
   que as métricas por tempo se corrompam.

3. O EAR é SUAVIZADO por média móvel exponencial (EMA) antes de qualquer decisão,
   e a transição aberto/fechado tem HISTERESE. Sem os dois, um EAR oscilando em
   torno do limiar é contado como dezenas de piscadas por minuto — comportamento
   observado nos dados-piloto, com PERCLOS de 99% coexistindo com 94 piscadas/min.

4. PERCLOS tem duas versões calculadas em paralelo:
   - `perclos_p80`: definição original de Wierwille/FHWA — fração do tempo em que
     a abertura ocular relativa fica abaixo de 20% (olho ≥ 80% fechado). É uma
     medida CONTÍNUA, não depende do limiar de piscada.
   - `perclos_simples`: a versão anterior, por limiar binário, mantida para
     comparação na monografia.
   Ambas são ponderadas pelo INTERVALO REAL entre amostras, não pela contagem de
   frames, de modo que oscilações de FPS não distorcem a fração de tempo.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from operator import itemgetter
from typing import TYPE_CHECKING, Any

import numpy as np

from deteccao_face import landmark_px
from dto import MetricasFadigaDTO

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

# Amostra do histórico do PERCLOS: (t, abertura_relativa, fechado_por_limiar).
Amostra = tuple[float, float, bool]

# Índices do MediaPipe Face Mesh (topologia canônica de 468/478 pontos)
# Ordem: [p1, p2, p3, p4, p5, p6] — cantos e pálpebras, como na fórmula.
OLHO_ESQ = [362, 385, 387, 263, 373, 380]
OLHO_DIR = [33, 160, 158, 133, 153, 144]

# Boca: cantos (p1, p4) e lábios (verticais) para o MAR.
BOCA = {
    "esq": 61,
    "dir": 291,  # horizontais
    "cima_a": 81,
    "baixo_a": 178,  # par vertical 1
    "cima_b": 13,
    "baixo_b": 14,  # par vertical 2
    "cima_c": 311,
    "baixo_c": 402,  # par vertical 3
}

# Mínimo de piscadas observadas para a mediana de duração ser informativa.
PISCADAS_MIN_MEDIANA = 5
# Mínimo de amostras para haver ao menos um intervalo entre elas.
AMOSTRAS_MIN_INTERVALO = 2
# Janela da taxa de piscadas: a métrica é "por minuto".
JANELA_PISCADAS_S = 60.0


def _razao_aspecto(pts: list[np.ndarray]) -> float:
    """EAR clássico sobre 6 pontos [p1..p6].

    Returns:
        A razão de aspecto (0.0 se a distância horizontal for nula).
    """
    p1, p2, p3, p4, p5, p6 = pts
    vertical = np.linalg.norm(p2 - p6) + np.linalg.norm(p3 - p5)
    horizontal = 2.0 * np.linalg.norm(p1 - p4)
    if horizontal == 0:
        return 0.0
    return float(vertical / horizontal)


def calcular_ear(landmarks: Sequence[Any], largura: int, altura: int) -> float:
    """Calcula o EAR médio dos dois olhos.

    Returns:
        Média do EAR do olho esquerdo e do direito.
    """
    ear_e = _razao_aspecto([
        landmark_px(landmarks, i, largura, altura) for i in OLHO_ESQ
    ])
    ear_d = _razao_aspecto([
        landmark_px(landmarks, i, largura, altura) for i in OLHO_DIR
    ])
    return (ear_e + ear_d) / 2.0


def calcular_mar(landmarks: Sequence[Any], largura: int, altura: int) -> float:
    """Mouth Aspect Ratio — análogo ao EAR para detectar bocejo.

    Returns:
        O MAR (0.0 se a largura da boca for nula).
    """
    g = lambda k: landmark_px(landmarks, BOCA[k], largura, altura)  # noqa: E731 — atalho local legível
    vertical = (
        np.linalg.norm(g("cima_a") - g("baixo_a"))
        + np.linalg.norm(g("cima_b") - g("baixo_b"))
        + np.linalg.norm(g("cima_c") - g("baixo_c"))
    )
    horizontal = np.linalg.norm(g("esq") - g("dir"))
    if horizontal == 0:
        return 0.0
    return float(vertical / (2.0 * horizontal))


@dataclass
class CalibradorEAR:
    """Coleta EAR com olhos abertos por N segundos e deriva o limiar pessoal.

    base   = mediana(amostras)          -> abertura ocular de referência (P80)
    limiar = base * fator               -> fronteira aberto/fechado (eventos)

    Usa-se a mediana, e não a média, porque durante a coleta o usuário pisca
    algumas vezes: a mediana ignora esses valores extremos.
    """

    duracao_s: float
    amostras_min: int
    fator: float
    _inicio: float = field(default_factory=time.monotonic)
    _amostras: list = field(default_factory=list)
    limiar: float | None = None
    base: float | None = None

    @property
    def progresso(self) -> float:
        """Fração 0.0–1.0 do tempo de calibração já decorrido (para a barra do HUD).

        Devolve 1.0 assim que o limiar existe. Quando a janela é estendida por
        falta de amostras, `_inicio` é reiniciado e a barra volta a zero — o que
        é o comportamento correto: a calibração de fato recomeçou.
        """
        if self.limiar is not None:
            return 1.0
        if self.duracao_s <= 0:
            return 1.0
        return min(1.0, (time.monotonic() - self._inicio) / self.duracao_s)

    def alimentar(self, ear: float, agora: float | None = None) -> bool:
        """Acumula uma amostra de EAR e fecha a calibração ao fim da janela.

        Returns:
            True quando a calibração termina.
        """
        agora = time.monotonic() if agora is None else agora
        if self.limiar is not None:
            return True
        self._amostras.append(ear)
        if (agora - self._inicio) >= self.duracao_s:
            if len(self._amostras) >= self.amostras_min:
                self.base = float(np.median(self._amostras))
                self.limiar = self.base * self.fator
            else:  # poucas amostras → estende a janela
                self._inicio = agora
                self._amostras.clear()
        return self.limiar is not None

    def definir(self, base: float, limiar: float) -> None:
        """Injeta valores prontos — usado ao carregar um perfil salvo em disco."""
        self.base = float(base)
        self.limiar = float(limiar)


class MonitorFadiga:
    """Estado temporal: piscadas, PERCLOS (P80 e simples), micro-sono e bocejo.

    Todos os limiares de duração são em segundos. O relógio é injetado pelo
    chamador (`agora`), o que permite reprocessar vídeo em velocidade máxima.
    """

    def __init__(self, cfg: dict) -> None:
        lim = cfg["limiares"]
        self.ear_limiar = float(lim["ear_default"])  # substituído pós-calibração
        self.ear_base: float | None = None  # mediana da calibração
        self.histerese = float(lim.get("ear_histerese_fator", 1.08))
        self.alfa = float(lim.get("ear_ema_alfa", 0.4))

        self.microsono_s = float(lim["microsono_segundos"])
        self.mar_limiar = float(lim["mar_bocejo"])
        self.bocejo_s = float(lim["bocejo_segundos"])
        self.perclos_janela = float(lim["perclos_janela_segundos"])
        self.p80_abertura = float(lim.get("perclos_p80_abertura", 0.20))

        idc = cfg.get("indice", {})
        self.janela_microsono = float(idc.get("microsono_janela_segundos", 300.0))

        self._ear_suave: float | None = None
        self._fechado = False  # estado com histerese
        self._fechado_desde: float | None = None
        self._boca_aberta_desde: float | None = None
        self._em_bocejo = False

        self._piscadas: deque[float] = deque()  # timestamps
        self._duracoes_piscada: deque[float] = deque(maxlen=200)
        self._episodios_microsono: deque[float] = deque()  # timestamps
        # (t, abertura_relativa, fechado_por_limiar) — janela do PERCLOS
        self._historico: deque[Amostra] = deque()
        self.total_bocejos = 0
        self._microsono_contado = False

    # ------------------------------------------------------------------
    def definir_base(self, base: float, limiar: float) -> None:
        """Fixa a referência de abertura e o limiar de evento pós-calibração."""
        self.ear_base = float(base)
        self.ear_limiar = float(limiar)

    @property
    def duracao_piscada_mediana(self) -> float | None:
        """Mediana das durações de piscada observadas, em segundos.

        Alimenta o perfil do usuário: a duração da piscada aumenta com a fadiga,
        então comparar a duração atual com a típica DA PRÓPRIA PESSOA é mais
        sensível do que compará-la com um valor de tabela.
        """
        if len(self._duracoes_piscada) < PISCADAS_MIN_MEDIANA:
            return None
        return float(np.median(self._duracoes_piscada))

    # ------------------------------------------------------------------
    def _fracao_tempo(self, condicao: Callable[[Amostra], bool]) -> float:
        """Fração do tempo da janela em que `condicao(amostra)` é verdadeira.

        Pondera pelo intervalo REAL entre amostras consecutivas em vez de contar
        frames. Com FPS instável — o caso do Raspberry Pi — a contagem de frames
        superestimaria os trechos processados mais rápido.

        Returns:
            Percentual (0–100) do tempo da janela em que a condição vale.
        """
        h = self._historico
        if len(h) < AMOSTRAS_MIN_INTERVALO:
            return 0.0
        total = 0.0
        marcado = 0.0
        for anterior, atual in zip(h, list(h)[1:], strict=False):
            dt = atual[0] - anterior[0]
            if dt <= 0:
                continue
            total += dt
            if condicao(anterior):
                marcado += dt
        return 100.0 * marcado / total if total > 0 else 0.0

    def _suavizar(self, ear: float) -> float:
        """Aplica a EMA ao EAR — derruba o ruído frame a frame antes de decidir.

        Returns:
            O EAR suavizado.
        """
        if self._ear_suave is None:
            self._ear_suave = ear
        else:
            self._ear_suave = self.alfa * ear + (1.0 - self.alfa) * self._ear_suave
        return self._ear_suave

    def _atualizar_olho(self, ear_s: float, agora: float) -> tuple[bool, bool]:
        """Aplica a histerese e registra piscadas e episódios de micro-sono.

        Fecha no limiar e só reabre acima do limiar × fator: a banda morta
        impede que um EAR tremendo em cima do limiar gere uma cascata de falsas
        piscadas.

        Returns:
            (fechado, microsono) do frame atual.
        """
        if self._fechado:
            fechado = ear_s <= self.ear_limiar * self.histerese
        else:
            fechado = ear_s < self.ear_limiar

        microsono = False
        if fechado:
            if not self._fechado:  # borda de fechamento
                self._fechado_desde = agora
                self._microsono_contado = False
            duracao = agora - (self._fechado_desde or agora)
            microsono = duracao >= self.microsono_s
            if microsono and not self._microsono_contado:
                self._episodios_microsono.append(agora)
                self._microsono_contado = True
        else:
            if self._fechado and self._fechado_desde is not None:
                duracao = agora - self._fechado_desde  # borda de abertura
                if 0.0 < duracao < self.microsono_s:
                    self._piscadas.append(agora)
                    self._duracoes_piscada.append(duracao)
            self._fechado_desde = None
        self._fechado = fechado
        return fechado, microsono

    def _podar_janelas(self, agora: float) -> None:
        """Descarta das janelas deslizantes as amostras que já expiraram."""
        corte = agora - self.perclos_janela
        while self._historico and self._historico[0][0] < corte:
            self._historico.popleft()
        while self._piscadas and self._piscadas[0] < agora - JANELA_PISCADAS_S:
            self._piscadas.popleft()
        while (
            self._episodios_microsono
            and self._episodios_microsono[0] < agora - self.janela_microsono
        ):
            self._episodios_microsono.popleft()

    def _atualizar_bocejo(self, mar: float, agora: float) -> None:
        """Conta um bocejo quando a boca fica aberta além da duração mínima."""
        if mar > self.mar_limiar:
            if self._boca_aberta_desde is None:
                self._boca_aberta_desde = agora
            if (
                agora - self._boca_aberta_desde
            ) >= self.bocejo_s and not self._em_bocejo:
                self.total_bocejos += 1
                self._em_bocejo = True
        else:
            self._boca_aberta_desde = None
            self._em_bocejo = False

    def atualizar(
        self, ear: float, mar: float, agora: float | None = None
    ) -> MetricasFadigaDTO:
        """Processa um frame: piscadas, micro-sono, PERCLOS e bocejo.

        Returns:
            As métricas do frame e das janelas deslizantes.
        """
        agora = time.monotonic() if agora is None else agora
        ear_s = self._suavizar(ear)
        fechado, microsono = self._atualizar_olho(ear_s, agora)

        # ---- abertura relativa e janelas ----
        # abertura = quanto do olho aberto de referência ainda está visível.
        if self.ear_base and self.ear_base > 0:
            abertura = min(1.0, max(0.0, ear_s / self.ear_base))
        else:
            abertura = 1.0

        self._historico.append((agora, abertura, fechado))
        self._podar_janelas(agora)

        perclos_p80 = self._fracao_tempo(lambda a: a[1] < self.p80_abertura)
        perclos_simples = self._fracao_tempo(itemgetter(2))

        self._atualizar_bocejo(mar, agora)

        # O nome antigo `perclos_pct` continua disponível como propriedade do
        # DTO e aponta para a versão simples (compatibilidade com CSVs antigos).
        return MetricasFadigaDTO(
            ear=round(ear, 4),
            ear_suave=round(ear_s, 4),
            abertura=round(abertura, 4),
            mar=round(mar, 4),
            olho_fechado=fechado,
            microsono=microsono,
            microsono_episodios=len(self._episodios_microsono),
            piscadas_por_min=len(self._piscadas),
            duracao_piscada_s=self.duracao_piscada_mediana,
            perclos_p80=round(perclos_p80, 2),
            perclos_simples=round(perclos_simples, 2),
            bocejos_total=self.total_bocejos,
            bocejando=self._em_bocejo,
        )
