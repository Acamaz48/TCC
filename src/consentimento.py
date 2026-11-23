# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""consentimento.py — Texto do Termo de Consentimento de uso de imagem (LGPD).

Fonte ÚNICA do texto do termo. A janela que o apresenta e coleta a decisão
fica em `janelas.py`; onde a decisão é registrada (perfil ou
consentimento.flag) é responsabilidade de `main.py`.
"""

from __future__ import annotations

import html

from parsers import ANONIMO

TITULO = "Termo de Consentimento — Uso de Imagem (LGPD)"
PERGUNTA = "Você AUTORIZA a exibição do seu rosto na tela?"

# (título da seção, itens).
_SECOES: list[tuple[str, list[str]]] = [
    (
        "PARA QUE a sua imagem será usada",
        [
            (
                "A webcam captura o seu rosto APENAS para calcular, em tempo real, "
                "indicadores de fadiga: abertura dos olhos (EAR/PERCLOS), piscadas, "
                "bocejos (MAR) e inclinação da cabeça (postura cervical)."
            ),
            (
                "Finalidade: pesquisa acadêmica (TCC) sobre prevenção de fadiga "
                "ocupacional. Nenhum outro uso é feito da imagem."
            ),
        ],
    ),
    (
        "COMO a Lei Geral de Proteção de Dados (Lei nº 13.709/2018) é atendida",
        [
            (
                "NENHUMA imagem ou vídeo é gravado, armazenado ou transmitido: cada "
                "quadro é processado na memória e descartado em seguida (princípio "
                "da minimização — art. 6º, III)."
            ),
            (
                "Persistem somente índices numéricos (ex.: EAR, PERCLOS, "
                "piscadas/min) associados ao apelido que você escolheu — nada "
                "identifica você fora deste sistema."
            ),
            (
                "Este consentimento é livre, informado e REVOGÁVEL a qualquer "
                "momento (art. 8º, §5º): basta apagar o seu perfil na pasta "
                "'perfis/'."
            ),
        ],
    ),
    (
        "O QUE ACONTECE conforme a sua resposta",
        [
            (
                "SIM: o monitoramento roda normalmente, com o seu rosto visível na "
                "janela de vídeo (útil para acompanhar os indicadores na tela)."
            ),
            (
                "NÃO: o monitoramento roda do mesmo jeito, porém o seu rosto será "
                "exibido BORRADO na janela — assim ele não aparece em capturas de "
                "tela, gravações ou para quem estiver olhando o monitor. Em ambos os "
                "casos, nenhuma imagem é gravada ou sai desta máquina."
            ),
        ],
    ),
]


def _saudacao(usuario: str) -> str:
    quem = usuario if usuario != ANONIMO else "participante"
    return f"Olá, {quem}! Antes de iniciar, leia com atenção:"


def texto_html(usuario: str) -> str:
    """Termo em HTML simples (subconjunto suportado pelo QTextBrowser).

    Returns:
        O texto completo do termo em HTML.
    """
    partes = [f"<p>{html.escape(_saudacao(usuario))}</p>"]
    for titulo, itens in _SECOES:
        partes.append(f"<h3>{html.escape(titulo)}</h3><ul>")
        partes += [f"<li>{html.escape(item)}</li>" for item in itens]
        partes.append("</ul>")
    return "".join(partes)
