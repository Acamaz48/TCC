# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""deteccao_face.py — Wrapper do MediaPipe Face Mesh (478 landmarks).

Adaptado de: beatrizfugiki/monitoramento-emocional-teletrabalho
(funções carregar_face_mesh / detectar_olhos), simplificado para o escopo
do TCC: SEM YOLO — a detecção nativa do MediaPipe é mais leve, o que também
deixa aberto o caminho para edge computing (Raspberry Pi 4 / Jetson Nano),
previsto como trabalho futuro.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

if TYPE_CHECKING:
    from collections.abc import Sequence

try:
    import mediapipe as mp
except ImportError as e:  # pragma: no cover
    msg = "MediaPipe não instalado. Rode: pip install -r requirements.txt"
    raise SystemExit(msg) from e

CONFIANCA_MINIMA = 0.5  # detecção e rastreamento do Face Mesh


class DetectorFacial:
    """Detecta a face e devolve os landmarks normalizados (x, y, z em [0,1])."""

    def __init__(self, max_faces: int = 1) -> None:
        self._mesh = mp.solutions.face_mesh.FaceMesh(
            max_num_faces=max_faces,
            refine_landmarks=True,  # habilita íris → 478 pontos
            min_detection_confidence=CONFIANCA_MINIMA,
            min_tracking_confidence=CONFIANCA_MINIMA,
        )

    def processar(self, frame_bgr: np.ndarray) -> Sequence[Any] | None:
        """Detecta a face no frame BGR.

        Returns:
            A lista de landmarks da 1ª face, ou None se não detectar.
        """
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        rgb.flags.writeable = False
        res = self._mesh.process(rgb)
        if not res.multi_face_landmarks:
            return None
        return res.multi_face_landmarks[0].landmark

    def fechar(self) -> None:
        """Libera os recursos do Face Mesh."""
        self._mesh.close()


def landmark_px(
    landmarks: Sequence[Any], idx: int, largura: int, altura: int
) -> np.ndarray:
    """Converte um landmark normalizado para coordenadas de pixel.

    Returns:
        Vetor (x, y) em pixels, float64.
    """
    p = landmarks[idx]
    return np.array([p.x * largura, p.y * altura], dtype=np.float64)
