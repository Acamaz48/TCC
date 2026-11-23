# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""qualidade.py — Score de qualidade do sinal por frame (0.0 a 1.0).

Contribuição original deste TCC.

POR QUE ISTO EXISTE
-------------------
Nem todo frame em que o MediaPipe devolve landmarks é um frame confiável. Nos
testes-piloto deste projeto apareceram dois modos de falha silenciosos:

  * Em iluminação baixa, os landmarks das pálpebras respondem pouco ao movimento
    real. O EAR fica quase parado e as piscadas simplesmente não são detectadas —
    numa sessão de 24 minutos o contador ficou em 0,0 piscadas/min, o que é
    fisiologicamente impossível.
  * Com reflexo dos óculos ou rosto parcialmente fora de quadro, os pontos
    tremem entre frames consecutivos. O EAR oscila em torno do limiar e a
    contagem explode: houve trecho com PERCLOS de 99% coexistindo com 94
    piscadas/min, duas leituras que se contradizem.

Nos dois casos o sistema produzia números, e números errados são piores que
números ausentes: contaminam o PERCLOS, o índice e, principalmente, a matriz de
confusão da validação experimental. Este módulo dá ao sistema a capacidade de
dizer "não sei" — frames abaixo do score mínimo são descartados das métricas em
vez de alimentá-las com lixo.

Custo medido: abaixo de 1 ms por frame. O cálculo de jitter usa apenas os
landmarks já extraídos (não reprocessa a imagem) e o brilho é reaproveitado do
HUD, que já o mede a cada N frames.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import numpy as np

from dto import QualidadeDTO

if TYPE_CHECKING:
    from collections.abc import Sequence

# Subconjunto de pontos usado para medir tremor. São os mesmos que alimentam o
# EAR e o MAR mais os âncoras da postura: se ESTES estão instáveis, as métricas
# que dependem deles estão comprometidas, que é exatamente o que queremos saber.
PONTOS_CHAVE = [
    33,
    133,
    160,
    158,
    153,
    144,  # olho direito
    362,
    263,
    385,
    387,
    373,
    380,  # olho esquerdo
    61,
    291,
    13,
    14,  # boca
    1,
    152,  # nariz e queixo (âncoras da postura)
]


def _clamp(v: float, minimo: float = 0.0, maximo: float = 1.0) -> float:
    """Limita `v` ao intervalo [minimo, maximo].

    Returns:
        O valor limitado.
    """
    return max(minimo, min(maximo, v))


def score_brilho(brilho: float, faixas: dict) -> float:
    """1.0 dentro da faixa adequada, caindo linearmente fora dela.

    Não é um corte seco: um frame a 75 de brilho (faixa BAIXA, mas por pouco)
    ainda é bem mais utilizável que um a 20, e o score reflete isso.

    Returns:
        Score de brilho entre 0.0 e 1.0.
    """
    baixa = float(faixas.get("baixa_max", 80.0))
    alta = float(faixas.get("adequada_max", 180.0))
    if baixa <= brilho <= alta:
        return 1.0
    if brilho < baixa:
        return _clamp(brilho / baixa) if baixa > 0 else 0.0
    # Acima da faixa: satura em 255, então normalizamos pelo que resta da escala.
    margem = max(1.0, 255.0 - alta)
    return _clamp(1.0 - (brilho - alta) / margem)


def score_enquadramento(
    bbox: tuple[float, float, float, float],
    largura: int,
    altura: int,
    margem_min: float = 0.02,
) -> float:
    """1.0 com o rosto inteiro dentro do quadro, caindo conforme encosta na borda.

    Rosto cortado pela borda significa landmarks extrapolados pelo modelo, não
    observados — é uma das causas de EAR errado.

    Returns:
        Score de enquadramento entre 0.0 e 1.0.
    """
    x1, y1, x2, y2 = bbox
    folgas = [
        x1 / largura,
        y1 / altura,
        (largura - x2) / largura,
        (altura - y2) / altura,
    ]
    pior = min(folgas)
    if pior < 0:  # bbox literalmente fora do quadro
        return 0.0
    return _clamp(pior / margem_min)


def _bbox_e_tamanho(
    landmarks: Sequence[Any], larg: int, alt: int
) -> tuple[tuple[float, float, float, float], float]:
    """Calcula a bbox e o tamanho do rosto a partir de TODOS os landmarks.

    Returns:
        ((x1, y1, x2, y2) em pixels, diagonal da bbox com mínimo de 1.0).
    """
    xs = np.fromiter((p.x for p in landmarks), dtype=np.float32) * larg
    ys = np.fromiter((p.y for p in landmarks), dtype=np.float32) * alt
    bbox = (float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max()))
    tamanho = max(1.0, float(np.hypot(bbox[2] - bbox[0], bbox[3] - bbox[1])))
    return bbox, tamanho


