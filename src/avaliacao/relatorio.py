# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
r"""relatorio.py — Relatório visual de uma sessão de telemetria (Etapa A).

Contribuição original deste TCC. Lê um CSV gerado por src/armazenamento.py e
produz as figuras e a tabela-resumo do capítulo de resultados da monografia:

  01_<rotulo>_ear.png        EAR no tempo + limiar + episódios de micro-sono
  02_<rotulo>_perclos.png    PERCLOS ao longo do tempo + limiar de alerta
  03_<rotulo>_piscadas.png   Piscadas por minuto + limiar de alerta
  04_<rotulo>_postura.png    Pitch e roll cervical + inclinação tolerada
  05_<rotulo>_latencia.png   Histograma de latência/frame + p95 + limite 50 ms
  resumo_<rotulo>.md / .csv  Tabela-resumo (média, desvio, p95, contagens)

IMPORTANTE — este script é 100% OFFLINE: nada aqui é importado por src/main.py,
portanto o matplotlib NÃO entra no loop de captura e não afeta o orçamento de
50 ms/frame nem o empacotamento para Raspberry Pi.

Uso:
    python src/avaliacao/relatorio.py telemetria_300-500lux.csv \
        --rotulo "300-500lux"
    python src/avaliacao/relatorio.py telemetria_fadiga.csv --sessao 1bed0226
    python src/avaliacao/relatorio.py telemetria_fadiga.csv --sessao todas

Observação metodológica: o CSV de telemetria não registra o limiar de EAR obtido
na calibração pessoal (src/metricas.py o mantém apenas em memória). Este relatório
portanto ESTIMA o limiar como mediana(EAR) x fator_limiar do config.json — o valor
aparece rotulado como "estimado" nos gráficos. Para a monografia, o ideal é passar
a persistir o limiar calibrado na telemetria; enquanto isso, anote-o manualmente do
log do console ("EAR calibrado: limiar = ...").
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import matplotlib as mpl

mpl.use("Agg")  # backend sem janela — obrigatório antes de importar o pyplot

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

RAIZ = Path(__file__).resolve().parent.parent.parent

# O console do Windows costuma abrir em cp1252, que não cobre os acentos nem os
# símbolos usados na tabela-resumo. Sem isto, um print derruba o script no fim de
# uma análise que já tinha dado certo.
# Fluxo redirecionado para algo sem reconfigure: segue com a codificação padrão.
for _fluxo in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, ValueError):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

# ---------------------------------------------------------------------------
# Paleta. Duas séries categóricas (azul/laranja) validadas para daltonismo:
# menor separação ΔE 24.7 sob protanopia (alvo >= 8) e 33.6 em visão normal.
# As cores de "status" são reservadas para limiares e alertas — nunca para dados.
# ---------------------------------------------------------------------------
SUPERFICIE = "#fcfcfb"
TINTA = "#0b0b0b"
TINTA_2 = "#52514e"
TINTA_MUDA = "#898781"
GRADE = "#e1e0d9"
EIXO = "#c3c2b7"

SERIE_1 = "#2a78d6"  # azul — série principal
SERIE_2 = "#eb6834"  # laranja — segunda série (roll)
CRITICO = "#d03b3b"  # limiares e episódios de alerta

LARGURA_LINHA = 2.0

# Abaixo desta fração do requisito de latência, a linha do requisito ficaria
# longe dos dados e achataria o histograma.
FRACAO_REQUISITO_VISIVEL = 0.6


# ---------------------------------------------------------------------------
# Carga de dados
# ---------------------------------------------------------------------------
def carregar_config(caminho: Path) -> dict:
    """Lê o config.json para que os limiares desenhados sejam os REAIS do sistema.

    Returns:
        O dicionário de configuração.
    """
    with Path(caminho).open(encoding="utf-8") as f:
        return json.load(f)


def carregar_telemetria(
    caminho_csv: Path, sessao: str | None
) -> tuple[pd.DataFrame, str]:
    """Lê o CSV e seleciona a sessão pedida.

    O CSV é append-only: rodar o main.py várias vezes acumula MÚLTIPLAS sessões
    no mesmo arquivo. Misturá-las num só gráfico produziria saltos de tempo sem
    sentido, então o padrão é usar apenas a última sessão gravada.

    Returns:
        A telemetria da sessão (com a coluna `minutos`) e o rótulo da sessão.

    Raises:
        SystemExit: se o CSV estiver vazio ou a sessão pedida não existir.
    """
    df = pd.read_csv(caminho_csv, parse_dates=["timestamp"])
    if df.empty:
        msg = f"O arquivo {caminho_csv} não contém nenhuma amostra."
        raise SystemExit(msg)

    sessoes = list(dict.fromkeys(df["sessao_id"].astype(str)))

    if sessao == "todas":
        rotulo_sessao = f"{len(sessoes)} sessões agregadas"
    elif sessao:
        if sessao not in sessoes:
            msg = (
                f"Sessão {sessao} não existe em {caminho_csv}. "
                f"Disponíveis: {', '.join(sessoes)}"
            )
            raise SystemExit(msg)
        df = df[df["sessao_id"].astype(str) == sessao]
        rotulo_sessao = sessao
    else:
        escolhida = sessoes[-1]
        if len(sessoes) > 1:
            print(
                f"[aviso] O arquivo contém {len(sessoes)} sessões "
                f"({', '.join(sessoes)}). Usando a última ({escolhida}). "
                f"Use --sessao <id> ou --sessao todas para mudar.",
                file=sys.stderr,
            )
        df = df[df["sessao_id"].astype(str) == escolhida]
        rotulo_sessao = escolhida

    df = df.sort_values("timestamp").reset_index(drop=True)
    # Eixo x em minutos decorridos: mais legível que hora de parede numa sessão curta.
    df["minutos"] = (
        df["timestamp"] - df["timestamp"].iloc[0]
    ).dt.total_seconds() / 60.0
    return df, rotulo_sessao


# ---------------------------------------------------------------------------
# Helpers de estilo — grade e eixos discretos, sem tracejado e sem moldura
# ---------------------------------------------------------------------------
def _estilizar(ax: Axes) -> Axes:
    """Grade e eixos recessivos: hairlines sólidas, sem moldura, sem tracejado.

    Returns:
        O próprio eixo, já estilizado.
    """
    ax.set_facecolor(SUPERFICIE)
    ax.grid(visible=True, axis="y", color=GRADE, linewidth=0.8, linestyle="-")
    ax.set_axisbelow(True)
    for lado in ("top", "right"):
        ax.spines[lado].set_visible(False)
    for lado in ("left", "bottom"):
        ax.spines[lado].set_color(EIXO)
        ax.spines[lado].set_linewidth(0.8)
    ax.tick_params(colors=TINTA_MUDA, labelsize=9, length=0)
    return ax


def _nova_figura(titulo: str, subtitulo: str) -> tuple[Figure, Axes]:
    """Cria uma figura de painel único com título e subtítulo à esquerda.

    Returns:
        A figura e o seu eixo.
    """
    fig, ax = plt.subplots(figsize=(9.0, 4.2))
    fig.patch.set_facecolor(SUPERFICIE)
    _estilizar(ax)
    ax.set_title(titulo, loc="left", fontsize=13, color=TINTA, pad=20)
    ax.text(
        0.0,
        1.02,
        subtitulo,
        transform=ax.transAxes,
        fontsize=9.5,
        color=TINTA_2,
        va="bottom",
    )
    return fig, ax


def _linha_limiar(ax: Axes, y: float, texto: str, cor: str = CRITICO) -> None:
    """Marca um limiar com uma linha fina e um rótulo textual.

    O rótulo é obrigatório: a cor sozinha nunca carrega significado — o leitor
    daltônico e a impressão em preto-e-branco da monografia precisam do texto.
    """
    ax.axhline(y, color=cor, linewidth=1.2, zorder=2)
    if texto:
        ax.annotate(
            texto,
            xy=(1.0, y),
            xycoords=("axes fraction", "data"),
            xytext=(4, 0),
            textcoords="offset points",
            color=cor,
            fontsize=8.5,
            va="center",
            ha="left",
            annotation_clip=False,
        )


def _faixas_evento(
    ax: Axes, df: pd.DataFrame, coluna: str, cor: str, alpha: float = 0.16
) -> int:
    """Sombreia os intervalos em que `coluna` (0/1) está ativa.

    Returns:
        Número de episódios (blocos contíguos) sombreados.
    """
    ativo = df[coluna].fillna(0).astype(int).to_numpy() == 1
    if not ativo.any():
        return 0
    minutos = df["minutos"].to_numpy()
    # Largura nominal de uma amostra, para o último ponto do bloco não ficar sem área.
    passo = float(np.median(np.diff(minutos))) if len(minutos) > 1 else 0.08

    episodios = 0
    i = 0
    while i < len(ativo):
        if ativo[i]:
            j = i
            while j + 1 < len(ativo) and ativo[j + 1]:
                j += 1
            ax.axvspan(
                minutos[i],
                minutos[j] + passo,
                color=cor,
                alpha=alpha,
                linewidth=0,
                zorder=1,
            )
            episodios += 1
            i = j + 1
        else:
            i += 1
    return episodios


def _salvar(fig: Figure, destino: Path, dpi: int) -> None:
    """Grava a figura em PNG e libera a memória do matplotlib."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(destino, dpi=dpi, facecolor=SUPERFICIE, bbox_inches="tight")
    plt.close(fig)
    print(f"  gerado: {destino}")


