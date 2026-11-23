# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""postura_dto.py — Avaliação da postura cervical de um frame (MonitorPostura)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PosturaDTO:
    """Ângulos relativos à postura neutra e o estado do alerta de postura.

    Sem rosto detectado, os ângulos ficam None (ver `sem_rosto`).
    """

    pitch: float | None
    roll: float | None
    yaw: float | None
    postura_ruim: bool
    alerta_postura: bool
    segundos_ruim: float

    @classmethod
    def sem_rosto(cls) -> PosturaDTO:
        """Postura de um frame sem rosto: sem ângulos e sem alerta.

        Returns:
            DTO com ângulos None e nenhum alerta.
        """
        return cls(
            pitch=None,
            roll=None,
            yaw=None,
            postura_ruim=False,
            alerta_postura=False,
            segundos_ruim=0.0,
        )
