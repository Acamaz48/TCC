# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""postura.py — Inclinação cervical (pitch/roll/yaw) via geometria (solvePnP).

Contribuição original do TCC. Fase 1: geometria clássica (este arquivo).
Fase 2 (cronograma M4–M6): substituir/complementar por CNN TensorFlow que
classifica a orientação dos vetores 3D — ver TODO no fim do arquivo.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

from dto import PosturaDTO

if TYPE_CHECKING:
    from collections.abc import Sequence

Angulos = tuple[float, float, float]  # (pitch, yaw, roll) em graus

# Modelo 3D genérico da face (mm) — pontos estáveis, convenção clássica.
_MODELO_3D = np.array(
    [
        (0.0, 0.0, 0.0),  # ponta do nariz      (landmark 1)
        (0.0, -63.6, -12.5),  # queixo              (landmark 152)
        (-43.3, 32.7, -26.0),  # canto olho esq.     (landmark 263)
        (43.3, 32.7, -26.0),  # canto olho dir.     (landmark 33)
        (-28.9, -28.9, -24.1),  # canto boca esq.     (landmark 291)
        (28.9, -28.9, -24.1),  # canto boca dir.     (landmark 61)
    ],
    dtype=np.float64,
)

_IDX = [1, 152, 263, 33, 291, 61]

# Abaixo disto a matriz de rotação está em gimbal lock (yaw indeterminado).
_EPS_GIMBAL = 1e-6
# Mínimo de amostras para a mediana da postura neutra ser confiável.
AMOSTRAS_NEUTRO_MIN = 5


def estimar_angulos(
    landmarks: Sequence[Any], largura: int, altura: int
) -> Angulos | None:
    """Estima a orientação da cabeça via solvePnP.

    pitch > 0: cabeça caindo para frente (frontal) — indicador de sonolência.
    roll: inclinação lateral.

    Returns:
        (pitch, yaw, roll) em graus, ou None se o solvePnP falhar.
    """
    pts_2d = np.array(
        [(landmarks[i].x * largura, landmarks[i].y * altura) for i in _IDX],
        dtype=np.float64,
    )
    foco = largura
    centro = (largura / 2.0, altura / 2.0)
    cam = np.array(
        [[foco, 0, centro[0]], [0, foco, centro[1]], [0, 0, 1]], dtype=np.float64
    )
    dist = np.zeros((4, 1))

    ok, rvec, _ = cv2.solvePnP(
        _MODELO_3D, pts_2d, cam, dist, flags=cv2.SOLVEPNP_ITERATIVE
    )
    if not ok:
        return None

    rmat, _ = cv2.Rodrigues(rvec)
    sy = np.sqrt(rmat[0, 0] ** 2 + rmat[1, 0] ** 2)
    if sy > _EPS_GIMBAL:
        pitch = np.degrees(np.arctan2(-rmat[2, 0], sy))
        yaw = np.degrees(np.arctan2(rmat[1, 0], rmat[0, 0]))
        roll = np.degrees(np.arctan2(rmat[2, 1], rmat[2, 2]))
    else:
        pitch = np.degrees(np.arctan2(-rmat[2, 0], sy))
        yaw = 0.0
        roll = np.degrees(np.arctan2(-rmat[1, 2], rmat[1, 1]))
    return float(pitch), float(yaw), float(roll)


