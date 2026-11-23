# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""metricas_dto.py — Métricas de olhos e boca de um frame (MonitorFadiga)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MetricasFadigaDTO:
    """Resultado de `MonitorFadiga.atualizar` para um frame.

    Os valores de janela (PERCLOS, piscadas/min) já consideram o histórico
    deslizante; os demais são do frame atual.
    """

    ear: float
    ear_suave: float
    abertura: float
    mar: float
    olho_fechado: bool
    microsono: bool
    microsono_episodios: int
    piscadas_por_min: int
    duracao_piscada_s: float | None
    perclos_p80: float
    perclos_simples: float
    bocejos_total: int
    bocejando: bool

    @property
    def perclos_pct(self) -> float:
        """Nome antigo do PERCLOS simples, mantido para CSVs e código legados.

        Returns:
            O mesmo valor de `perclos_simples`.
        """
        return self.perclos_simples
