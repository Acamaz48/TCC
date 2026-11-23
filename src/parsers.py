# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""parsers.py — Conversão e saneamento de entradas externas.

Tudo o que chega de fora do sistema (argumento de linha de comando, campo de
texto da interface) passa por aqui ANTES de ser usado pelas regras de negócio.
As regras do apelido ficam definidas uma única vez: a janela usa
`REGEX_APELIDO_DIGITAVEL` para restringir o que pode ser digitado e
`normalizar_usuario` garante o mesmo resultado para qualquer outra origem.
"""

from __future__ import annotations

import re

# Valor usado quando a pessoa não escolhe apelido (sem perfil persistente).
ANONIMO = "anonimo"

# Apelidos viram nome de arquivo em perfis/: alfabeto restrito para evitar
# tanto travessia de diretório quanto nomes inválidos no Windows.
APELIDO_CARACTERES = "A-Za-z0-9_-"
APELIDO_TAMANHO_MAX = 40

# Para validadores de interface (ex.: QRegExpValidator): o que PODE ser digitado.
REGEX_APELIDO_DIGITAVEL = rf"[{APELIDO_CARACTERES}]{{0,{APELIDO_TAMANHO_MAX}}}"

_FORA_DO_ALFABETO = re.compile(rf"[^{APELIDO_CARACTERES}]+")


def normalizar_usuario(nome: str | None) -> str:
    """Converte um apelido livre em um nome de arquivo seguro.

    Caracteres fora do alfabeto viram "-", o resultado fica em minúsculas e é
    cortado em `APELIDO_TAMANHO_MAX`. Entrada vazia vira `ANONIMO`.

    Returns:
        Apelido normalizado ou `ANONIMO`.
    """
    limpo = _FORA_DO_ALFABETO.sub("-", (nome or "").strip()).strip("-").lower()
    return limpo[:APELIDO_TAMANHO_MAX] or ANONIMO