class MonitorPostura:
    """Dispara alerta se a inclinação exceder o limiar por N segundos contínuos.

    Os ângulos são avaliados RELATIVAMENTE a uma postura neutra do usuário, e não
    ao eixo óptico da câmera. Sem essa referência, a inclinação da própria webcam
    entra como se fosse inclinação da cabeça: nos dados-piloto o pitch ficava
    fixo em +15 a +20 graus com o usuário sentado normalmente, o que consumiria
    quase todo o limiar de 20 graus antes de qualquer movimento real.

    O relógio é injetado (`agora`) para que o modo dataset possa usar o timestamp
    derivado do FPS do vídeo em vez do relógio de parede.
    """

    def __init__(self, cfg: dict) -> None:
        lim = cfg["limiares"]
        self.max_frontal = float(lim["inclinacao_frontal_graus"])
        self.max_lateral = float(lim["inclinacao_lateral_graus"])
        self.segundos_alerta = float(lim["postura_segundos_alerta"])
        self._inicio_ruim: float | None = None
        self.pitch_neutro = 0.0
        self.roll_neutro = 0.0
        self._amostras_neutro: list[tuple[float, float]] = []

    def definir_neutro(self, pitch: float, roll: float) -> None:
        """Fixa a postura neutra — vinda da calibração ou de um perfil salvo."""
        self.pitch_neutro = float(pitch)
        self.roll_neutro = float(roll)

    def coletar_neutro(self, angulos: Angulos | None) -> None:
        """Acumula amostras durante a calibração para derivar a postura neutra."""
        if angulos is not None:
            pitch, _yaw, roll = angulos
            self._amostras_neutro.append((pitch, roll))

    def consolidar_neutro(self) -> tuple[float, float] | None:
        """Fecha a calibração de postura pela mediana das amostras coletadas.

        Returns:
            (pitch, roll) neutros, ou None se houver amostras insuficientes.
        """
        if len(self._amostras_neutro) < AMOSTRAS_NEUTRO_MIN:
            return None
        pitches = sorted(a for a, _ in self._amostras_neutro)
        rolls = sorted(b for _, b in self._amostras_neutro)
        meio = len(pitches) // 2
        self.definir_neutro(pitches[meio], rolls[meio])
        self._amostras_neutro.clear()
        return self.pitch_neutro, self.roll_neutro

    def atualizar(
        self, angulos: Angulos | None, agora: float | None = None
    ) -> PosturaDTO:
        """Avalia a postura do frame relativa à postura neutra.

        Returns:
            Ângulos relativos, se a postura está ruim, há quanto tempo e se
            o alerta deve disparar.
        """
        if angulos is None:
            self._inicio_ruim = None
            return PosturaDTO.sem_rosto()

        agora = time.monotonic() if agora is None else agora
        pitch_abs, yaw, roll_abs = angulos
        pitch = pitch_abs - self.pitch_neutro
        roll = roll_abs - self.roll_neutro
        ruim = abs(pitch) > self.max_frontal or abs(roll) > self.max_lateral

        if ruim:
            if self._inicio_ruim is None:
                self._inicio_ruim = agora
            segundos_ruim = agora - self._inicio_ruim
            alerta = segundos_ruim >= self.segundos_alerta
        else:
            self._inicio_ruim = None
            segundos_ruim = 0.0
            alerta = False

        return PosturaDTO(
            pitch=round(pitch, 1),
            roll=round(roll, 1),
            yaw=round(yaw, 1),
            postura_ruim=ruim,
            alerta_postura=alerta,
            segundos_ruim=round(segundos_ruim, 1),
        )


# ---------------------------------------------------------------------------
# TODO (M4–M6 do cronograma): CNN TensorFlow para classificação de postura.
#
# Plano sugerido:
#   1. Durante as sessões-piloto, gravar SOMENTE os vetores (pitch, yaw, roll)
#      + janelas temporais rotuladas (alerta / fadigado) — nunca frames (LGPD).
#   2. Treinar rede pequena (Dense ou 1D-Conv sobre janelas de 30 frames)
#      usando como molde a estrutura de treino de
#      beatrizfugiki/.../cnn_RAF-DB_burnout.py (callbacks, salvamento .keras).
#   3. Converter para TFLite (tf.lite.TFLiteConverter) para rodar dentro do
#      orçamento de 50 ms no Raspberry Pi 4 / Jetson Nano.
# ---------------------------------------------------------------------------