# ---------------------------------------------------------------------------
# Gráficos
# ---------------------------------------------------------------------------
def grafico_ear(
    df: pd.DataFrame, cfg: dict, destino: Path, rotulo: str, dpi: int
) -> tuple[float, int]:
    """Desenha o EAR no tempo com o limiar estimado e os micro-sonos.

    Returns:
        O limiar de EAR estimado e o número de episódios de micro-sono.
    """
    fator = float(cfg["calibracao"]["fator_limiar"])
    limiar_est = float(df["ear"].median()) * fator

    fig, ax = _nova_figura(
        "EAR ao longo da sessão",
        f"{rotulo} · faixas vermelhas = micro-sono detectado",
    )
    n_epis = _faixas_evento(ax, df, "microsono", CRITICO)
    ax.plot(df["minutos"], df["ear"], color=SERIE_1, linewidth=LARGURA_LINHA, zorder=3)
    _linha_limiar(ax, limiar_est, f"limiar estimado {limiar_est:.3f}")

    ax.set_xlabel("tempo de sessão (min)", color=TINTA_2, fontsize=9.5)
    ax.set_ylabel("EAR", color=TINTA_2, fontsize=9.5)
    if n_epis:
        ax.annotate(
            f"{n_epis} episódio(s) de micro-sono",
            xy=(0.0, -0.22),
            xycoords="axes fraction",
            color=CRITICO,
            fontsize=9,
        )
    _salvar(fig, destino, dpi)
    return limiar_est, n_epis


