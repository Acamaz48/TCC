# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""anotador.py — Marcação manual de ground truth pelo avaliador externo.

Durante a sessão experimental (2 h, conforme a metodologia), o avaliador
observa o voluntário e pressiona teclas para registrar o estado real:

  a → estado ALERTA a partir de agora
  f → estado FADIGADO a partir de agora
  q → encerrar sessão

Saída: ground_truth.csv com colunas inicio, fim, estado — consumido por
validacao.py para montar a matriz de confusão contra a telemetria.
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

SAIDA = Path("ground_truth.csv")


def main() -> None:
    """Conduz a sessão de anotação pelo teclado e grava os intervalos no CSV."""
    print(__doc__)
    intervalos: list[tuple[datetime, datetime, str]] = []
    estado_atual = "alerta"
    inicio = datetime.now()  # noqa: DTZ005 — hora local ingênua, igual à telemetria
    print(f"[{inicio:%H:%M:%S}] sessão iniciada em estado ALERTA")

    while True:
        tecla = input("(a=alerta, f=fadigado, q=sair) > ").strip().lower()
        agora = datetime.now()  # noqa: DTZ005 — hora local ingênua, igual à telemetria
        if tecla in {"a", "f"}:
            novo = "alerta" if tecla == "a" else "fadigado"
            if novo != estado_atual:
                intervalos.append((inicio, agora, estado_atual))
                estado_atual, inicio = novo, agora
                print(f"[{agora:%H:%M:%S}] estado → {novo.upper()}")
        elif tecla == "q":
            intervalos.append((inicio, agora, estado_atual))
            break

    existe = SAIDA.exists()
    with Path(SAIDA).open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if not existe:
            w.writerow(["inicio", "fim", "estado"])
        for i, fim, est in intervalos:
            w.writerow([
                i.isoformat(timespec="seconds"),
                fim.isoformat(timespec="seconds"),
                est,
            ])
    print(f"{len(intervalos)} intervalo(s) salvos em {SAIDA}")


if __name__ == "__main__":
    main()
