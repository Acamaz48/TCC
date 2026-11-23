# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
r"""dashboard.py — Painel interativo (estilo BI) de uma ou mais sessões de telemetria.

Contribuição original deste TCC. Complementa o relatorio.py: enquanto aquele gera
PNGs estáticos para colar na monografia, este gera uma PÁGINA HTML AUTOCONTIDA,
com filtro por sessão, indicadores de topo e gráficos com leitura ao passar o
mouse — o formato adequado para explorar os dados e para demonstrar o sistema.

O arquivo gerado não depende de nada externo: sem CDN, sem servidor, sem
biblioteca de gráficos. Os SVGs são desenhados por JavaScript embutido a partir
dos dados, também embutidos. Abre com duplo clique em qualquer navegador e pode
ser enviado por e-mail para o orientador.

Fora do loop de captura: o src/main.py só chama `gerar_painel` DEPOIS que a
sessão termina (se o usuário pedir), então não pesa no orçamento de 50 ms/frame.

Uso:
    python src/avaliacao/dashboard.py telemetria_fadiga.csv
    python src/avaliacao/dashboard.py telemetria_fadiga.csv \
        --saida docs/resultados/painel.html
    python src/avaliacao/dashboard.py docs/datasets/telemetria_video.csv \
        --titulo "UTA-RLDD 01"
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parent.parent.parent

for _f in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, ValueError):
        _f.reconfigure(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------------------
# Preparação dos dados
# ---------------------------------------------------------------------------
def carregar(caminho: Path) -> pd.DataFrame:
    """Lê o CSV de telemetria e normaliza `timestamp` e `sessao_id`.

    Returns:
        DataFrame com `sessao_id` em texto (``"unica"`` se a coluna faltar).

    Raises:
        SystemExit: se o CSV não tiver nenhuma amostra.
    """
    df = pd.read_csv(caminho)
    if df.empty:
        msg = f"{caminho} não contém amostras."
        raise SystemExit(msg)
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    if "sessao_id" not in df.columns:
        df["sessao_id"] = "unica"
    df["sessao_id"] = df["sessao_id"].astype(str)
    return df


def _num(v: object) -> float | None:
    """Converte para float aceitando ausência.

    O JSON leva null, e o gráfico abre um vão na linha em vez de fingir um
    valor que não foi medido.

    Returns:
        O valor arredondado a 4 casas, ou None se ausente ou não numérico.
    """
    if v is None or (isinstance(v, float) and pd.isna(v)) or pd.isna(v):
        return None
    try:
        return round(float(v), 4)
    except (TypeError, ValueError):
        return None


def _episodios(serie: pd.Series) -> int:
    """Conta blocos contíguos de 1 numa série 0/1.

    Returns:
        Número de episódios (transições de 0 para 1).
    """
    v = serie.fillna(0).astype(int)
    return int(((v == 1) & (v.shift(fill_value=0) == 0)).sum())


def _coluna(s: pd.DataFrame, c: str) -> list[float | None]:
    """Série `c` pronta para o JSON (lista vazia se a coluna não existir).

    Returns:
        Valores convertidos por `_num`, com None no lugar das ausências.
    """
    return [_num(v) for v in s[c]] if c in s.columns else []


def _tem(s: pd.DataFrame, c: str) -> bool:
    """Indica se a coluna `c` existe e tem ao menos um valor medido.

    Returns:
        Verdadeiro se houver algum valor não nulo na coluna.
    """
    return bool(c in s.columns and s[c].notna().any())


def montar_sessao(df: pd.DataFrame, sid: str, cfg: dict) -> dict:
    """Extrai séries e indicadores (KPIs) de uma sessão para o painel.

    Returns:
        Dicionário com `id`, `minutos`, `series` e `kpis` da sessão.
    """
    s = df[df["sessao_id"] == sid].copy()
    if "timestamp" in s.columns and s["timestamp"].notna().any():
        s = s.sort_values("timestamp")
        t0 = s["timestamp"].iloc[0]
        minutos = ((s["timestamp"] - t0).dt.total_seconds() / 60.0).round(3).tolist()
        inicio = str(t0)
    else:
        minutos = list(range(len(s)))
        inicio = "—"

    intervalo = float(cfg.get("telemetria", {}).get("intervalo_registro_segundos", 5))
    lim = cfg.get("limiares", {})
    niveis = cfg.get("indice", {}).get("niveis", {})

    idx = (
        s["indice_fadiga"].dropna()
        if _tem(s, "indice_fadiga")
        else pd.Series(dtype=float)
    )
    lat = (
        s["latencia_ms"].dropna() if _tem(s, "latencia_ms") else pd.Series(dtype=float)
    )
    n_micro = _episodios(s["microsono"]) if "microsono" in s.columns else 0
    amostras_micro = (
        int(s["microsono"].fillna(0).astype(int).sum())
        if "microsono" in s.columns
        else 0
    )

    alto = float(niveis.get("alto", 50.0))
    pct_alto = float((idx >= alto).mean() * 100) if len(idx) else None

    kpis = {
        "indice_medio": round(float(idx.mean()), 1) if len(idx) else None,
        "indice_max": round(float(idx.max()), 1) if len(idx) else None,
        "pct_tempo_alto": round(pct_alto, 1) if pct_alto is not None else None,
        "microsono_episodios": n_micro,
        "microsono_segundos": round(amostras_micro * intervalo),
        "bocejos": int(s["bocejos_total"].max()) if _tem(s, "bocejos_total") else 0,
        "perclos_p80_medio": round(float(s["perclos_p80"].mean()), 1)
        if _tem(s, "perclos_p80")
        else None,
        "perclos_p80_max": round(float(s["perclos_p80"].max()), 1)
        if _tem(s, "perclos_p80")
        else None,
        "piscadas_media": round(float(s["piscadas_por_min"].mean()), 1)
        if _tem(s, "piscadas_por_min")
        else None,
        "latencia_media": round(float(lat.mean()), 1) if len(lat) else None,
        "latencia_p95": round(float(lat.quantile(0.95)), 1) if len(lat) else None,
        "latencia_max": round(float(lat.max()), 1) if len(lat) else None,
        "pct_dentro_limiar": round(
            float((lat <= float(lim.get("latencia_max_ms", 50))).mean() * 100), 1
        )
        if len(lat)
        else None,
        "qualidade_media": round(float(s["qualidade_media"].mean()), 2)
        if _tem(s, "qualidade_media")
        else None,
        "pct_descartado": round(float(s["pct_frames_descartados"].mean()), 1)
        if _tem(s, "pct_frames_descartados")
        else None,
        "brilho_medio": round(float(s["brilho_medio"].mean()), 0)
        if _tem(s, "brilho_medio")
        else None,
        "amostras": len(s),
        "duracao_min": round(minutos[-1], 1) if minutos else 0,
        "inicio": inicio,
        "usuario": str(s["usuario"].iloc[0]) if _tem(s, "usuario") else None,
        "schema": int(s["schema_versao"].iloc[0]) if _tem(s, "schema_versao") else 1,
    }

    return {
        "id": sid,
        "minutos": minutos,
        "series": {
            "indice": _coluna(s, "indice_fadiga"),
            "ear": _coluna(s, "ear"),
            "perclos_p80": _coluna(s, "perclos_p80"),
            "perclos_simples": _coluna(s, "perclos_pct"),
            "piscadas": _coluna(s, "piscadas_por_min"),
            "pitch": _coluna(s, "pitch"),
            "roll": _coluna(s, "roll"),
            "qualidade": _coluna(s, "qualidade_media"),
            "latencia": _coluna(s, "latencia_ms"),
            "microsono": [
                int(v) if v is not None else 0 for v in _coluna(s, "microsono")
            ],
        },
        "kpis": kpis,
    }


# ---------------------------------------------------------------------------
# Página
# ---------------------------------------------------------------------------
# Os fontes da página ficam em arquivos próprios (painel/), editáveis com
# realce de sintaxe no editor. Na geração, são lidos e EMBUTIDOS no HTML final,
# que continua autocontido: abre com duplo clique e pode ir por e-mail.
_FONTES = Path(__file__).resolve().parent / "painel"
CSS = (_FONTES / "painel.css").read_text(encoding="utf-8")
JS = (_FONTES / "painel.js").read_text(encoding="utf-8")
HTML = (_FONTES / "modelo.html").read_text(encoding="utf-8")


def gerar(df: pd.DataFrame, cfg: dict, titulo: str, fonte: str) -> str:
    """Monta a página HTML autocontida com CSS, JS e dados embutidos.

    Returns:
        O HTML completo do painel.
    """
    sessoes = [montar_sessao(df, sid, cfg) for sid in dict.fromkeys(df["sessao_id"])]
    carga = {
        "sessoes": sessoes,
        "limiares": {
            k: v
            for k, v in cfg.get("limiares", {}).items()
            if isinstance(v, (int, float))
        },
        "niveis": {
            "moderado": 25.0,
            "alto": 50.0,
            "critico": 75.0,
            **cfg.get("indice", {}).get("niveis", {}),
        },
    }
    return (
        HTML
        .replace("{css}", CSS)
        .replace("{js}", JS)
        .replace("{titulo}", titulo)
        .replace("{fonte}", fonte)
        .replace("{dados}", json.dumps(carga, ensure_ascii=False))
    )


PAINEL_PADRAO = RAIZ / "docs" / "resultados" / "painel.html"


def contar_amostras(caminho_csv: Path, sessao_id: str) -> int:
    """Quantas amostras de telemetria a sessão `sessao_id` registrou.

    Returns:
        Número de linhas da sessão no CSV (0 se o arquivo estiver vazio).
    """
    try:
        df = pd.read_csv(caminho_csv, usecols=["sessao_id"], dtype=str)
    except (OSError, ValueError, pd.errors.EmptyDataError):
        return 0
    return int((df["sessao_id"] == str(sessao_id)).sum())


def gerar_painel(
    caminho_csv: Path,
    cfg: dict,
    saida: Path = PAINEL_PADRAO,
    titulo: str = "Telemetria de Fadiga",
    *,
    usuario: str | None = None,
    sessao_id: str | None = None,
) -> int:
    """Gera o painel HTML a partir do CSV, opcionalmente filtrado.

    Usado pelo main.py ao fim da sessão: com `usuario`, o painel mostra só as
    sessões dessa pessoa (minimização — LGPD); com `sessao_id`, só aquela
    sessão (caso do modo anônimo).

    Returns:
        Número de amostras no painel (0 = nada a mostrar; nada é gravado).
    """
    df = carregar(caminho_csv)
    if usuario is not None and "usuario" in df.columns:
        df = df[df["usuario"].astype(str) == usuario]
    if sessao_id is not None:
        df = df[df["sessao_id"] == str(sessao_id)]
    if df.empty:
        return 0
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(
        gerar(df, cfg, titulo, f"Fonte: {caminho_csv.name}"), encoding="utf-8"
    )
    return len(df)


def main() -> int:
    """Ponto de entrada de linha de comando: gera o painel a partir de um CSV.

    Returns:
        Código de saída do processo (0 = sucesso).

    Raises:
        SystemExit: se o CSV informado não existir.
    """
    ap = argparse.ArgumentParser(
        description="Gera um painel HTML interativo a partir de um CSV de telemetria."
    )
    ap.add_argument("csv", help="CSV de telemetria gerado pelo main.py")
    ap.add_argument(
        "--saida",
        default=None,
        help="arquivo .html de saída (padrão: docs/resultados/painel.html)",
    )
    ap.add_argument("--config", default=str(RAIZ / "config.json"))
    ap.add_argument("--titulo", default="Telemetria de Fadiga")
    a = ap.parse_args()

    caminho = Path(a.csv)
    if not caminho.exists():
        msg = f"Arquivo não encontrado: {caminho}"
        raise SystemExit(msg)

    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    df = carregar(caminho)
    saida = Path(a.saida) if a.saida else PAINEL_PADRAO
    gerar_painel(caminho, cfg, saida, a.titulo)

    n_ses = df["sessao_id"].nunique()
    print(f"\n  gerado: {saida}")
    print(f"  {len(df)} amostras em {n_ses} sessão(ões)")
    print(f"  tamanho: {saida.stat().st_size / 1024:.0f} KB (autocontido)")
    print("\n  Abra com duplo clique — não precisa de servidor nem de internet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
