# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""dashboard.py — Painel interativo (estilo BI) de uma ou mais sessões de telemetria.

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
import webbrowser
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


def _media(g: pd.DataFrame, coluna: str, casas: int = 1) -> float | None:
    """Média de uma coluna, ou None se ela não existir ou estiver vazia.

    Returns:
        A média arredondada, ou None.
    """
    if not _tem(g, coluna):
        return None
    serie = g[coluna].dropna()
    return round(float(serie.mean()), casas) if len(serie) else None


def _resumo_dia(dia: str, g: pd.DataFrame, kpis: list[dict], alto: float) -> dict:
    """Resumo de um dia: médias sobre as amostras, somas sobre as sessões.

    Returns:
        Dicionário com os indicadores do dia.
    """
    idx = g["indice_fadiga"].dropna() if _tem(g, "indice_fadiga") else pd.Series()
    return {
        "dia": dia,
        "sessoes": len(kpis),
        "minutos": round(sum(k["duracao_min"] for k in kpis), 1),
        "amostras": len(g),
        "indice_medio": round(float(idx.mean()), 1) if len(idx) else None,
        "indice_max": round(float(idx.max()), 1) if len(idx) else None,
        "pct_tempo_alto": round(float((idx >= alto).mean() * 100), 1)
        if len(idx)
        else None,
        "perclos_p80_medio": _media(g, "perclos_p80"),
        "piscadas_media": _media(g, "piscadas_por_min"),
        # Contadores são por sessão (o bocejo é cumulativo dentro dela).
        "microsono_episodios": sum(k["microsono_episodios"] for k in kpis),
        "bocejos": sum(k["bocejos"] for k in kpis),
    }


def montar_dias(df: pd.DataFrame, sessoes: list[dict], cfg: dict) -> list[dict]:
    """Agrupa a telemetria por dia, para acompanhar a evolução entre dias.

    Returns:
        Um resumo por dia, em ordem cronológica (vazio sem timestamps).
    """
    if "timestamp" not in df.columns:
        return []
    d = df.dropna(subset=["timestamp"])
    if d.empty:
        return []
    alto = float(cfg.get("indice", {}).get("niveis", {}).get("alto", 50.0))
    kpis_por_sessao = {s["id"]: s["kpis"] for s in sessoes}
    dias = d["timestamp"].dt.strftime("%Y-%m-%d")
    resumos = []
    for dia, g in d.groupby(dias, sort=True):
        ids = dict.fromkeys(g["sessao_id"])
        kpis = [kpis_por_sessao[i] for i in ids if i in kpis_por_sessao]
        resumos.append(_resumo_dia(str(dia), g, kpis, alto))
    return resumos


def gerar(df: pd.DataFrame, cfg: dict, titulo: str, fonte: str) -> str:
    """Monta a página HTML autocontida com CSS, JS e dados embutidos.

    Returns:
        O HTML completo do painel.
    """
    sessoes = [montar_sessao(df, sid, cfg) for sid in dict.fromkeys(df["sessao_id"])]
    carga = {
        "sessoes": sessoes,
        "dias": montar_dias(df, sessoes, cfg),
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
FORMATO_DATA = "%Y-%m-%d"


def filtrar(
    df: pd.DataFrame, *, usuario: str | None = None, sessao_id: str | None = None
) -> pd.DataFrame:
    """Mantém só as amostras de um usuário e/ou de uma sessão.

    Returns:
        O DataFrame filtrado.
    """
    if usuario is not None and "usuario" in df.columns:
        df = df[df["usuario"].astype(str) == usuario]
    if sessao_id is not None:
        df = df[df["sessao_id"] == str(sessao_id)]
    return df


def filtrar_periodo(
    df: pd.DataFrame, de: str | None = None, ate: str | None = None
) -> pd.DataFrame:
    """Mantém as amostras entre as datas `de` e `ate` (AAAA-MM-DD, inclusivas).

    Returns:
        O DataFrame filtrado.

    Raises:
        SystemExit: se uma das datas não estiver no formato AAAA-MM-DD.
    """
    if (de is None and ate is None) or "timestamp" not in df.columns:
        return df
    # Formato estrito: o pandas aceitaria "01-02-2026" adivinhando dia e mês.
    try:
        inicio = pd.to_datetime(de, format=FORMATO_DATA) if de else None
        fim = (
            pd.to_datetime(ate, format=FORMATO_DATA) + pd.Timedelta(days=1)
            if ate
            else None
        )
    except ValueError as e:
        msg = "Data inválida. Use o formato AAAA-MM-DD, ex.: 2026-11-23."
        raise SystemExit(msg) from e
    mascara = df["timestamp"].notna()
    if inicio is not None:
        mascara &= df["timestamp"] >= inicio
    if fim is not None:
        mascara &= df["timestamp"] < fim
    return df[mascara]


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
    de: str | None = None,
    ate: str | None = None,
) -> int:
    """Gera o painel HTML a partir do CSV, opcionalmente filtrado.

    Usado pelo main.py ao fim da sessão: com `usuario`, o painel mostra só as
    sessões dessa pessoa (minimização — LGPD); com `sessao_id`, só aquela
    sessão (caso do modo anônimo). `de` e `ate` (AAAA-MM-DD, inclusivos)
    limitam o período.

    Returns:
        Número de amostras no painel (0 = nada a mostrar; nada é gravado).
    """
    df = filtrar(carregar(caminho_csv), usuario=usuario, sessao_id=sessao_id)
    df = filtrar_periodo(df, de, ate)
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
    ap.add_argument(
        "--usuario",
        default=None,
        help="mostra só as sessões deste apelido (padrão: todos os perfis)",
    )
    ap.add_argument("--de", default=None, help="primeiro dia do período (AAAA-MM-DD)")
    ap.add_argument("--ate", default=None, help="último dia do período (AAAA-MM-DD)")
    ap.add_argument(
        "--abrir", action="store_true", help="abre o painel no navegador ao terminar"
    )
    a = ap.parse_args()

    caminho = Path(a.csv)
    if not caminho.exists():
        msg = f"Arquivo não encontrado: {caminho}"
        raise SystemExit(msg)

    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    usuario = a.usuario.strip().lower() if a.usuario else None
    df = filtrar_periodo(filtrar(carregar(caminho), usuario=usuario), a.de, a.ate)
    if df.empty:
        quem = f"do perfil '{usuario}' " if usuario else ""
        periodo = (
            f"entre {a.de or 'o início'} e {a.ate or 'o fim'} "
            if (a.de or a.ate)
            else ""
        )
        print(f"\n  Nenhuma amostra {quem}{periodo}em {caminho.name}.")
        return 1
    saida = Path(a.saida) if a.saida else PAINEL_PADRAO
    titulo = f"{a.titulo} — {usuario}" if usuario else a.titulo
    gerar_painel(caminho, cfg, saida, titulo, usuario=usuario, de=a.de, ate=a.ate)

    n_ses = df["sessao_id"].nunique()
    n_dias = df["timestamp"].dt.date.nunique() if "timestamp" in df.columns else 0
    print(f"\n  gerado: {saida}")
    print(f"  {len(df)} amostras em {n_ses} sessão(ões), {n_dias} dia(s)")
    print(f"  tamanho: {saida.stat().st_size / 1024:.0f} KB (autocontido)")
    print("\n  Abra com duplo clique — não precisa de servidor nem de internet.")
    if a.abrir:
        webbrowser.open(saida.resolve().as_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