def grafico_perclos(
    df: pd.DataFrame, cfg: dict, destino: Path, rotulo: str, dpi: int
) -> None:
    """Desenha o PERCLOS no tempo com o limiar de alerta."""
    limiar = float(cfg["limiares"]["perclos_alerta_pct"])
    janela = int(cfg["limiares"]["perclos_janela_segundos"])
    fig, ax = _nova_figura(
        "PERCLOS ao longo da sessão",
        f"{rotulo} · percentual do tempo com olhos fechados "
        f"(janela móvel de {janela} s)",
    )
    ax.plot(
        df["minutos"],
        df["perclos_pct"],
        color=SERIE_1,
        linewidth=LARGURA_LINHA,
        zorder=3,
    )
    _linha_limiar(ax, limiar, f"alerta {limiar:.0f}%")
    ax.set_xlabel("tempo de sessão (min)", color=TINTA_2, fontsize=9.5)
    ax.set_ylabel("PERCLOS (%)", color=TINTA_2, fontsize=9.5)
    ax.set_ylim(bottom=0)
    _salvar(fig, destino, dpi)


def grafico_piscadas(
    df: pd.DataFrame, cfg: dict, destino: Path, rotulo: str, dpi: int
) -> None:
    """Desenha as piscadas por minuto com o limiar de alerta."""
    limiar = float(cfg["limiares"]["piscadas_min_alerta"])
    fig, ax = _nova_figura(
        "Frequência de piscadas",
        f"{rotulo} · piscadas contabilizadas na janela móvel de 60 s",
    )
    ax.plot(
        df["minutos"],
        df["piscadas_por_min"],
        color=SERIE_1,
        linewidth=LARGURA_LINHA,
        zorder=3,
    )
    _linha_limiar(ax, limiar, f"alerta {limiar:.0f}/min")
    ax.set_xlabel("tempo de sessão (min)", color=TINTA_2, fontsize=9.5)
    ax.set_ylabel("piscadas por minuto", color=TINTA_2, fontsize=9.5)
    ax.set_ylim(bottom=0)
    _salvar(fig, destino, dpi)


