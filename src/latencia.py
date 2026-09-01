"""
latencia.py — Medição de latência de processamento por frame.

Contribuição original do TCC: instrumenta o requisito t ≤ 50 ms/frame
definido na metodologia. Gera estatísticas (média, p95, máx, % dentro do
limiar) para o capítulo de resultados.
"""

from __future__ import annotations
import time
from collections import deque

import numpy as np


class MedidorLatencia:
    def __init__(self, limiar_ms: float = 50.0, janela: int = 900):
        self.limiar_ms = limiar_ms
        self._amostras: deque[float] = deque(maxlen=janela)  # ~30 s a 30 fps
        self._t0: float | None = None

    def inicio(self):
        self._t0 = time.perf_counter()

    def fim(self) -> float:
        """Encerra a medição do frame atual e retorna a latência em ms."""
        if self._t0 is None:
            return 0.0
        ms = (time.perf_counter() - self._t0) * 1000.0
        self._amostras.append(ms)
        self._t0 = None
        return ms

    def estatisticas(self) -> dict:
        if not self._amostras:
            return {"media_ms": 0, "p95_ms": 0, "max_ms": 0,
                    "pct_dentro_limiar": 100.0, "fps_estimado": 0}
        arr = np.asarray(self._amostras)
        return {
            "media_ms": round(float(arr.mean()), 1),
            "p95_ms": round(float(np.percentile(arr, 95)), 1),
            "max_ms": round(float(arr.max()), 1),
            "pct_dentro_limiar": round(
                100.0 * float((arr <= self.limiar_ms).mean()), 1
            ),
            "fps_estimado": round(1000.0 / float(arr.mean()), 1),
        }
