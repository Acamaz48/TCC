# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""latencia.py — Medição de latência de processamento por frame.

Contribuição original do TCC: instrumenta o requisito t ≤ 50 ms/frame
definido na metodologia. Gera estatísticas (média, p95, máx, % dentro do
limiar) para o capítulo de resultados.
"""

from __future__ import annotations

import time
from collections import deque

import numpy as np

from dto import LatenciaDTO

MS_POR_S = 1000.0
PERCENTIL_CAUDA = 95


class MedidorLatencia:
    """Mede a latência por frame numa janela deslizante de amostras."""

    def __init__(self, limiar_ms: float = 50.0, janela: int = 900) -> None:
        self.limiar_ms = limiar_ms
        self._amostras: deque[float] = deque(maxlen=janela)  # ~30 s a 30 fps
        self._t0: float | None = None

    def inicio(self) -> None:
        """Marca o início do processamento do frame atual."""
        self._t0 = time.perf_counter()

    def fim(self) -> float:
        """Encerra a medição do frame atual.

        Returns:
            A latência do frame em ms (0.0 se `inicio` não foi chamado).
        """
        if self._t0 is None:
            return 0.0
        ms = (time.perf_counter() - self._t0) * MS_POR_S
        self._amostras.append(ms)
        self._t0 = None
        return ms

    def estatisticas(self) -> LatenciaDTO:
        """Resume a janela: média, p95, máximo, % dentro do limiar e FPS.

        Returns:
            As estatísticas arredondadas a 1 casa.
        """
        if not self._amostras:
            return LatenciaDTO.vazia()
        arr = np.asarray(self._amostras)
        return LatenciaDTO(
            media_ms=round(float(arr.mean()), 1),
            p95_ms=round(float(np.percentile(arr, PERCENTIL_CAUDA)), 1),
            max_ms=round(float(arr.max()), 1),
            pct_dentro_limiar=round(100.0 * float((arr <= self.limiar_ms).mean()), 1),
            fps_estimado=round(MS_POR_S / float(arr.mean()), 1),
        )
