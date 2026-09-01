"""
deteccao_face.py — Wrapper do MediaPipe Face Mesh (478 landmarks).

Adaptado de: beatrizfugiki/monitoramento-emocional-teletrabalho
(funções carregar_face_mesh / detectar_olhos), simplificado para o escopo
do TCC: SEM YOLO — a detecção nativa do MediaPipe é mais leve e adequada
para edge (Raspberry Pi 4 / Jetson Nano).
"""

from __future__ import annotations
import cv2
import numpy as np

try:
    import mediapipe as mp
except ImportError as e:  # pragma: no cover
    raise SystemExit(
        "MediaPipe não instalado. Rode: pip install -r requirements.txt"
    ) from e


class DetectorFacial:
    """Detecta a face e devolve os landmarks normalizados (x, y, z em [0,1])."""

    def __init__(self, max_faces: int = 1):
        self._mesh = mp.solutions.face_mesh.FaceMesh(
            max_num_faces=max_faces,
            refine_landmarks=True,   # habilita íris → 478 pontos
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5,
        )

    def processar(self, frame_bgr: np.ndarray):
        """Retorna a lista de landmarks da 1ª face, ou None se não detectar."""
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        rgb.flags.writeable = False
        res = self._mesh.process(rgb)
        if not res.multi_face_landmarks:
            return None
        return res.multi_face_landmarks[0].landmark

    def fechar(self):
        self._mesh.close()


def landmark_px(landmarks, idx: int, largura: int, altura: int) -> np.ndarray:
    """Converte um landmark normalizado para coordenadas de pixel (x, y)."""
    p = landmarks[idx]
    return np.array([p.x * largura, p.y * altura], dtype=np.float64)
