# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""perfil_dto.py — DTO do perfil persistente do usuário.

Só carrega os campos e sabe converter-se de/para dict (o formato do JSON em
`perfis/`). Não tem regra de negócio nem faz I/O: isso é do `PerfilService`
(src/perfil.py).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any


@dataclass
class PerfilDTO:
    """Linha de base pessoal, persistida entre sessões (somente dados)."""

    usuario: str
    ear_base: float | None = None
    ear_limiar: float | None = None
    pitch_neutro: float = 0.0
    roll_neutro: float = 0.0
    piscada_mediana_s: float | None = None
    ultima_calibracao: str | None = None
    sessoes: int = 0
    # Consentimento LGPD de uso de imagem: pedido uma única vez por usuário,
    # após a escolha do apelido; revogável apagando o arquivo do perfil.
    consentimento_imagem: bool = False
    consentimento_em: str | None = None

    def para_dict(self) -> dict[str, Any]:
        """Representação serializável em JSON.

        Returns:
            Dicionário com todos os campos do perfil.
        """
        return asdict(self)

    @classmethod
    def de_dict(cls, dados: dict[str, Any]) -> PerfilDTO:
        """Reconstrói o DTO a partir do JSON em disco.

        Ignora chaves desconhecidas para que um perfil gravado por uma versão
        mais nova não derrube uma mais antiga.

        Returns:
            O DTO correspondente aos dados.
        """
        campos = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in dados.items() if k in campos})
