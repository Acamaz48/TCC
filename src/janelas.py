# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""janelas.py — Interação com o usuário (PyQt5).

TODA pergunta ao usuário passa por aqui, em janelas; o terminal fica só para
logs. Antes de a câmera abrir, nesta ordem:

1. `perguntar_apelido`: escolhe (ou digita) o apelido do perfil.
2. `perguntar_consentimento`: Termo de Consentimento de uso de imagem (LGPD).
   Os botões só são liberados depois que a pessoa marca "Li e compreendi o
   termo" — consentimento informado (art. 8º). Os dois têm o mesmo peso visual
   e nenhum é acionado pelo Enter, para a interface não induzir a resposta.

Depois que a sessão termina:

3. `perguntar_ver_relatorio`: oferece abrir o painel com a telemetria.

Sem PyQt5 ou sem tela (ex.: Raspberry Pi sem monitor), NADA é perguntado:
o apelido vira "anonimo" e o consentimento fica sem resposta (None), o que o
`main.py` trata como rosto borrado e nenhum registro — o padrão que preserva
a privacidade.
"""

from __future__ import annotations

import logging
import os
import sys

# ORDEM IMPORTA (Windows): se as DLLs do Qt forem carregadas antes, o MediaPipe
# falha com "ImportError: DLL load failed while importing _framework_bindings".
# Por isso o MediaPipe é carregado aqui, ANTES do PyQt5.
import mediapipe  # noqa: F401

from consentimento import PERGUNTA, TITULO, texto_html
from parsers import ANONIMO, APELIDO_TAMANHO_MAX, REGEX_APELIDO_DIGITAVEL

try:
    from PyQt5.QtCore import QRegExp, Qt
    from PyQt5.QtGui import QRegExpValidator
    from PyQt5.QtWidgets import (
        QApplication,
        QCheckBox,
        QComboBox,
        QDialog,
        QHBoxLayout,
        QLabel,
        QPushButton,
        QTextBrowser,
        QVBoxLayout,
    )

    PYQT5_DISPONIVEL = True
except ImportError:  # ex.: Raspberry Pi, onde o PyQt5 não é instalado
    PYQT5_DISPONIVEL = False

log = logging.getLogger("janelas")


def ha_interface() -> bool:
    """Indica se dá para abrir janelas Qt neste ambiente.

    Evita também que o Qt aborte o processo num Linux sem servidor gráfico.

    Returns:
        True se o PyQt5 está instalado e há tela disponível.
    """
    if not PYQT5_DISPONIVEL:
        log.warning("PyQt5 não instalado — nenhuma janela será aberta.")
        return False
    if sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        log.warning("Sem tela disponível — nenhuma janela será aberta.")
        return False
    return True


# Referência viva ao QApplication. SEM ela, o objeto criado em `_aplicacao()` é
# coletado pelo Python assim que a função retorna, e o Qt derruba o processo
# em silêncio ao criar o primeiro widget.
_APP: list[QApplication] = []

# Tamanho da fonte base de TODAS as janelas (o padrão do Windows, 9 pt, fica
# pequeno para ler o termo). Títulos e destaques somam a partir deste valor.
FONTE_BASE_PT = 12


def _aplicacao() -> QApplication:
    if not _APP:
        if QApplication.instance() is None:
            QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)  # noqa: FBT003
            QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)  # noqa: FBT003
        app = QApplication.instance() or QApplication(sys.argv[:1])
        fonte = app.font()
        fonte.setPointSize(FONTE_BASE_PT)
        app.setFont(fonte)
        _APP.append(app)
    return _APP[0]


def _novo_dialogo(titulo: str) -> QDialog:
    dlg = QDialog()
    dlg.setWindowTitle(titulo)
    dlg.setWindowFlag(Qt.WindowContextHelpButtonHint, False)  # noqa: FBT003
    dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)  # noqa: FBT003
    return dlg


def _rotulo(texto: str, *, acrescimo_pt: int = 0, negrito: bool = False) -> QLabel:
    rotulo = QLabel(texto)
    fonte = rotulo.font()
    fonte.setPointSize(fonte.pointSize() + acrescimo_pt)
    fonte.setBold(negrito)
    rotulo.setFont(fonte)
    rotulo.setWordWrap(True)
    return rotulo


def _executar(dlg: QDialog) -> None:
    app = _aplicacao()
    dlg.activateWindow()
    dlg.raise_()
    dlg.exec_()
    app.processEvents()  # fecha a janela de fato antes de a câmera abrir


# ---------------------------------------------------------------------------
# 1. Apelido
# ---------------------------------------------------------------------------
def perguntar_apelido(existentes: list[str]) -> str | None:
    """Janela de escolha do apelido do perfil.

    Args:
        existentes: apelidos com perfil salvo, oferecidos na lista.

    Returns:
        O apelido digitado/escolhido, "anonimo" se a pessoa optar por não usar
        perfil, ou None se fechar a janela.
    """
    _aplicacao()

    dlg = _novo_dialogo("Monitor de Fadiga — Perfil")
    dlg.setMinimumWidth(540)

    campo = QComboBox()
    campo.setEditable(True)
    campo.addItems(existentes)
    campo.setCurrentIndex(-1)
    campo.lineEdit().setPlaceholderText("ex.: arthur")
    campo.lineEdit().setMaxLength(APELIDO_TAMANHO_MAX)
    # Mesmas regras de parsers.normalizar_usuario (o apelido vira nome de arquivo).
    campo.setValidator(QRegExpValidator(QRegExp(REGEX_APELIDO_DIGITAVEL)))

    btn_ok = QPushButton("Continuar")
    btn_ok.setDefault(True)
    btn_ok.setEnabled(False)
    btn_anon = QPushButton("Entrar como anônimo")
    btn_anon.setAutoDefault(False)
    campo.editTextChanged.connect(lambda t: btn_ok.setEnabled(bool(t.strip())))

    resultado: dict[str, str | None] = {"valor": None}

    def escolher(valor: str) -> None:
        resultado["valor"] = valor
        dlg.accept()

    btn_ok.clicked.connect(lambda: escolher(campo.currentText().strip()))
    btn_anon.clicked.connect(lambda: escolher(ANONIMO))

    botoes = QHBoxLayout()
    botoes.addWidget(btn_anon)
    botoes.addStretch(1)
    botoes.addWidget(btn_ok)

    layout = QVBoxLayout(dlg)
    layout.addWidget(_rotulo("Quem vai usar o monitor?", acrescimo_pt=4, negrito=True))
    layout.addWidget(
        _rotulo(
            "Digite um apelido (letras, números, '-' ou '_') ou escolha um já "
            "usado. O perfil guarda só a sua calibração — com ele, a calibração "
            "de 10 s é dispensada nas próximas sessões."
        )
    )
    layout.addWidget(campo)
    layout.addLayout(botoes)

    _executar(dlg)
    return resultado["valor"]


# ---------------------------------------------------------------------------
# 2. Termo de consentimento (LGPD)
# ---------------------------------------------------------------------------
def perguntar_consentimento(usuario: str) -> bool | None:
    """Janela do Termo de Consentimento de uso de imagem.

    Args:
        usuario: apelido, usado só na saudação.

    Returns:
        True (autoriza exibir o rosto), False (rosto borrado) ou None se a
        pessoa fechou o termo sem responder — nesse caso NADA deve ser
        registrado como consentimento.
    """
    _aplicacao()

    dlg = _novo_dialogo(TITULO)
    dlg.setMinimumSize(640, 600)
    dlg.resize(820, 780)

    corpo = QTextBrowser()
    corpo.setHtml(texto_html(usuario))
    corpo.setOpenExternalLinks(False)

    leu = QCheckBox("Li e compreendi o termo acima.")

    # Mesmo peso visual e nenhum botão padrão: a interface não induz a resposta.
    btn_sim = QPushButton("Sim — exibir meu rosto")
    btn_nao = QPushButton("Não — exibir meu rosto borrado")
    for btn in (btn_sim, btn_nao):
        btn.setEnabled(False)
        btn.setAutoDefault(False)
        btn.setDefault(False)
        btn.setMinimumHeight(42)
        leu.toggled.connect(btn.setEnabled)

    decisao: dict[str, bool | None] = {"valor": None}

    def escolher(*, valor: bool) -> None:
        decisao["valor"] = valor
        dlg.accept()

    btn_sim.clicked.connect(lambda: escolher(valor=True))
    btn_nao.clicked.connect(lambda: escolher(valor=False))

    botoes = QHBoxLayout()
    botoes.addWidget(btn_sim)
    botoes.addWidget(btn_nao)

    layout = QVBoxLayout(dlg)
    layout.addWidget(_rotulo(TITULO, acrescimo_pt=4, negrito=True))
    layout.addWidget(corpo, stretch=1)
    layout.addWidget(leu)
    layout.addWidget(_rotulo(PERGUNTA, negrito=True))
    layout.addLayout(botoes)

    _executar(dlg)
    return decisao["valor"]


# ---------------------------------------------------------------------------
# 3. Fim da sessão: ver o relatório?
# ---------------------------------------------------------------------------
def perguntar_ver_relatorio(amostras: int) -> bool:
    """Pergunta, ao fim da sessão, se a pessoa quer ver o painel de telemetria.

    Args:
        amostras: quantas amostras esta sessão registrou (mostrado na janela).

    Returns:
        True se a pessoa pediu para abrir o relatório.
    """
    _aplicacao()
    dlg = _novo_dialogo("Monitor de Fadiga — Sessão encerrada")
    dlg.setMinimumWidth(540)

    btn_ver = QPushButton("Ver relatório")
    btn_ver.setDefault(True)
    btn_fechar = QPushButton("Agora não")
    btn_fechar.setAutoDefault(False)

    resposta = {"ver": False}

    def ver() -> None:
        resposta["ver"] = True
        dlg.accept()

    btn_ver.clicked.connect(ver)
    btn_fechar.clicked.connect(dlg.reject)

    botoes = QHBoxLayout()
    botoes.addStretch(1)
    botoes.addWidget(btn_fechar)
    botoes.addWidget(btn_ver)

    layout = QVBoxLayout(dlg)
    layout.addWidget(_rotulo("Sessão encerrada", acrescimo_pt=4, negrito=True))
    layout.addWidget(
        _rotulo(
            f"Esta sessão registrou {amostras} amostra(s) de telemetria. Deseja "
            "ver as análises no painel (EAR, PERCLOS, piscadas, postura e "
            "Índice de Fadiga)? Ele abre no navegador e funciona sem internet."
        )
    )
    layout.addLayout(botoes)

    _executar(dlg)
    return resposta["ver"]


if __name__ == "__main__":
    # Só MOSTRA as janelas e imprime as escolhas; nada é gravado.
    # uv run src/janelas.py
    logging.basicConfig(level=logging.INFO)
    if ha_interface():
        apelido = perguntar_apelido(["exemplo"])
        print(f"Apelido: {apelido}")
        decisao = perguntar_consentimento(apelido or ANONIMO)
        print(f"Consentimento (não registrado): {decisao}")
        print(f"Ver relatório: {perguntar_ver_relatorio(42)}")
