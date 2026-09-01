"""
avaliar_dataset.py — Cruza as predições com os rótulos do dataset e mede o acerto.

Contribuição original deste TCC. Consome os `predicoes_<video>.csv` gerados por
rodar_dataset.py e produz a matriz de confusão e as métricas de desempenho
(acurácia, precisão, revocação e F1) exigidas pela metodologia — reaproveitando
as funções já validadas em src/avaliacao/validacao.py.

FORMATOS DE RÓTULO ACEITOS
--------------------------
1. UTA-RLDD (`--formato uta`) — a base rotula VÍDEOS INTEIROS por nível:
       0 = alert          -> alerta
       1 = low vigilant   -> DESCARTADO (ver nota abaixo)
       2 = drowsy         -> fadigado
   O nível é lido do nome do arquivo (ex.: `10.mp4`, `0.mov`) ou de um CSV de
   índice. Toda janela de 30 s herda o rótulo do vídeo de origem.

   Por que descartar o nível intermediário: "low vigilant" não é nem vigília
   plena nem sonolência, e forçá-lo para um dos dois lados contamina a matriz de
   confusão com erros que são de ROTULAGEM, não do detector. Descartá-lo é a
   prática usual na literatura que usa esta base em configuração binária, e deve
   ser declarado na monografia junto com quantas janelas foram removidas.

2. Genérico (`--formato csv --rotulos arquivo.csv`) — um CSV com as colunas
       video,inicio_s,fim_s,estado
   onde `estado` é "alerta" ou "fadigado". Serve para rotular qualquer outra
   base, ou para anotar manualmente trechos de um vídeo próprio.

USO
    python src/avaliacao/avaliar_dataset.py docs/datasets/predicoes_*.csv --formato uta
    python src/avaliacao/avaliar_dataset.py docs/datasets/ --formato csv --rotulos meus.csv
"""

from __future__ import annotations

import argparse
import glob
import re
import sys
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ / "src" / "avaliacao"))

# O console do Windows abre em cp1252 e derrubaria o script ao imprimir acentos.
for _fluxo in (sys.stdout, sys.stderr):
    try:
        _fluxo.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from validacao import CLASSES, matriz_confusao, metricas  # noqa: E402

# UTA-RLDD: 0 alert / 1 low vigilant / 2 drowsy.
MAPA_UTA = {"0": "alerta", "1": None, "2": "fadigado"}


def _nivel_uta(nome_video: str) -> str | None:
    """Extrai o nível UTA-RLDD do nome do arquivo.

    Os nomes na base seguem o padrão `<sujeito><nivel>.mp4` ou apenas
    `<nivel>.mov` dentro da pasta do sujeito — em ambos, o ÚLTIMO dígito antes
    da extensão é o nível.
    """
    m = re.search(r"(\d)\s*$", Path(nome_video).stem)
    return m.group(1) if m else None


def carregar_predicoes(alvos: list[str]) -> pd.DataFrame:
    """Carrega e concatena os CSVs de predição (aceita arquivos, globs ou pasta)."""
    caminhos: list[Path] = []
    for alvo in alvos:
        p = Path(alvo)
        if p.is_dir():
            caminhos += sorted(p.glob("predicoes_*.csv"))
        else:
            caminhos += [Path(x) for x in glob.glob(alvo)] or ([p] if p.exists() else [])
    if not caminhos:
        raise SystemExit(f"Nenhum CSV de predição encontrado em: {', '.join(alvos)}")
    df = pd.concat([pd.read_csv(c) for c in caminhos], ignore_index=True)
    print(f"{len(caminhos)} arquivo(s) de predição, {len(df)} janelas.")
    return df


def rotular_uta(df: pd.DataFrame) -> pd.DataFrame:
    """Aplica o rótulo do UTA-RLDD a cada janela, a partir do nome do vídeo."""
    df = df.copy()
    df["nivel_uta"] = df["video"].map(_nivel_uta)
    df["real"] = df["nivel_uta"].map(lambda n: MAPA_UTA.get(str(n)))
    sem_nivel = df["nivel_uta"].isna().sum()
    if sem_nivel:
        print(f"[aviso] {sem_nivel} janelas cujo nome de vídeo não revela o nível "
              f"UTA-RLDD — serão descartadas.", file=sys.stderr)
    return df


