# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""dto — Objetos de transferência de dados (somente campos, sem regra nem I/O).

Cada DTO fica no seu módulo; este pacote os reexporta para importação curta:
`from dto import PerfilDTO`. Os DTOs de frame são imutáveis (frozen): quem
recebe não altera o resultado de quem produziu.
"""

from __future__ import annotations

from dto.indice_dto import NIVEL_SEM_SINAL, IndiceDTO
from dto.latencia_dto import LatenciaDTO
from dto.metricas_dto import MetricasFadigaDTO
from dto.perfil_dto import PerfilDTO
from dto.postura_dto import PosturaDTO
from dto.qualidade_dto import QualidadeDTO

__all__ = [
    "NIVEL_SEM_SINAL",
    "IndiceDTO",
    "LatenciaDTO",
    "MetricasFadigaDTO",
    "PerfilDTO",
    "PosturaDTO",
    "QualidadeDTO",
]