def grafico_postura(
    df: pd.DataFrame, cfg: dict, destino: Path, rotulo: str, dpi: int
) -> None:
    """Pitch e roll em small multiples — dois painéis empilhados, eixo x comum.

    Foram separados de propósito. Num painel único os dois limiares (±20° e ±15°)
    ficam a 5° um do outro e seus rótulos colidem, e uma inversão pontual do
    solvePnP num dos ângulos achata a escala do outro. Painéis independentes
    resolvem os dois problemas e dispensam legenda: cada série é nomeada pelo
    seu próprio painel.
    """
    max_frontal = float(cfg["limiares"]["inclinacao_frontal_graus"])
    max_lateral = float(cfg["limiares"]["inclinacao_lateral_graus"])

    fig, (ax_p, ax_r) = plt.subplots(
        2,
        1,
        figsize=(9.0, 6.0),
        sharex=True,
        gridspec_kw={"hspace": 0.32},
    )
    fig.patch.set_facecolor(SUPERFICIE)
    for ax in (ax_p, ax_r):
        _estilizar(ax)

    ax_p.set_title(
        "Inclinação cervical ao longo da sessão",
        loc="left",
        fontsize=13,
        color=TINTA,
        pad=20,
    )
    ax_p.text(
        0.0,
        1.02,
        f"{rotulo} · ângulos relativos ao eixo óptico da webcam, em graus",
        transform=ax_p.transAxes,
        fontsize=9.5,
        color=TINTA_2,
        va="bottom",
    )

    for ax, col, cor, nome, limite in (
        (ax_p, "pitch", SERIE_1, "pitch (frontal)", max_frontal),
        (ax_r, "roll", SERIE_2, "roll (lateral)", max_lateral),
    ):
        ax.plot(df["minutos"], df[col], color=cor, linewidth=LARGURA_LINHA, zorder=3)
        _linha_limiar(ax, limite, f"±{limite:.0f}°")
        _linha_limiar(ax, -limite, "")
        ax.axhline(0.0, color=EIXO, linewidth=0.8, zorder=2)
        # O nome da série vai no rótulo do eixo y, em tinta de texto comum: a
        # identidade da série é carregada pela PALAVRA, nunca pela cor sozinha
        # (impressão em preto-e-branco da monografia, leitor daltônico).
        ax.set_ylabel(f"{nome}\ngraus", color=TINTA_2, fontsize=9.5)

    ax_r.set_xlabel("tempo de sessão (min)", color=TINTA_2, fontsize=9.5)
    _salvar(fig, destino, dpi)


def grafico_latencia(
    df: pd.DataFrame, cfg: dict, destino: Path, rotulo: str, dpi: int
) -> tuple[float, float]:
    """Desenha o histograma de latência por frame com p95 e requisito.

    Returns:
        O p95 da latência (ms) e o percentual de amostras dentro do requisito.
    """
    limite = float(cfg["limiares"]["latencia_max_ms"])
    lat = df["latencia_ms"].dropna().to_numpy()
    p95 = float(np.percentile(lat, 95)) if lat.size else 0.0
    dentro = 100.0 * float((lat <= limite).mean()) if lat.size else 100.0

    fig, ax = _nova_figura(
        "Distribuição da latência de processamento por frame",
        f"{rotulo} · {dentro:.1f}% das amostras dentro do requisito de {limite:.0f} ms",
    )
    ax.hist(lat, bins=30, color=SERIE_1, edgecolor=SUPERFICIE, linewidth=1.2, zorder=3)
    ax.axvline(p95, color=TINTA_2, linewidth=1.2, zorder=4)
    ax.annotate(
        f"p95 = {p95:.1f} ms",
        xy=(p95, 1.0),
        xycoords=("data", "axes fraction"),
        xytext=(5, -12),
        textcoords="offset points",
        color=TINTA_2,
        fontsize=8.5,
    )
    # Só desenha o requisito se ele estiver perto dos dados; senão a escala
    # esmagaria o histograma num canto.
    if lat.size and lat.max() >= limite * FRACAO_REQUISITO_VISIVEL:
        ax.axvline(limite, color=CRITICO, linewidth=1.2, zorder=4)
        ax.annotate(
            f"requisito {limite:.0f} ms",
            xy=(limite, 1.0),
            xycoords=("data", "axes fraction"),
            xytext=(5, -28),
            textcoords="offset points",
            color=CRITICO,
            fontsize=8.5,
        )

    ax.set_xlabel("latência por frame (ms)", color=TINTA_2, fontsize=9.5)
    ax.set_ylabel("nº de amostras", color=TINTA_2, fontsize=9.5)
    _salvar(fig, destino, dpi)
    return p95, dentro