def rotular_csv(df: pd.DataFrame, caminho_rotulos: Path) -> pd.DataFrame:
    """Aplica rótulos de um CSV `video,inicio_s,fim_s,estado` por sobreposição.

    Uma janela recebe o rótulo do intervalo com o qual ela mais se sobrepõe.
    Janelas sem nenhuma sobreposição ficam sem rótulo e são descartadas — é o
    comportamento correto: um trecho não anotado não é evidência de nada.
    """
    rot = pd.read_csv(caminho_rotulos)
    faltando = {"video", "inicio_s", "fim_s", "estado"} - set(rot.columns)
    if faltando:
        raise SystemExit(f"CSV de rótulos sem as colunas: {', '.join(sorted(faltando))}")

    df = df.copy()
    reais = []
    for _, janela in df.iterrows():
        candidatos = rot[rot["video"] == janela["video"]]
        melhor, melhor_sobrep = None, 0.0
        for _, r in candidatos.iterrows():
            sobrep = (min(janela["fim_s"], r["fim_s"])
                      - max(janela["inicio_s"], r["inicio_s"]))
            if sobrep > melhor_sobrep:
                melhor, melhor_sobrep = r["estado"], sobrep
        reais.append(melhor)
    df["real"] = reais
    return df


def relatar(df: pd.DataFrame) -> int:
    """Imprime matriz de confusão e métricas. Devolve 0 se houve o que avaliar."""
    total_bruto = len(df)
    df = df[df["predito"].isin(CLASSES)]
    descartadas_indef = total_bruto - len(df)

    antes = len(df)
    df = df.dropna(subset=["real"])
    df = df[df["real"].isin(CLASSES)]
    descartadas_rotulo = antes - len(df)

    print(f"\nJanelas totais            : {total_bruto}")
    if descartadas_indef:
        print(f"  descartadas (sem sinal) : {descartadas_indef}")
    if descartadas_rotulo:
        print(f"  descartadas (sem rótulo\n"
              f"  ou nível intermediário) : {descartadas_rotulo}")
    print(f"Janelas avaliadas         : {len(df)}")

    if df.empty:
        print("\nNada a avaliar — nenhuma janela ficou com predição e rótulo válidos.")
        return 1

    # validacao.matriz_confusao espera a coluna 'pred' (nome usado pelo fluxo de
    # ground truth manual). Aqui a coluna se chama 'predito'; renomeamos em vez de
    # duplicar a lógica da matriz, para que os dois fluxos usem o MESMO código
    # de cálculo de acurácia/precisão/revocação/F1.
    df = df.assign(pred=df["predito"])

    mat = matriz_confusao(df)
    print("\nMatriz de confusão (real × predito):\n")
    print(mat.to_string())
    print("\nMétricas:", metricas(mat))

    if "indice_medio" in df.columns:
        print("\nÍndice de Fadiga médio por classe real:")
        print(df.groupby("real")["indice_medio"].agg(["count", "mean", "std"]).round(1)
              .to_string())
    if "qualidade_media" in df.columns:
        q = df["qualidade_media"].mean()
        print(f"\nQualidade média do sinal nas janelas avaliadas: {q:.3f}")
        if q < 0.6:
            print("  [ATENÇÃO] Qualidade baixa: as métricas acima podem refletir mais\n"
                  "            a condição de captura do dataset do que o detector.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Avalia predições contra os rótulos de um dataset.")
    ap.add_argument("predicoes", nargs="+",
                    help="CSVs de predição, glob ou diretório")
    ap.add_argument("--formato", choices=["uta", "csv", "embutido"], default="embutido",
                    help="uta = nível pelo nome do arquivo; csv = --rotulos; "
                         "embutido = coluna 'real' já presente (via --rotulo)")
    ap.add_argument("--rotulos", default=None,
                    help="CSV video,inicio_s,fim_s,estado (obrigatório com --formato csv)")
    a = ap.parse_args()

    df = carregar_predicoes(a.predicoes)

    if a.formato == "uta":
        df = rotular_uta(df)
    elif a.formato == "csv":
        if not a.rotulos:
            raise SystemExit("--formato csv exige --rotulos arquivo.csv")
        df = rotular_csv(df, Path(a.rotulos))
    else:
        if "real" not in df.columns:
            raise SystemExit(
                "As predições não têm a coluna 'real'. Rode o rodar_dataset.py com "
                "--rotulo, ou escolha --formato uta / --formato csv.")

    return relatar(df)


if __name__ == "__main__":
    raise SystemExit(main())
