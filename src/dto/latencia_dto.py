# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""latencia_dto.py — Estatísticas de latência por frame (MedidorLatencia)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class LatenciaDTO:
    """Resumo da janela de latências: média, p95, máximo, % no limite e FPS."""

    media_ms: float
    p95_ms: float
    max_ms: float
    pct_dentro_limiar: float
    fps_estimado: float

    @classmethod
    def vazia(cls) -> LatenciaDTO:
        """Estatísticas antes da primeira amostra.

        Returns:
            DTO zerado, com 100% dentro do limiar.
        """
        return cls(
            media_ms=0, p95_ms=0, max_ms=0, pct_dentro_limiar=100.0, fps_estimado=0
        )