# ---------------------------------------------------------------------------
# Tabela-resumo
# ---------------------------------------------------------------------------
def _episodios(serie: pd.Series) -> int:
    """Conta blocos contíguos de 1 numa série 0/1.

    Returns:
        Número de episódios (transições de 0 para 1).
    """
    v = serie.fillna(0).astype(int)
    return int(((v == 1) & (v.shift(fill_value=0) == 0)).sum())


def montar_resumo(
    df: pd.DataFrame,
    cfg: dict,
    rotulo: str,
    rotulo_sessao: str,
    limiar_est: float,
    p95: float,
    dentro: float,
) -> list[tuple[str, str]]:
    """Monta as linhas (métrica, valor) da tabela-resumo da sessão.

    Returns:
        Lista de pares (métrica, valor formatado).
    """
    lim = cfg["limiares"]
    dur_min = float(df["minutos"].iloc[-1])
    intervalo = float(cfg["telemetria"]["intervalo_registro_segundos"])
    n_micro = _episodios(df["microsono"])
    amostras_micro = int(df["microsono"].fillna(0).astype(int).sum())

    def med_dp(col: str, casas: int = 3, unidade: str = "") -> str:
        s = df[col].dropna()
        if s.empty:
            return "sem dados"
        return f"{s.mean():.{casas}f} ± {s.std():.{casas}f}{unidade}"

    def n_validas(col: str) -> str:
        s = df[col]
        return f"{s.notna().sum()}/{len(s)} amostras com rosto detectado"

    return [
        ("Condição / rótulo", rotulo),
        ("Sessão", rotulo_sessao),
        ("Início", str(df["timestamp"].iloc[0])),
        ("Duração", f"{dur_min:.1f} min"),
        ("Amostras de telemetria", f"{len(df)} (1 a cada {intervalo:.0f} s)"),
        ("EAR (média ± dp)", med_dp("ear")),
        (
            "EAR limiar estimado",
            f"{limiar_est:.3f} (mediana × fator {cfg['calibracao']['fator_limiar']})",
        ),
        ("PERCLOS médio", f"{df['perclos_pct'].mean():.2f} %"),
        (
            "PERCLOS máximo",
            (
                f"{df['perclos_pct'].max():.2f} % "
                f"(limiar {lim['perclos_alerta_pct']:.0f} %)"
            ),
        ),
        ("Piscadas/min (média ± dp)", med_dp("piscadas_por_min", 1)),
        (
            "Piscadas/min máximo",
            f"{df['piscadas_por_min'].max():.0f} (limiar {lim['piscadas_min_alerta']})",
        ),
        ("Bocejos (total acumulado)", f"{int(df['bocejos_total'].max())}"),
        (
            "Episódios de micro-sono",
            f"{n_micro} (~{amostras_micro * intervalo:.0f} s acumulados)",
        ),
        ("Pitch (média ± dp)", med_dp("pitch", 1, "°")),
        ("Roll (média ± dp)", med_dp("roll", 1, "°")),
        ("Cobertura da postura", n_validas("pitch")),
        # A coluna de brilho só existe em sessões gravadas a partir da versão do
        # HUD; CSVs antigos continuam sendo lidos normalmente sem ela.
        (
            "Brilho médio do frame",
            med_dp("brilho_medio", 1)
            if "brilho_medio" in df.columns
            else "não registrado (CSV anterior ao HUD)",
        ),
        ("Latência média", f"{df['latencia_ms'].mean():.1f} ms"),
        ("Latência p95", f"{p95:.1f} ms"),
        ("Latência máxima", f"{df['latencia_ms'].max():.1f} ms"),
        # Rótulo em ASCII de propósito: o console do Windows em cp1252 não
        # consegue imprimir "≤" e derrubaria o script na hora de exibir a tabela.
        (f"Dentro do requisito <= {lim['latencia_max_ms']:.0f} ms", f"{dentro:.1f} %"),
    ]


