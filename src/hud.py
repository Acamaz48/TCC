# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""hud.py — Camada de interface visual (HUD) desenhada sobre o frame de vídeo.

Contribuição original deste TCC. Concentra TODO o desenho de tela para manter o
main.py enxuto e, principalmente, para que o modo headless do Raspberry Pi possa
desligar a interface inteira num único ponto (config.json -> "hud"."habilitado").

Privacy by design (LGPD): tudo aqui é desenhado numa cópia em RAM que vai direto
para cv2.imshow e é descartada no frame seguinte. Nada é gravado nem transmitido.

Restrição de projeto: só OpenCV (rectangle, circle, putText, polylines,
addWeighted). Sem novas dependências — o alvo final é Raspberry Pi 4 / Jetson Nano.

ATENÇÃO ao texto: as fontes Hershey do OpenCV NÃO possuem acentuação. Escrever
"Atenção" com cv2.putText produz caracteres quebrados na tela. Por isso todo
texto passa por _ascii(), que remove os acentos na hora de desenhar — o código e
as mensagens de alerta continuam escritos em português correto.
"""

from __future__ import annotations

import operator
import sys
import time
import unicodedata
from collections import deque
from dataclasses import replace
from typing import TYPE_CHECKING, Protocol

import cv2
import numpy as np

from dto import IndiceDTO, MetricasFadigaDTO, PosturaDTO, QualidadeDTO
from metricas import BOCA, OLHO_DIR, OLHO_ESQ
from parsers import ANONIMO

if TYPE_CHECKING:
    from collections.abc import Sequence

# Tipos auxiliares: cor BGR, ponto (x, y) em pixels e entrada do painel
# (texto, cor, escala da fonte).
type Cor = tuple[int, int, int]
type Ponto = tuple[int, int]
type LinhaPainel = tuple[str, Cor, float]


class _Landmark(Protocol):
    """Landmark normalizado do MediaPipe: só as coordenadas usadas no desenho."""

    x: float
    y: float


# ---------------------------------------------------------------------------
# Paleta (OpenCV usa BGR, não RGB). O semáforo nunca comunica só pela cor:
# cada estado leva um rótulo textual ao lado, para leitor daltônico e para as
# capturas de tela em preto-e-branco da monografia.
# ---------------------------------------------------------------------------
BRANCO = (255, 255, 255)
CINZA_CLARO = (205, 205, 205)
CINZA = (140, 140, 140)
PRETO = (0, 0, 0)

VERDE = (76, 175, 80)
AMARELO = (0, 190, 245)
VERMELHO = (60, 60, 220)
AZUL = (214, 120, 42)

CORES_NIVEL = {"verde": VERDE, "amarelo": AMARELO, "vermelho": VERMELHO}
ROTULOS_NIVEL = {"verde": "OK", "amarelo": "ATENCAO", "vermelho": "PAUSA"}

# Cores dos quatro níveis do Índice de Fadiga (src/indice.py). O laranja do nível
# ALTO fica entre o amarelo e o vermelho, mantendo a progressão legível.
LARANJA = (0, 140, 255)
CORES_INDICE = {
    "BAIXO": VERDE,
    "MODERADO": AMARELO,
    "ALTO": LARANJA,
    "CRITICO": VERMELHO,
    "SEM SINAL": CINZA,
}

FONTE = cv2.FONT_HERSHEY_SIMPLEX

# Altura reservada no topo para o banner de alerta. É fixa mesmo quando não há
# banner: assim o painel e o semáforo nunca "pulam" quando um alerta dispara —
# um HUD que salta de posição atrapalha a leitura e estraga as capturas de tela.
TOPO_RESERVADO = 72

# Entradas do painel: (texto, cor, escala). A escala também define a altura
# da linha — títulos de seção e dicas são menores que os valores.
ESCALA_VALOR = 0.52
ESCALA_DICA = 0.40
ESCALA_SECAO = 0.42
# Fronteira entre texto grande (valores) e texto pequeno (dicas) no painel.
ESCALA_TEXTO_GRANDE = 0.5

# Mini-legenda de teclas: canto direito, logo abaixo do rótulo do semáforo
# (círculo em TOPO_RESERVADO + 44, raio 28, rótulo +22 px).
ESCALA_TECLAS = 0.42
PASSO_TECLAS = 19
MARGEM_TECLAS = 10
TOPO_TECLAS = TOPO_RESERVADO + 44 + 28 + 40

# Cor das faixas que sobram quando a janela tem proporção diferente do vídeo.
COR_FUNDO_JANELA = (24, 24, 24)

# A partir de quantos bocejos na sessão o semáforo passa para amarelo.
BOCEJOS_AMARELO = 2
# Pontos mínimos para traçar uma linha no mini-gráfico de EAR.
MIN_PONTOS_GRAFICO = 2
# Margem interna (px) do mini-gráfico de EAR.
PAD_GRAFICO = 10


# A decomposição NFKD resolve os acentos, mas descarta silenciosamente os sinais
# que não têm equivalente ASCII — um travessão simplesmente sumiria do banner,
# deixando "PAUSA RECOMENDADA  sinal de micro-sono". Traduzimos antes.
_SUBSTITUICOES = {"—": "-", "–": "-", "…": "...", "“": '"', "”": '"', "’": "'"}


def _ascii(texto: str) -> str:
    """Converte para ASCII: as fontes Hershey do OpenCV não têm acentuação.

    Returns:
        O texto sem acentos e com a pontuação tipográfica trocada por ASCII.
    """
    for origem, destino in _SUBSTITUICOES.items():
        texto = texto.replace(origem, destino)
    return (
        unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    )


def _texto_com_fundo(
    frame: np.ndarray,
    txt: str,
    org: Ponto,
    escala: float,
    cor: Cor,
    alpha: float = 0.55,
) -> None:
    """Texto sobre uma tarja escura — legível também sobre parede branca."""
    limpo = _ascii(txt)
    (tw, th), base = cv2.getTextSize(limpo, FONTE, escala, 1)
    x, y = org
    _retangulo_translucido(
        frame, (x - 6, y - th - 5), (x + tw + 6, y + base + 3), PRETO, alpha
    )
    cv2.putText(frame, limpo, (x, y), FONTE, escala, cor, 1, cv2.LINE_AA)


def _texto(
    frame: np.ndarray,
    txt: str,
    org: Ponto,
    escala: float = 0.55,
    cor: Cor = BRANCO,
    espessura: int = 1,
) -> None:
    """Texto simples, já convertido para ASCII (fontes Hershey)."""
    cv2.putText(frame, _ascii(txt), org, FONTE, escala, cor, espessura, cv2.LINE_AA)


def _retangulo_translucido(
    frame: np.ndarray,
    p1: Ponto,
    p2: Ponto,
    cor: Cor = PRETO,
    alpha: float = 0.55,
) -> None:
    """Retângulo semitransparente aplicado só na ROI — mais barato que copiar o frame.

    Recortar a região e misturar apenas ela custa uma fração do addWeighted sobre
    o frame inteiro, o que importa no orçamento de 50 ms/frame.
    """
    x1, y1 = max(0, p1[0]), max(0, p1[1])
    x2, y2 = min(frame.shape[1], p2[0]), min(frame.shape[0], p2[1])
    if x2 <= x1 or y2 <= y1:
        return
    roi = frame[y1:y2, x1:x2]
    cv2.addWeighted(
        roi, 1.0 - alpha, np.full_like(roi, cor, dtype=np.uint8), alpha, 0, roi
    )


def _linha_tracejada(
    frame: np.ndarray,
    x1: float,
    x2: float,
    y: float,
    cor: Cor,
    passo: int = 18,
    traco: int = 9,
    espessura: int = 1,
) -> None:
    """Linha horizontal tracejada — o OpenCV não tem tracejado nativo."""
    for x in range(int(x1), int(x2), passo):
        cv2.line(frame, (x, int(y)), (min(x + traco, int(x2)), int(y)), cor, espessura)


def _faixa_vertical(
    valores: list[float], ear_limiar: float | None
) -> tuple[float, float]:
    """Escala vertical do mini-gráfico de EAR, com margem acima e abaixo.

    A escala inclui o limiar para que a linha tracejada caiba sempre no
    quadro, mesmo quando o EAR fica todo acima ou todo abaixo dela.

    Returns:
        (valor mínimo exibido, amplitude exibida), já com a margem.
    """
    candidatos = valores + ([ear_limiar] if ear_limiar else [])
    v_min, v_max = min(candidatos), max(candidatos)
    margem = max(0.02, (v_max - v_min) * 0.15)
    v_min, v_max = v_min - margem, v_max + margem
    return v_min, max(1e-6, v_max - v_min)


def _rotulo_limiar(frame: np.ndarray, larg: int, y_lim: int, ear_limiar: float) -> None:
    """Rótulo do limiar de EAR, alinhado à direita sobre a linha tracejada."""
    # Posição calculada a partir da largura real do texto, não de um
    # recuo fixo: com recuo fixo o rótulo era cortado na borda direita.
    rotulo = f"limiar {ear_limiar:.3f}"
    (tw, _), _ = cv2.getTextSize(_ascii(rotulo), FONTE, 0.42, 1)
    _texto_com_fundo(frame, rotulo, (larg - tw - 16, y_lim - 8), 0.42, VERMELHO, 0.7)


# ---------------------------------------------------------------------------
# Índice agregado de fadiga (função pura — citável na monografia)
# ---------------------------------------------------------------------------
def nivel_fadiga(m: MetricasFadigaDTO | None, p: PosturaDTO, lim: dict) -> str:
    """Combina as métricas num único nível: "verde" | "amarelo" | "vermelho".

    Regra (a mesma que vai descrita na monografia como índice agregado):

      VERMELHO  micro-sono ativo
                OU PERCLOS >= limiar de alerta
                OU alerta de postura sustentado
      AMARELO   PERCLOS >= metade do limiar (fadiga ocular subindo)
                OU >= 2 bocejos na sessão
                OU postura ruim ainda sem completar o tempo de alerta
      VERDE     nenhum dos anteriores

    É uma função PURA: não lê relógio nem estado global, depende só dos
    argumentos. Isso a torna testável e reprodutível, o que é o motivo de ela
    existir separada do desenho.

    Testes de sanidade (esperado -> obtido):
      sem rosto (m=None)                                -> "verde"
      micro-sono ativo                                  -> "vermelho"
      PERCLOS P80 = 15 com limiar 15                    -> "vermelho"
      PERCLOS P80 = 8 com limiar 15                     -> "amarelo"
      PERCLOS P80 = 2 e 2 bocejos                       -> "amarelo"
      PERCLOS P80 = 2 e postura ruim (sem alerta ainda) -> "amarelo"
      PERCLOS P80 = 2, sem bocejos, postura ok          -> "verde"
    (verificáveis com `python src/hud.py --autoteste`)

    Returns:
        "verde", "amarelo" ou "vermelho".
    """
    if m is None:
        return "verde"

    limiar_perclos = float(lim["perclos_alerta_pct"])
    # Usa o P80 (métrica contínua), o mesmo PERCLOS do Índice de Fadiga: assim
    # o semáforo e o índice nunca se contradizem na tela.
    perclos = float(m.perclos_p80)

    if m.microsono or perclos >= limiar_perclos or p.alerta_postura:
        return "vermelho"
    if (
        perclos >= limiar_perclos / 2.0
        or int(m.bocejos_total) >= BOCEJOS_AMARELO
        or p.postura_ruim
    ):
        return "amarelo"
    return "verde"


# ---------------------------------------------------------------------------
# Classificação da iluminação do ambiente
# ---------------------------------------------------------------------------
def medir_brilho(frame: np.ndarray) -> float:
    """Brilho médio do frame (0–255) via luminância.

    Sub-amostra de 4 em 4 pixels antes de converter para cinza: a média de uma
    grade de 1/16 dos pixels é estatisticamente indistinguível da média completa
    para esta finalidade e custa uma fração do tempo. O main.py ainda por cima só
    chama isto a cada N frames (config "intervalo_brilho_frames").

    Returns:
        A luminância média, entre 0 e 255.
    """
    amostra = frame[::4, ::4]
    return float(cv2.cvtColor(amostra, cv2.COLOR_BGR2GRAY).mean())


def classificar_brilho(valor: float, faixas: dict) -> str:
    """Classifica o brilho nas faixas configuráveis do config.json.

    Returns:
        "BAIXA", "ADEQUADA" ou "ALTA".
    """
    if valor < float(faixas["baixa_max"]):
        return "BAIXA"
    if valor <= float(faixas["adequada_max"]):
        return "ADEQUADA"
    return "ALTA"


# ---------------------------------------------------------------------------
# Ajuste do frame ao tamanho da janela
# ---------------------------------------------------------------------------
def ajustar_a_janela(frame: np.ndarray, largura: int, altura: int) -> np.ndarray:
    """Encaixa o frame na área da janela, mantendo a proporção.

    O backend Win32 do OpenCV estica a imagem para preencher a janela
    redimensionável, deformando o rosto, e não suporta WINDOW_KEEPRATIO. Por
    isso a imagem já é entregue no tamanho exato da janela: redimensionada pelo
    maior fator que cabe, com faixas escuras nas sobras. Acontece depois do
    processamento, então não entra na latência medida.

    Returns:
        O frame no tamanho da janela, ou o próprio frame se o tamanho for
        inválido (janela minimizada) ou já coincidir.
    """
    alt, larg = frame.shape[:2]
    if largura <= 0 or altura <= 0 or (largura, altura) == (larg, alt):
        return frame
    escala = min(largura / larg, altura / alt)
    nova_larg = max(1, round(larg * escala))
    nova_alt = max(1, round(alt * escala))
    interpolacao = cv2.INTER_AREA if escala < 1 else cv2.INTER_LINEAR
    redimensionado = cv2.resize(
        frame, (nova_larg, nova_alt), interpolation=interpolacao
    )
    if (nova_larg, nova_alt) == (largura, altura):
        return redimensionado
    # copyMakeBorder cria as faixas direto; np.full com cor em tupla custava
    # ~13 ms num frame Full HD, contra ~0,5 ms daqui.
    esquerda = (largura - nova_larg) // 2
    topo = (altura - nova_alt) // 2
    return cv2.copyMakeBorder(
        redimensionado,
        topo,
        altura - nova_alt - topo,
        esquerda,
        largura - nova_larg - esquerda,
        cv2.BORDER_CONSTANT,
        value=COR_FUNDO_JANELA,
    )


# ---------------------------------------------------------------------------
# Painel detalhado (modo legenda). Cada seção é uma função própria: o painel
# cresceu a ponto de uma função única ficar difícil de ler e de revisar.
# ---------------------------------------------------------------------------
class _ConstrutorPainel:
    """Acumula as linhas do painel, cada uma com o seu papel visual."""

    def __init__(self) -> None:
        self.linhas: list[LinhaPainel] = []

    def secao(self, titulo: str) -> None:
        """Título de seção: cinza e fonte menor."""
        self.linhas.append((titulo, CINZA, ESCALA_SECAO))

    def valor(self, txt: str, cor: Cor = BRANCO) -> None:
        """Valor medido, em destaque."""
        self.linhas.append((txt, cor, ESCALA_VALOR))

    def dica(self, txt: str) -> None:
        """Explicação curta que pende do valor logo acima."""
        self.linhas.append((txt, CINZA, ESCALA_DICA))


def _painel_indice(c: _ConstrutorPainel, estado: dict) -> None:
    """Seção do Índice de Fadiga, com os dois fatores que mais pesam."""
    idc: IndiceDTO = estado.get("indice") or IndiceDTO.sem_sinal()
    if idc.indice is None:
        return
    c.secao("INDICE DE FADIGA")
    c.valor(
        f"{idc.indice:.0f}/100   {idc.nivel}",
        CORES_INDICE.get(idc.nivel, BRANCO),
    )
    maiores = sorted(
        idc.contribuicoes.items(),
        key=operator.itemgetter(1),
        reverse=True,
    )[:2]
    if maiores and maiores[0][1] > 0:
        c.dica("puxado por " + ", ".join(f"{k} ({v:.0f})" for k, v in maiores if v > 0))
    else:
        c.dica("media ponderada de PERCLOS, micro-sono, postura e bocejos")


def _painel_olhos_medidos(
    c: _ConstrutorPainel, m: MetricasFadigaDTO, estado: dict, lim: dict
) -> None:
    """Valores dos olhos quando há métricas: EAR, PERCLOS e piscadas."""
    limiar_ear = estado.get("ear_limiar")
    c.valor(f"EAR {m.ear:.3f}", VERMELHO if m.microsono else BRANCO)
    c.dica(
        "abertura dos olhos"
        + (f" - fechado abaixo de {limiar_ear:.3f}" if limiar_ear else "")
    )
    alerta_perclos = float(lim["perclos_alerta_pct"])
    c.valor(
        f"PERCLOS P80 {m.perclos_p80:.0f}%",
        VERMELHO if m.perclos_p80 >= alerta_perclos else BRANCO,
    )
    c.dica(f"tempo com olho >=80% fechado - alerta > {alerta_perclos:.0f}%")
    # A versão por limiar entra como nota da mesma métrica, e não como
    # linha própria: ela existe só para comparação na monografia, e o
    # painel precisa caber na altura do frame.
    c.dica(f"(por limiar, para comparar: {m.perclos_simples:.0f}%)")
    alerta_pisc = int(lim["piscadas_min_alerta"])
    c.valor(
        f"Piscadas {m.piscadas_por_min}/min",
        VERMELHO if m.piscadas_por_min > alerta_pisc else BRANCO,
    )
    dur = m.duracao_piscada_s
    desvio = estado.get("desvio_piscada_pct")
    if dur and desvio is not None:
        c.dica(
            f"alerta > {alerta_pisc}/min - duracao {dur * 1000:.0f} ms "
            f"({desvio:+.0f}% da sua tipica)"
        )
    elif dur:
        c.dica(f"alerta > {alerta_pisc}/min - duracao {dur * 1000:.0f} ms")
    else:
        c.dica(f"alerta > {alerta_pisc}/min")


def _painel_olhos(c: _ConstrutorPainel, estado: dict, lim: dict) -> None:
    """Seção dos olhos, ou o motivo de não haver métricas no momento."""
    c.secao("OLHOS")
    m = estado.get("m")
    if m is not None:
        _painel_olhos_medidos(c, m, estado, lim)
    elif estado.get("calibrando"):
        c.valor("Calibrando o EAR...", AMARELO)
        c.dica("medindo a abertura natural dos seus olhos")
    elif estado.get("landmarks") is not None:
        # Distinção que importa: o rosto ESTÁ em quadro, mas o frame foi
        # reprovado pelo filtro de qualidade. Dizer "rosto nao detectado"
        # aqui mandaria o usuário resolver o problema errado.
        c.valor("Sinal insuficiente", VERMELHO)
        c.dica("rosto detectado, mas o frame nao e confiavel - veja abaixo")
    else:
        c.valor("Rosto nao detectado", VERMELHO)
        c.dica("aproxime-se ou melhore a iluminacao")


def _painel_boca_postura(c: _ConstrutorPainel, estado: dict, lim: dict) -> None:
    """Seções da boca (bocejos) e da postura cervical."""
    m: MetricasFadigaDTO | None = estado.get("m")
    p: PosturaDTO = estado.get("p") or PosturaDTO.sem_rosto()
    if m is not None:
        c.secao("BOCA")
        c.valor(f"MAR {m.mar:.3f}", VERMELHO if m.bocejando else BRANCO)
        c.dica(f"abertura da boca - bocejo > {float(lim['mar_bocejo']):.2f}")
        c.valor(f"Bocejos {m.bocejos_total} na sessao")

    if p.pitch is not None:
        c.secao("POSTURA CERVICAL")
        cor_p = VERMELHO if p.postura_ruim else BRANCO
        c.valor(f"Pitch {p.pitch:.0f}   Roll {p.roll:.0f}", cor_p)
        c.dica(
            f"frontal ate +-{float(lim['inclinacao_frontal_graus']):.0f}, "
            f"lateral ate +-{float(lim['inclinacao_lateral_graus']):.0f}"
        )
        if p.alerta_postura:
            c.dica(
                f"inadequada ha mais de {float(lim['postura_segundos_alerta']):.0f}s"
            )


def _painel_ambiente(
    c: _ConstrutorPainel, estado: dict, lim: dict, faixas: dict
) -> None:
    """Ambiente, qualidade do sinal, desempenho e sessão.

    Ficam sob uma única seção porque são todos "condições da medição", e não
    indicadores de fadiga.
    """
    c.secao("AMBIENTE E SINAL")
    luz = estado.get("luz")
    if luz:
        classe, brilho = luz
        c.valor(
            f"Luz {classe} ({brilho:.0f})",
            BRANCO if classe == "ADEQUADA" else AMARELO,
        )
        c.dica(
            f"brilho medio 0-255 - adequado "
            f"{float(faixas.get('baixa_max', 80)):.0f} a "
            f"{float(faixas.get('adequada_max', 180)):.0f}"
        )

    q: QualidadeDTO | None = estado.get("qualidade")
    if q is not None:
        c.valor(
            f"Qualidade do sinal {float(q.score):.2f}",
            BRANCO if q.utilizavel else VERMELHO,
        )
        if q.utilizavel:
            c.dica("frame confiavel - metricas sendo atualizadas")
        else:
            c.dica(f"DESCARTADO ({q.motivo}) - metricas congeladas")

    lat = float(estado.get("latencia_ms", 0.0))
    limite = float(lim["latencia_max_ms"])
    c.valor(
        f"Latencia {lat:.0f} ms   {estado.get('fps', 0.0):.0f} fps",
        BRANCO if lat <= limite else VERMELHO,
    )
    c.dica(f"requisito do projeto: ate {limite:.0f} ms por frame")

    seg = int(estado.get("sessao_s", 0))
    usuario = estado.get("usuario")
    rotulo_sessao = f"Sessao {seg // 60:02d}:{seg % 60:02d}"
    if usuario and usuario != ANONIMO:
        rotulo_sessao += f"   perfil: {usuario}"
    c.valor(rotulo_sessao, CINZA_CLARO)


# ---------------------------------------------------------------------------
class HUD:
    """Desenha a interface sobre o frame. Todo elemento é ligável pelo config.

    Uso:
        hud = HUD(cfg)
        hud.acionar_banner("Sinal de micro-sono. Faça uma pausa.")   # quando alertar
        hud.desenhar(frame, estado)
    """

    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self.lim = cfg["limiares"]
        h = cfg.get("hud", {})
        self.h = h

        self.habilitado = bool(h.get("habilitado", True))
        self.painel_lateral = bool(h.get("painel_lateral", True))
        self.semaforo = bool(h.get("semaforo", True))
        self.grafico_ear = bool(h.get("grafico_ear", True))
        self.barra_calibracao = bool(h.get("barra_calibracao", True))
        self.banner_alerta = bool(h.get("banner_alerta", True))
        self.enquadramento = bool(h.get("desenhar_enquadramento", True))
        self.landmarks = bool(h.get("desenhar_landmarks", False))
        # Painel com o significado e o limiar de cada métrica. Ligado por padrão
        # porque a tela também é material de apresentação: quem assiste à defesa
        # não sabe o que é EAR nem PERCLOS. Alternável em tempo real pela tecla 'l'.
        self.legenda_detalhada = bool(h.get("legenda_detalhada", True))
        self.aviso_qualidade = bool(h.get("aviso_qualidade", True))
        # Mini-legenda das teclas com o estado atual de cada alternância. Fica
        # visível mesmo com o HUD desligado pela tecla 'h' — é ela que mostra
        # como religá-lo.
        self.legenda_teclas = bool(h.get("legenda_teclas", True))

        self.banner_segundos = float(h.get("banner_segundos", 4.0))
        self.grafico_segundos = float(h.get("grafico_segundos", 10.0))
        self.altura_grafico = int(h.get("altura_grafico_px", 120))

        # Histórico do mini-gráfico: (timestamp, ear). O maxlen é um teto de
        # segurança; o corte real é por tempo, dentro de _desenhar_grafico_ear.
        self._historico: deque[tuple[float, float]] = deque(maxlen=1200)
        self._banner_texto: str | None = None
        self._banner_ate: float = 0.0

    # -- API pública --------------------------------------------------------
    def acionar_banner(self, mensagem: str) -> None:
        """Mostra o banner por N segundos. Chamado pelo main ao emitir um alerta.

        Fica atrelado ao retorno de GerenciadorAlertas.emitir(), de modo que o
        banner respeita exatamente o mesmo cooldown de 120 s do MQTT — não existe
        um segundo controle de tempo que pudesse divergir do primeiro.
        """
        self._banner_texto = mensagem
        self._banner_ate = time.monotonic() + self.banner_segundos

    def registrar_ear(self, ear: float) -> None:
        """Alimenta o mini-gráfico. Barato o bastante para rodar todo frame."""
        self._historico.append((time.monotonic(), ear))

    def desenhar(self, frame: np.ndarray, estado: dict) -> np.ndarray:
        """Desenha o HUD inteiro sobre `frame` (modificado in-place).

        `estado` reúne tudo que o HUD precisa saber, para que ele não tenha
        nenhuma dependência dos objetos de domínio do main:
            m           dict de métricas ou None (sem rosto / calibrando)
            p           dict de postura
            landmarks   landmarks do MediaPipe ou None
            latencia_ms float
            fps         float
            luz         (classe:str, valor:float) ou None
            calibrando  bool
            progresso   float 0.0–1.0
            sessao_s    float — segundos desde o início da sessão
            ear_limiar  float | None — limiar calibrado, para o gráfico
            privacidade          bool — rosto borrado agora (tecla 'p')
            privacidade_travada  bool — sem consentimento: borrão não desliga

        Returns:
            O próprio `frame`, já com o HUD desenhado.
        """
        alt, larg = frame.shape[:2]
        if not self.habilitado:
            if self.legenda_teclas:
                self._desenhar_legenda_teclas(frame, larg, estado)
            return frame

        m: MetricasFadigaDTO | None = estado.get("m")
        p: PosturaDTO = estado.get("p") or PosturaDTO.sem_rosto()
        landmarks = estado.get("landmarks")

        if self.enquadramento and landmarks is not None:
            nivel = nivel_fadiga(m, p, self.lim)
            self._desenhar_enquadramento(frame, landmarks, larg, alt, nivel)

        if self.grafico_ear:
            self._desenhar_grafico_ear(frame, larg, alt, estado.get("ear_limiar"))

        if self.painel_lateral:
            self._desenhar_painel(frame, estado)

        if self.semaforo:
            self._desenhar_semaforo(frame, larg, m, p, tem_rosto=landmarks is not None)

        self._desenhar_sobreposicoes(frame, larg, alt, estado)
        return frame

    def _desenhar_sobreposicoes(
        self, frame: np.ndarray, larg: int, alt: int, estado: dict
    ) -> None:
        """Elementos por cima de tudo: calibração, avisos, teclas e banner."""
        if self.barra_calibracao and estado.get("calibrando"):
            self._desenhar_barra_calibracao(
                frame, larg, alt, float(estado.get("progresso", 0.0))
            )

        if self.aviso_qualidade:
            self._desenhar_aviso_qualidade(frame, larg, alt, estado.get("qualidade"))

        if self.legenda_teclas:
            self._desenhar_legenda_teclas(frame, larg, estado)

        if self.banner_alerta:
            self._desenhar_banner(frame, larg)

    def linhas_teclas(self, estado: dict) -> list[tuple[str, Cor]]:
        """Texto da mini-legenda de teclas, com o estado atual de cada uma.

        Separado do desenho para poder ser testado sem frame.

        Returns:
            Pares (texto, cor), um por tecla.
        """
        if estado.get("privacidade_travada"):
            # Sem consentimento o borrão não desliga: a tecla não faz nada.
            privacidade = ("p  privacidade: SEMPRE LIGADA", CINZA)
        elif estado.get("privacidade"):
            privacidade = ("p  privacidade: LIGADA", AMARELO)
        else:
            privacidade = ("p  privacidade: desligada", BRANCO)
        return [
            ("q  sair", BRANCO),
            ("c  recalibrar", BRANCO),
            privacidade,
            (
                f"h  HUD: {'ligado' if self.habilitado else 'DESLIGADO'}",
                BRANCO if self.habilitado else AMARELO,
            ),
            (
                f"l  legenda: {'detalhada' if self.legenda_detalhada else 'compacta'}",
                BRANCO,
            ),
        ]

    def _desenhar_legenda_teclas(
        self, frame: np.ndarray, larg: int, estado: dict
    ) -> None:
        """Mini-legenda das teclas no canto direito, abaixo do semáforo."""
        linhas = self.linhas_teclas(estado)
        largura = max(
            cv2.getTextSize(_ascii(txt), FONTE, ESCALA_TECLAS, 1)[0][0]
            for txt, _ in linhas
        )
        x2 = larg - MARGEM_TECLAS
        x1 = x2 - largura - 2 * MARGEM_TECLAS
        y1 = TOPO_TECLAS
        y2 = y1 + PASSO_TECLAS * (len(linhas) + 1) + MARGEM_TECLAS // 2
        _retangulo_translucido(frame, (x1, y1), (x2, y2), PRETO, 0.55)
        y = y1 + PASSO_TECLAS
        _texto(frame, "TECLAS", (x1 + MARGEM_TECLAS, y), ESCALA_SECAO, CINZA)
        for txt, cor in linhas:
            y += PASSO_TECLAS
            _texto(frame, txt, (x1 + MARGEM_TECLAS, y), ESCALA_TECLAS, cor)

    def _desenhar_aviso_qualidade(
        self, frame: np.ndarray, larg: int, alt: int, q: QualidadeDTO | None
    ) -> None:
        """Aviso discreto de que o frame foi descartado por sinal ruim.

        Discreto de propósito: não é um alerta de fadiga, é uma informação sobre
        a captura. Fica no canto inferior direito, fora do caminho do rosto e do
        mini-gráfico, para não competir com o banner nem com o semáforo.
        """
        if q is None or q.utilizavel:
            return
        y = alt - (self.altura_grafico if self.grafico_ear else 0) - 16
        texto = f"sinal ruim ({q.motivo}) - metricas pausadas"
        (tw, _), _ = cv2.getTextSize(_ascii(texto), FONTE, 0.46, 1)
        _texto_com_fundo(frame, texto, (larg - tw - 20, y), 0.46, AMARELO, 0.7)

    # -- elementos ----------------------------------------------------------
    def _desenhar_enquadramento(
        self,
        frame: np.ndarray,
        landmarks: Sequence[_Landmark],
        larg: int,
        alt: int,
        nivel: str,
    ) -> None:
        """Retângulos no rosto, olhos e boca; a cor do rosto segue o nível."""
        xs = np.fromiter((p.x for p in landmarks), dtype=np.float32) * larg
        ys = np.fromiter((p.y for p in landmarks), dtype=np.float32) * alt
        x1, x2 = int(xs.min()), int(xs.max())
        y1, y2 = int(ys.min()), int(ys.max())
        margem = 12
        cv2.rectangle(
            frame,
            (x1 - margem, y1 - margem),
            (x2 + margem, y2 + margem),
            CORES_NIVEL[nivel],
            2,
        )

        def caixa(indices: Sequence[int], cor: Cor) -> None:
            px = [int(landmarks[i].x * larg) for i in indices]
            py = [int(landmarks[i].y * alt) for i in indices]
            cv2.rectangle(
                frame, (min(px) - 6, min(py) - 6), (max(px) + 6, max(py) + 6), cor, 1
            )

        caixa(OLHO_ESQ, AZUL)
        caixa(OLHO_DIR, AZUL)
        caixa(list(BOCA.values()), AZUL)

        if self.landmarks:
            for indices in (OLHO_ESQ, OLHO_DIR, list(BOCA.values())):
                for i in indices:
                    cv2.circle(
                        frame,
                        (int(landmarks[i].x * larg), int(landmarks[i].y * alt)),
                        1,
                        BRANCO,
                        -1,
                    )

    def _linhas_compactas(self, estado: dict) -> list[LinhaPainel]:
        """Modo enxuto: só os números, para uso diário.

        Returns:
            As linhas do painel, como (texto, cor, escala).
        """
        m: MetricasFadigaDTO | None = estado.get("m")
        p: PosturaDTO = estado.get("p") or PosturaDTO.sem_rosto()
        luz = estado.get("luz")
        idc: IndiceDTO = estado.get("indice") or IndiceDTO.sem_sinal()
        linhas: list[LinhaPainel] = []
        if idc.indice is not None:
            linhas.append((
                f"Fadiga {idc.indice:.0f}/100  {idc.nivel}",
                CORES_INDICE.get(idc.nivel, BRANCO),
                ESCALA_VALOR,
            ))
        if m is not None:
            linhas.extend((
                (
                    f"EAR {m.ear:.3f}   MAR {m.mar:.3f}",
                    BRANCO,
                    ESCALA_VALOR,
                ),
                (
                    (f"P80 {m.perclos_p80:.0f}%   piscadas {m.piscadas_por_min}/min"),
                    CINZA_CLARO,
                    ESCALA_VALOR,
                ),
                (
                    f"bocejos {m.bocejos_total}",
                    CINZA_CLARO,
                    ESCALA_VALOR,
                ),
            ))
        elif estado.get("calibrando"):
            linhas.append(("Calibrando...", AMARELO, ESCALA_VALOR))
        else:
            linhas.append(("Rosto nao detectado", VERMELHO, ESCALA_VALOR))

        if p.pitch is not None:
            cor_p = VERMELHO if p.postura_ruim else CINZA_CLARO
            linhas.append((
                f"pitch {p.pitch:.0f}   roll {p.roll:.0f}",
                cor_p,
                ESCALA_VALOR,
            ))
        if luz:
            classe, valor = luz
            linhas.append((
                f"Luz: {classe} ({valor:.0f})",
                CINZA_CLARO if classe == "ADEQUADA" else AMARELO,
                ESCALA_VALOR,
            ))

        lat = float(estado.get("latencia_ms", 0.0))
        limite = float(self.lim["latencia_max_ms"])
        linhas.append((
            f"lat {lat:.0f} ms   {estado.get('fps', 0.0):.0f} fps",
            CINZA_CLARO if lat <= limite else VERMELHO,
            ESCALA_VALOR,
        ))
        seg = int(estado.get("sessao_s", 0))
        linhas.append((
            f"sessao {seg // 60:02d}:{seg % 60:02d}",
            CINZA,
            ESCALA_VALOR,
        ))
        return linhas

    def _linhas_detalhadas(self, estado: dict) -> list[LinhaPainel]:
        """Modo legenda: cada métrica vem com o que significa e qual é o limiar.

        Existe para a apresentação e para as capturas de tela da monografia: um
        avaliador que nunca ouviu falar de EAR ou PERCLOS precisa entender a tela
        sem consultar o texto. Cada valor aparece com a sua unidade e o limiar
        contra o qual está sendo comparado, e fica vermelho quando o ultrapassa.

        Returns:
            As linhas do painel, como (texto, cor, escala).
        """
        c = _ConstrutorPainel()
        _painel_indice(c, estado)
        _painel_olhos(c, estado, self.lim)
        _painel_boca_postura(c, estado, self.lim)
        _painel_ambiente(c, estado, self.lim, self.h.get("brilho", {}))
        return c.linhas

    def _desenhar_painel(self, frame: np.ndarray, estado: dict) -> None:
        """Painel escuro semitransparente — legível até sobre parede branca."""
        if self.legenda_detalhada:
            linhas = self._linhas_detalhadas(estado)
            largura_painel = 400
        else:
            linhas = self._linhas_compactas(estado)
            largura_painel = 330

        # A altura acompanha o conteúdo, e cada linha ocupa o espaço proporcional
        # ao seu papel: assim o painel nunca sobra nem corta texto, qualquer que
        # seja a combinação de seções visíveis no momento. O título de seção
        # recebe o maior passo — é o espaço em branco acima dele que faz a
        # separação entre grupos ser percebida.
        def passo_de(escala: float) -> int:
            if escala == ESCALA_SECAO:
                return 26
            return 22 if escala >= ESCALA_TEXTO_GRANDE else 15

        x, y = 16, TOPO_RESERVADO + 16
        alturas = [passo_de(e) for _, _, e in linhas]
        altura_painel = 16 + sum(alturas)

        # Trava de segurança: o painel cresce com o conteúdo e, com todas as
        # seções visíveis, poderia ultrapassar a altura do frame — o texto
        # excedente cairia fora da imagem sem aviso nenhum. Se isso acontecer,
        # comprimimos os passos até caber, em vez de cortar informação.
        disponivel = frame.shape[0] - y - 12
        if altura_painel > disponivel and altura_painel > 0:
            escala_v = disponivel / altura_painel
            alturas = [max(11, int(a * escala_v)) for a in alturas]
            altura_painel = 16 + sum(alturas)

        _retangulo_translucido(frame, (x, y), (x + largura_painel, y + altura_painel))

        cursor = y + 10
        for (txt, cor, escala), passo in zip(linhas, alturas, strict=True):
            cursor += passo
            # Só as dicas são recuadas — elas pendem do valor logo acima. Títulos
            # de seção e valores ficam alinhados na margem esquerda do painel.
            recuo = 22 if escala == ESCALA_DICA else 14
            _texto(frame, txt, (x + recuo, cursor - 6), escala, cor)

    def _desenhar_semaforo(
        self,
        frame: np.ndarray,
        larg: int,
        m: MetricasFadigaDTO | None,
        p: PosturaDTO,
        *,
        tem_rosto: bool,
    ) -> None:
        """Círculo de estado no canto superior direito, sempre com rótulo textual."""
        cx, cy, raio = larg - 60, TOPO_RESERVADO + 44, 28
        if not tem_rosto:
            cor, rotulo = CINZA, "SEM ROSTO"
        else:
            nivel = nivel_fadiga(m, p, self.lim)
            cor, rotulo = CORES_NIVEL[nivel], ROTULOS_NIVEL[nivel]

        cv2.circle(frame, (cx, cy), raio + 3, PRETO, -1)  # contorno para destacar
        cv2.circle(frame, (cx, cy), raio, cor, -1)
        (tw, _), _ = cv2.getTextSize(_ascii(rotulo), FONTE, 0.48, 1)
        _texto_com_fundo(frame, rotulo, (cx - tw // 2, cy + raio + 22), 0.48, cor)

    def _desenhar_grafico_ear(
        self, frame: np.ndarray, larg: int, alt: int, ear_limiar: float | None
    ) -> None:
        """Faixa no rodapé com os últimos N segundos de EAR. Piscadas viram vales."""
        if len(self._historico) < MIN_PONTOS_GRAFICO:
            return
        agora = time.monotonic()
        corte = agora - self.grafico_segundos
        pontos = [(t, v) for t, v in self._historico if t >= corte]
        if len(pontos) < MIN_PONTOS_GRAFICO:
            return

        topo = alt - self.altura_grafico
        _retangulo_translucido(frame, (0, topo), (larg, alt), PRETO, 0.60)

        v_min, amplitude = _faixa_vertical([v for _, v in pontos], ear_limiar)
        y0, y1 = topo + PAD_GRAFICO, alt - PAD_GRAFICO - 14

        def para_y(v: float) -> int:
            return int(y1 - (v - v_min) / amplitude * (y1 - y0))

        t0 = pontos[0][0]
        span = max(1e-6, agora - t0)
        xy = np.array(
            [[int((t - t0) / span * (larg - 1)), para_y(v)] for t, v in pontos],
            dtype=np.int32,
        )
        if ear_limiar:
            y_lim = para_y(ear_limiar)
            _linha_tracejada(frame, 0, larg, y_lim, VERMELHO)
            _rotulo_limiar(frame, larg, y_lim, ear_limiar)

        cv2.polylines(
            frame, [xy], isClosed=False, color=VERDE, thickness=2, lineType=cv2.LINE_AA
        )
        _texto(
            frame,
            f"EAR - ultimos {self.grafico_segundos:.0f} s",
            (10, alt - 8),
            0.42,
            CINZA_CLARO,
        )

    @staticmethod
    def _desenhar_barra_calibracao(
        frame: np.ndarray, larg: int, alt: int, progresso: float
    ) -> None:
        """Barra de progresso da calibração, centralizada."""
        progresso = min(1.0, max(0.0, progresso))
        x1, x2 = int(larg * 0.20), int(larg * 0.76)
        y = int(alt * 0.58)
        altura = 26

        # O painel vai até x2 + 76 para o rótulo de porcentagem, desenhado à
        # direita da barra, caber dentro dele em vez de ficar cortado na borda.
        _retangulo_translucido(
            frame, (x1 - 14, y - 52), (x2 + 76, y + altura + 16), PRETO, 0.60
        )
        _texto(
            frame,
            "Calibrando: mantenha postura confortável e olhos abertos",
            (x1, y - 20),
            0.58,
            BRANCO,
        )
        cv2.rectangle(frame, (x1, y), (x2, y + altura), CINZA, 1)
        preenchido = int(x1 + (x2 - x1) * progresso)
        if preenchido > x1 + 1:
            cv2.rectangle(
                frame, (x1 + 1, y + 1), (preenchido, y + altura - 1), AMARELO, -1
            )
        _texto(
            frame, f"{progresso * 100:.0f}%", (x2 + 18, y + altura - 6), 0.55, BRANCO
        )

    def _desenhar_banner(self, frame: np.ndarray, larg: int) -> None:
        """Banner vermelho no topo enquanto o alerta estiver na janela de tempo."""
        if self._banner_texto is None or time.monotonic() > self._banner_ate:
            return
        _retangulo_translucido(
            frame, (0, 0), (larg, TOPO_RESERVADO - 12), VERMELHO, 0.72
        )
        texto = _ascii(self._banner_texto)
        (tw, _), _ = cv2.getTextSize(texto, FONTE, 0.78, 2)
        _texto(
            frame,
            self._banner_texto,
            (max(12, (larg - tw) // 2), TOPO_RESERVADO - 34),
            0.78,
            BRANCO,
            2,
        )


# ---------------------------------------------------------------------------
# Autoteste da função pura — `python src/hud.py --autoteste`
# ---------------------------------------------------------------------------
def _autoteste() -> int:
    lim = {"perclos_alerta_pct": 15.0}
    vazia_p = PosturaDTO.sem_rosto()
    m_zero = MetricasFadigaDTO(
        ear=0.3,
        ear_suave=0.3,
        abertura=1.0,
        mar=0.0,
        olho_fechado=False,
        microsono=False,
        microsono_episodios=0,
        piscadas_por_min=0,
        duracao_piscada_s=None,
        perclos_p80=0.0,
        perclos_simples=0.0,
        bocejos_total=0,
        bocejando=False,
    )

    def met(**kw: float) -> MetricasFadigaDTO:
        return replace(m_zero, **kw)

    casos = [
        ("sem rosto", None, vazia_p, "verde"),
        ("micro-sono", met(microsono=True), vazia_p, "vermelho"),
        ("perclos no limiar", met(perclos_p80=15.0), vazia_p, "vermelho"),
        ("perclos acima", met(perclos_p80=40.0), vazia_p, "vermelho"),
        (
            "alerta de postura",
            met(),
            replace(vazia_p, postura_ruim=True, alerta_postura=True),
            "vermelho",
        ),
        ("perclos na metade", met(perclos_p80=8.0), vazia_p, "amarelo"),
        ("dois bocejos", met(bocejos_total=2), vazia_p, "amarelo"),
        (
            "postura ruim sem alerta",
            met(),
            replace(vazia_p, postura_ruim=True, alerta_postura=False),
            "amarelo",
        ),
        ("tudo normal", met(perclos_p80=2.0), vazia_p, "verde"),
        ("um bocejo só", met(bocejos_total=1), vazia_p, "verde"),
    ]

    falhas = 0
    for nome, m, p, esperado in casos:
        obtido = nivel_fadiga(m, p, lim)
        ok = obtido == esperado
        falhas += 0 if ok else 1
        print(
            f"  [{'ok ' if ok else 'FALHOU'}] {nome:28s} esperado={esperado:9s} "
            f"obtido={obtido}"
        )
    print(f"\n{len(casos) - falhas}/{len(casos)} casos passaram.")
    return 1 if falhas else 0


if __name__ == "__main__":
    if "--autoteste" in sys.argv:
        raise SystemExit(_autoteste())
    print(__doc__)
