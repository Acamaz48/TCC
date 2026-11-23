# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""qualidade_dto.py — Qualidade do sinal de um frame (AvaliadorQualidade)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class QualidadeDTO:
    """Score do frame, se ele é utilizável e os componentes do score (0.0–1.0).

    `motivo` aponta o pior componente quando o frame é descartado.
    """

    score: float
    utilizavel: bool
    motivo: str | None
    brilho: float
    estabilidade: float
    enquadramento: float
    continuidade: float