def escrever_resumo(linhas: list[tuple[str, str]], saida: Path, rotulo: str) -> None:
    """Imprime a tabela-resumo e a grava em Markdown e CSV."""
    largura = max(len(k) for k, _ in linhas)
    regua = "=" * (largura + 46)
    print("\n" + regua)
    print(f"TABELA-RESUMO — {rotulo}")
    print(regua)
    for k, v in linhas:
        print(f"{k.ljust(largura)}  {v}")
    print(regua + "\n")

    md = saida / f"resumo_{rotulo}.md"
    with Path(md).open("w", encoding="utf-8") as f:
        f.write(f"# Resumo da sessão — {rotulo}\n\n")
        f.write("| Métrica | Valor |\n|---|---|\n")
        for k, v in linhas:
            f.write(f"| {k} | {v} |\n")
    print(f"  gerado: {md}")

    csv = saida / f"resumo_{rotulo}.csv"
    pd.DataFrame(linhas, columns=["metrica", "valor"]).to_csv(
        csv, index=False, encoding="utf-8"
    )
    print(f"  gerado: {csv}")


# ---------------------------------------------------------------------------
def main() -> int:
    """Ponto de entrada de linha de comando: gera figuras e tabela-resumo.

    Returns:
        Código de saída do processo (0 = sucesso).

    Raises:
        SystemExit: se o CSV informado não existir.
    """
    ap = argparse.ArgumentParser(
        description="Gera figuras e tabela-resumo de um CSV de telemetria de fadiga."
    )
    ap.add_argument("csv", help="CSV de telemetria gerado pelo main.py")
    ap.add_argument(
        "--sessao",
        default=None,
        help="id da sessão a analisar, ou 'todas' (padrão: a última)",
    )
    ap.add_argument(
        "--rotulo",
        default=None,
        help="rótulo da condição, usado nos títulos e nomes de arquivo "
        "(ex.: 300-500lux)",
    )
    ap.add_argument(
        "--saida",
        default=str(RAIZ / "docs" / "resultados"),
        help="diretório de saída das figuras",
    )
    ap.add_argument(
        "--config",
        default=str(RAIZ / "config.json"),
        help="config.json de onde vêm os limiares desenhados",
    )
    ap.add_argument(
        "--dpi",
        type=int,
        default=160,
        help="resolução das figuras (padrão 160, bom para impressão)",
    )
    a = ap.parse_args()

    caminho = Path(a.csv)
    if not caminho.exists():
        msg = f"Arquivo não encontrado: {caminho}"
        raise SystemExit(msg)

    cfg = carregar_config(Path(a.config))
    df, rotulo_sessao = carregar_telemetria(caminho, a.sessao)
    rotulo = a.rotulo or caminho.stem.replace("telemetria_", "") or "sessao"
    saida = Path(a.saida)
    saida.mkdir(parents=True, exist_ok=True)

    print(
        f"\nAnalisando {len(df)} amostras da sessão {rotulo_sessao} "
        f"({rotulo}) -> {saida}\n"
    )

    limiar_est, _ = grafico_ear(df, cfg, saida / f"01_{rotulo}_ear.png", rotulo, a.dpi)
    grafico_perclos(df, cfg, saida / f"02_{rotulo}_perclos.png", rotulo, a.dpi)
    grafico_piscadas(df, cfg, saida / f"03_{rotulo}_piscadas.png", rotulo, a.dpi)
    grafico_postura(df, cfg, saida / f"04_{rotulo}_postura.png", rotulo, a.dpi)
    p95, dentro = grafico_latencia(
        df, cfg, saida / f"05_{rotulo}_latencia.png", rotulo, a.dpi
    )

    escrever_resumo(
        montar_resumo(df, cfg, rotulo, rotulo_sessao, limiar_est, p95, dentro),
        saida,
        rotulo,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
