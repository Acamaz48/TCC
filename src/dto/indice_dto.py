# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""indice_dto.py — Índice de Fadiga de um frame (indice.calcular)."""

from __future__ import annotations

from dataclasses import dataclass, field

NIVEL_SEM_SINAL = "SEM SINAL"


@dataclass(frozen=True, slots=True)
class IndiceDTO:
    """Índice 0–100, nível textual e a decomposição por componente.

    `indice` é None quando não há sinal (sem rosto): ausência de dado não é
    ausência de fadiga.
    """

    indice: float | None
    nivel: str
    componentes: dict[str, float] = field(default_factory=dict)
    contribuicoes: dict[str, float] = field(default_factory=dict)

    @classmethod
    def sem_sinal(cls) -> IndiceDTO:
        """Índice de um frame sem rosto avaliável.

        Returns:
            DTO com índice None e nível "SEM SINAL".
        """
        return cls(indice=None, nivel=NIVEL_SEM_SINAL)