class AvaliadorQualidade:
    """Mantém o histórico entre frames e devolve o score do frame atual.

    O histórico (posições anteriores e detecções recentes) vive na instância —
    é o "historico" da assinatura `avaliar(frame, landmarks, historico)`.
    """

    def __init__(self, cfg: dict) -> None:
        q = cfg.get("qualidade", {})
        self.habilitado = bool(q.get("habilitado", True))
        self.minima = float(q.get("minima", 0.5))
        pesos = q.get("pesos", {})
        self.pesos = {
            "brilho": float(pesos.get("brilho", 0.25)),
            "estabilidade": float(pesos.get("estabilidade", 0.30)),
            "enquadramento": float(pesos.get("enquadramento", 0.25)),
            "continuidade": float(pesos.get("continuidade", 0.20)),
        }
        self.jitter_max_rel = float(q.get("jitter_max_rel", 0.02))
        self.continuidade_frames = int(q.get("continuidade_frames", 30))
        self.faixas_brilho = cfg.get("hud", {}).get(
            "brilho", {"baixa_max": 80.0, "adequada_max": 180.0}
        )

        self._anterior: np.ndarray | None = None
        self._deteccoes: list[bool] = []
        self._soma_score = 0.0
        self._n_frames = 0
        self._n_descartados = 0

    # -- acumuladores para a telemetria -------------------------------------
    def reiniciar_acumulado(self) -> None:
        """Zera as estatísticas do intervalo — chamado a cada registro de telemetria."""
        self._soma_score = 0.0
        self._n_frames = 0
        self._n_descartados = 0

    @property
    def qualidade_media(self) -> float:
        """Score médio dos frames desde o último reinício."""
        return self._soma_score / self._n_frames if self._n_frames else 0.0

    @property
    def pct_descartados(self) -> float:
        """Percentual de frames descartados desde o último reinício."""
        return 100.0 * self._n_descartados / self._n_frames if self._n_frames else 0.0

    # -----------------------------------------------------------------------
    def avaliar(
        self,
        frame: np.ndarray,
        landmarks: Sequence[Any] | None,
        brilho: float | None = None,
    ) -> QualidadeDTO:
        """Avalia o frame atual. Devolve score, componentes e se é utilizável.

        `brilho` vem pronto do HUD (que já o mede periodicamente) para não pagar
        a conversão de cor duas vezes. Se vier None, o componente de brilho é
        considerado neutro (1.0) em vez de penalizar o frame sem evidência.

        Returns:
            Score, se o frame é utilizável, motivo e os quatro componentes.
        """
        self._deteccoes.append(landmarks is not None)
        if len(self._deteccoes) > self.continuidade_frames:
            self._deteccoes.pop(0)

        if landmarks is None:
            self._anterior = None
            self._n_frames += 1
            self._n_descartados += 1
            return QualidadeDTO(
                score=0.0,
                utilizavel=False,
                motivo="sem rosto",
                brilho=0.0,
                estabilidade=0.0,
                enquadramento=0.0,
                continuidade=self._continuidade(),
            )

        alt, larg = frame.shape[:2]
        pontos = np.array(
            [[landmarks[i].x * larg, landmarks[i].y * alt] for i in PONTOS_CHAVE],
            dtype=np.float32,
        )

        bbox, tamanho = _bbox_e_tamanho(landmarks, larg, alt)
        s_estab = self._estabilidade(pontos, tamanho)
        self._anterior = pontos

        s_brilho = 1.0 if brilho is None else score_brilho(brilho, self.faixas_brilho)
        s_enq = score_enquadramento(bbox, larg, alt)
        s_cont = self._continuidade()

        componentes = {
            "brilho": s_brilho,
            "estabilidade": s_estab,
            "enquadramento": s_enq,
            "continuidade": s_cont,
        }
        total_pesos = sum(self.pesos.values()) or 1.0
        score = sum(self.pesos[k] * v for k, v in componentes.items()) / total_pesos

        utilizavel = (not self.habilitado) or score >= self.minima
        self._soma_score += score
        self._n_frames += 1
        if not utilizavel:
            self._n_descartados += 1

        pior = min(componentes, key=componentes.get)
        return QualidadeDTO(
            score=round(score, 3),
            utilizavel=utilizavel,
            motivo=None if utilizavel else pior,
            **componentes,
        )

    def _estabilidade(self, pontos: np.ndarray, tamanho: float) -> float:
        """Score de estabilidade dos pontos-chave em relação ao frame anterior.

        Deslocamento médio dos pontos-chave entre frames, normalizado pelo
        tamanho do rosto — assim aproximar-se da câmera não é confundido com
        tremor.

        Returns:
            Score entre 0.0 e 1.0 (1.0 sem frame anterior comparável).
        """
        if self._anterior is not None and self._anterior.shape == pontos.shape:
            desloc = float(np.linalg.norm(pontos - self._anterior, axis=1).mean())
            jitter_rel = desloc / tamanho
            return _clamp(1.0 - jitter_rel / self.jitter_max_rel)
        return 1.0  # primeiro frame: sem base de comparação, não penaliza

    def _continuidade(self) -> float:
        """Fração dos últimos N frames em que houve rosto detectado.

        Returns:
            Fração entre 0.0 e 1.0 (1.0 sem histórico).
        """
        if not self._deteccoes:
            return 1.0
        return sum(self._deteccoes) / len(self._deteccoes)


def avaliar(
    frame: np.ndarray,
    landmarks: Sequence[Any] | None,
    historico: AvaliadorQualidade,
    brilho: float | None = None,
) -> QualidadeDTO:
    """Forma funcional pedida na especificação — delega ao avaliador com estado.

    Returns:
        O resultado de `AvaliadorQualidade.avaliar`.
    """
    return historico.avaliar(frame, landmarks, brilho)
