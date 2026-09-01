"""
validacao.py — Validação experimental (M7–M8 do cronograma).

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


def carregar_pareado(telemetria_csv: str, ground_truth_csv: str) -> pd.DataFrame:
    tel = pd.read_csv(telemetria_csv, parse_dates=["timestamp"])
    gt = pd.read_csv(ground_truth_csv, parse_dates=["inicio", "fim"])

    # predição binária do sistema: fadigado se microsono OU perclos alto OU postura ruim
    tel["pred"] = np.where(
        (tel["microsono"] == 1) | (tel["perclos_pct"] > 15.0), "fadigado", "alerta"
    )

    # rótulo real: intervalo do ground truth que contém o timestamp
    def rotulo_real(ts):
        hit = gt[(gt["inicio"] <= ts) & (ts <= gt["fim"])]
        return hit.iloc[0]["estado"] if len(hit) else None

    tel["real"] = tel["timestamp"].map(rotulo_real)
    return tel.dropna(subset=["real"])


def matriz_confusao(df: pd.DataFrame) -> pd.DataFrame:
    mat = pd.crosstab(df["real"], df["pred"]).reindex(
        index=CLASSES, columns=CLASSES, fill_value=0
    )
    mat.index.name = "real \\ predito"
    return mat


def metricas(mat: pd.DataFrame) -> dict:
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
    if len(sys.argv) != 3:
        print(__doc__)
        raise SystemExit(1)
    df = carregar_pareado(sys.argv[1], sys.argv[2])
    mat = matriz_confusao(df)
    print("\nMatriz de confusão (real × predito):\n")
    print(mat.to_string())
    print("\nMétricas:", metricas(mat))
