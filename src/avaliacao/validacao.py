# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""validacao.py — Validação experimental (M7–M8 do cronograma).

Contribuição original do TCC: matriz de confusão REAL (predito × ground truth
anotado por avaliadores externos) e métricas Acurácia, Precisão, Revocação e
F1-score, conforme a metodologia do pré-TCC.

Entradas:
  - telemetria_fadiga.csv  (gerado pelo sistema — coluna 'microsono' etc.)
  - ground_truth.csv       (gerado por anotador.py — estado real por intervalo)

Uso:
  python src/avaliacao/validacao.py telemetria_fadiga.csv ground_truth.csv
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd

CLASSES = ["alerta", "fadigado"]
LIMIAR_PERCLOS_PCT = 15.0  # PERCLOS acima disto conta como predição "fadigado"
N_ARGS_CLI = 3  # nome do script + os dois CSVs


def carregar_pareado(telemetria_csv: str, ground_truth_csv: str) -> pd.DataFrame:
    """Junta cada amostra da telemetria ao estado real anotado no ground truth.

    Args:
        telemetria_csv: caminho do CSV de telemetria gerado pelo sistema.
        ground_truth_csv: caminho do CSV de intervalos gerado por anotador.py.

    Returns:
        Telemetria com as colunas ``pred`` e ``real``, apenas nas amostras que
        caem dentro de algum intervalo anotado.
    """
    tel = pd.read_csv(telemetria_csv, parse_dates=["timestamp"])
    gt = pd.read_csv(ground_truth_csv, parse_dates=["inicio", "fim"])

    # predição binária do sistema: fadigado se microsono OU perclos alto
    tel["pred"] = np.where(
        (tel["microsono"] == 1) | (tel["perclos_pct"] > LIMIAR_PERCLOS_PCT),
        "fadigado",
        "alerta",
    )

    # rótulo real: intervalo do ground truth que contém o timestamp
    def rotulo_real(ts: pd.Timestamp) -> str | None:
        hit = gt[(gt["inicio"] <= ts) & (ts <= gt["fim"])]
        return hit.iloc[0]["estado"] if len(hit) else None

    tel["real"] = tel["timestamp"].map(rotulo_real)
    return tel.dropna(subset=["real"])


def matriz_confusao(df: pd.DataFrame) -> pd.DataFrame:
    """Monta a matriz de confusão real × predito nas classes fixas.

    Returns:
        Matriz 2×2 com linhas (real) e colunas (predito) em ``CLASSES``.
    """
    mat = pd.crosstab(df["real"], df["pred"]).reindex(
        index=CLASSES, columns=CLASSES, fill_value=0
    )
    mat.index.name = "real \\ predito"
    return mat


def metricas(mat: pd.DataFrame) -> dict[str, float | int]:
    """Calcula acurácia, precisão, revocação e F1 tendo "fadigado" como positivo.

    Returns:
        Dicionário com as métricas arredondadas e o total de amostras.
    """
    tp = mat.loc["fadigado", "fadigado"]
    tn = mat.loc["alerta", "alerta"]
    fp = mat.loc["alerta", "fadigado"]
    fn = mat.loc["fadigado", "alerta"]
    total = tp + tn + fp + fn
    acur = (tp + tn) / total if total else 0.0
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rev = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * prec * rev / (prec + rev) if (prec + rev) else 0.0
    return {
        "acuracia": round(acur, 4),
        "precisao": round(prec, 4),
        "revocacao": round(rev, 4),
        "f1_score": round(f1, 4),
        "amostras": int(total),
    }


if __name__ == "__main__":
    if len(sys.argv) != N_ARGS_CLI:
        print(__doc__)
        raise SystemExit(1)
    df = carregar_pareado(sys.argv[1], sys.argv[2])
    mat = matriz_confusao(df)
    print("\nMatriz de confusão (real × predito):\n")
    print(mat.to_string())
    print("\nMétricas:", metricas(mat))
