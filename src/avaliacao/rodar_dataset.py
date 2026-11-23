# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
r"""rodar_dataset.py — Processa um VÍDEO DE ARQUIVO e gera telemetria + predições.

Contribuição original deste TCC. É a ponte entre o sistema e as bases públicas
de sonolência (UTA-RLDD, NTHU-DDD, YawDD), permitindo obter matriz de confusão
e F1-score sem depender das sessões presenciais com voluntários.

DIFERENÇAS EM RELAÇÃO AO main.py — e por que cada uma importa
------------------------------------------------------------
1. SEM HUD e SEM cv2.imshow. Nada é desenhado; o vídeo roda o mais rápido que a
   CPU permitir. Um vídeo de 10 min não leva 10 min para ser avaliado.

2. O TEMPO VEM DO VÍDEO, não do relógio. Cada frame recebe o timestamp
   `n_frame / fps`. Isto é ESSENCIAL: as métricas por tempo (micro-sono de 0,5 s,
   bocejo de 1 s, janela de PERCLOS de 60 s) precisam medir o tempo do SUJEITO
   FILMADO, não o tempo de processamento. Se usássemos time.monotonic(), um vídeo
   processado a 300 fps teria "micro-sonos" de 0,5 s de relógio equivalentes a
   3 s de vídeo, e todas as métricas seriam ficção.

3. Calibração automática pelos primeiros N segundos do vídeo, assumindo o sujeito
   alerta no início — premissa razoável nas bases citadas, mas que DEVE ser
   declarada na monografia como limitação. Alternativa: --limiar-ear manual.

LGPD: os vídeos de dataset são material de terceiros já publicado para pesquisa,
e são apenas LIDOS do disco. Este script não grava nem reproduz nenhum frame;
a saída é exclusivamente numérica.

USO
    python src/avaliacao/rodar_dataset.py datasets/uta-rldd/01/10.mp4
    python src/avaliacao/rodar_dataset.py video.mp4 --limiar-ear 0.21 \
        --saida saidas/
    python src/avaliacao/rodar_dataset.py video.mp4 --rotulo drowsy
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

# Torna os módulos de src/ importáveis quando o script roda direto.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from deteccao_face import DetectorFacial
from dto import PosturaDTO
from indice import calcular as calcular_indice
from metricas import (
    CalibradorEAR,
    MonitorFadiga,
    calcular_ear,
    calcular_mar,
)
from postura import MonitorPostura, estimar_angulos
from qualidade import AvaliadorQualidade

RAIZ = Path(__file__).resolve().parent.parent.parent

# O console do Windows abre em cp1252 e derrubaria o script ao imprimir acentos.
for _fluxo in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, ValueError):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

# Acima disto o FPS lido do contêiner é tratado como corrompido.
FPS_MAXIMO_PLAUSIVEL = 240
FPS_PADRAO = 30.0

# Faixas do Índice de Fadiga — as mesmas de indice.NIVEIS_PADRAO.
NIVEL_CRITICO = 75
NIVEL_ALTO = 50
NIVEL_MODERADO = 25

CAMPOS_TELEMETRIA = [
    "video",
    "t_segundos",
    "ear",
    "ear_suave",
    "abertura",
    "mar",
    "perclos_p80",
    "perclos_simples",
    "piscadas_por_min",
    "bocejos_total",
    "microsono",
    "pitch",
    "roll",
    "qualidade",
    "utilizavel",
    "indice_fadiga",
    "indice_nivel",
]

CAMPOS_PREDICAO = [
    "video",
    "inicio_s",
    "fim_s",
    "indice_medio",
    "nivel",
    "predito",
    "qualidade_media",
    "pct_descartado",
    "amostras",
]


def carregar_config(caminho: Path) -> dict:
    """Lê o config.json do sistema.

    Returns:
        O dicionário de configuração.
    """
    with Path(caminho).open(encoding="utf-8") as f:
        return json.load(f)


def _medir_brilho_rapido(frame: np.ndarray) -> float:
    """Mede o brilho médio com a mesma amostragem de 1/16 dos pixels do HUD.

    Returns:
        Média dos níveis de cinza (0–255) da amostra.
    """
    return float(cv2.cvtColor(frame[::4, ::4], cv2.COLOR_BGR2GRAY).mean())


def processar_video(  # noqa: C901, PLR0912, PLR0914, PLR0915 — laço de frames linear, espelha o main.py
    caminho: Path,
    cfg: dict,
    limiar_manual: float | None,
    intervalo_registro: float,
    *,
    verboso: bool = True,
) -> tuple[list, list, dict]:
    """Roda o pipeline completo sobre o vídeo.

    Returns:
        Tupla (telemetria, predições por janela, resumo do processamento).

    Raises:
        SystemExit: se o vídeo não puder ser aberto.
    """
    cap = cv2.VideoCapture(str(caminho))
    if not cap.isOpened():
        msg = f"Não foi possível abrir o vídeo: {caminho}"
        raise SystemExit(msg)

    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0 or fps > FPS_MAXIMO_PLAUSIVEL:
        fps = FPS_PADRAO
        print(f"[aviso] FPS do vídeo inválido; assumindo {fps:.0f}.", file=sys.stderr)
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    det = DetectorFacial()
    mon = MonitorFadiga(cfg)
    pos = MonitorPostura(cfg)
    qual = AvaliadorQualidade(cfg)
    lim = cfg["limiares"]
    cfg_idc = cfg.get("indice", {})
    cfg_ds = cfg.get("dataset", {})

    cal_s = float(cfg_ds.get("calibracao_segundos", 10.0))
    janela_pred = float(cfg_ds.get("janela_predicao_segundos", 30.0))
    corte = float(cfg_ds.get("indice_corte_fadigado", 50.0))

    # O calibrador usa time.monotonic() como marco inicial; no modo dataset o
    # tempo começa em zero, então alinhamos o marco ao relógio do vídeo.
    cal = CalibradorEAR(
        duracao_s=cal_s,
        amostras_min=max(5, int(cal_s * fps * 0.3)),
        fator=float(cfg["calibracao"]["fator_limiar"]),
        _inicio=0.0,
    )
    if limiar_manual is not None:
        # Base derivada do limiar informado, mantendo a mesma razão da calibração.
        base = limiar_manual / float(cfg["calibracao"]["fator_limiar"])
        cal.definir(base, limiar_manual)
        mon.definir_base(base, limiar_manual)

    telemetria: list[dict] = []
    janelas: list[dict] = []
    janela_atual: list[dict] = []
    janela_inicio = 0.0
    proximo_registro = 0.0
    n = 0
    n_com_rosto = 0
    t0_real = time.perf_counter()

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t = n / fps  # <<< tempo do VÍDEO, não do relógio
        n += 1

        lm = det.processar(frame)
        if lm is not None:
            n_com_rosto += 1
        brilho = _medir_brilho_rapido(frame) if n % 15 == 1 else None
        q = qual.avaliar(frame, lm, brilho)

        m = None
        p = PosturaDTO.sem_rosto()

        if lm is not None and q.utilizavel:
            h, w = frame.shape[:2]
            ear = calcular_ear(lm, w, h)
            mar = calcular_mar(lm, w, h)
            angulos = estimar_angulos(lm, w, h)

            if cal.limiar is None:
                cal.alimentar(ear, agora=t)
                pos.coletar_neutro(angulos)
                if cal.limiar is not None:
                    mon.definir_base(cal.base, cal.limiar)
                    neutro = pos.consolidar_neutro()
                    if verboso:
                        print(
                            f"  calibrado em t={t:.1f}s: base={cal.base:.4f} "
                            f"limiar={cal.limiar:.4f} neutro={neutro}"
                        )
            else:
                m = mon.atualizar(ear, mar, agora=t)
                p = pos.atualizar(angulos, agora=t)

        idc = calcular_indice(m, p, lim, cfg_idc, None)

        if m is not None and t >= proximo_registro:
            telemetria.append({
                "video": caminho.name,
                "t_segundos": round(t, 2),
                "ear": m.ear,
                "ear_suave": m.ear_suave,
                "abertura": m.abertura,
                "mar": m.mar,
                "perclos_p80": m.perclos_p80,
                "perclos_simples": m.perclos_simples,
                "piscadas_por_min": m.piscadas_por_min,
                "bocejos_total": m.bocejos_total,
                "microsono": int(m.microsono),
                "pitch": p.pitch,
                "roll": p.roll,
                "qualidade": q.score,
                "utilizavel": int(q.utilizavel),
                "indice_fadiga": idc.indice,
                "indice_nivel": idc.nivel,
            })
            proximo_registro = t + intervalo_registro

        if idc.indice is not None:
            janela_atual.append({
                "indice": idc.indice,
                "q": q.score,
                "descartado": not q.utilizavel,
            })

        # Fecha a janela de predição a cada `janela_pred` segundos de VÍDEO.
        if t - janela_inicio >= janela_pred:
            janelas.append(
                _fechar_janela(caminho.name, janela_inicio, t, janela_atual, corte)
            )
            janela_atual = []
            janela_inicio = t

        if verboso and total_frames and n % 500 == 0:
            print(
                f"  {n}/{total_frames} frames ({100 * n / total_frames:.0f}%)",
                end="\r",
                file=sys.stderr,
            )

    # Última janela parcial: só conta se tiver ao menos 1/3 da duração nominal,
    # para um resto de 2 s não virar uma predição com o mesmo peso das demais.
    duracao_final = (n / fps) - janela_inicio
    if janela_atual and duracao_final >= janela_pred / 3:
        janelas.append(
            _fechar_janela(caminho.name, janela_inicio, n / fps, janela_atual, corte)
        )

    cap.release()
    det.fechar()

    resumo = {
        "video": caminho.name,
        "frames": n,
        "fps_video": round(fps, 2),
        "duracao_s": round(n / fps, 1),
        "pct_com_rosto": round(100.0 * n_com_rosto / n, 1) if n else 0.0,
        "calibrado": cal.limiar is not None,
        "limiar_ear": round(cal.limiar, 4) if cal.limiar else None,
        "amostras_telemetria": len(telemetria),
        "janelas": len(janelas),
        "tempo_processamento_s": round(time.perf_counter() - t0_real, 1),
    }
    if resumo["tempo_processamento_s"] > 0:
        resumo["velocidade_x_tempo_real"] = round(
            resumo["duracao_s"] / resumo["tempo_processamento_s"], 1
        )
    return telemetria, janelas, resumo


def _fechar_janela(
    video: str, inicio: float, fim: float, amostras: list[dict], corte: float
) -> dict:
    """Resume uma janela de predição num único rótulo alerta/fadigado.

    Returns:
        Linha de predição da janela, no formato de `CAMPOS_PREDICAO`.
    """
    if not amostras:
        return {
            "video": video,
            "inicio_s": round(inicio, 1),
            "fim_s": round(fim, 1),
            "indice_medio": None,
            "nivel": "SEM SINAL",
            "predito": "indefinido",
            "qualidade_media": 0.0,
            "pct_descartado": 100.0,
            "amostras": 0,
        }
    indices = [a["indice"] for a in amostras]
    medio = float(np.mean(indices))
    qmed = float(np.mean([a["q"] for a in amostras]))
    pct_desc = 100.0 * sum(a["descartado"] for a in amostras) / len(amostras)

    if medio >= NIVEL_CRITICO:
        nivel = "CRITICO"
    elif medio >= NIVEL_ALTO:
        nivel = "ALTO"
    elif medio >= NIVEL_MODERADO:
        nivel = "MODERADO"
    else:
        nivel = "BAIXO"

    return {
        "video": video,
        "inicio_s": round(inicio, 1),
        "fim_s": round(fim, 1),
        "indice_medio": round(medio, 1),
        "nivel": nivel,
        "predito": "fadigado" if medio >= corte else "alerta",
        "qualidade_media": round(qmed, 3),
        "pct_descartado": round(pct_desc, 1),
        "amostras": len(amostras),
    }


def _escrever(caminho: Path, campos: list[str], linhas: list[dict]) -> None:
    """Grava as linhas num CSV com cabeçalho, criando o diretório se preciso."""
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with Path(caminho).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=campos)
        w.writeheader()
        w.writerows(linhas)
    print(f"  gerado: {caminho}")


def main() -> int:
    """Ponto de entrada de linha de comando: processa um vídeo e grava os CSVs.

    Returns:
        Código de saída do processo (0 = sucesso).

    Raises:
        SystemExit: se o vídeo informado não existir.
    """
    ap = argparse.ArgumentParser(
        description="Processa um vídeo de dataset e gera telemetria + predições."
    )
    ap.add_argument("video", help="caminho do arquivo de vídeo")
    ap.add_argument(
        "--saida",
        default=str(RAIZ / "docs" / "datasets"),
        help="diretório de saída dos CSVs",
    )
    ap.add_argument("--config", default=str(RAIZ / "config.json"))
    ap.add_argument(
        "--limiar-ear",
        type=float,
        default=None,
        help="limiar de EAR manual (pula a calibração automática)",
    )
    ap.add_argument(
        "--intervalo",
        type=float,
        default=1.0,
        help="intervalo entre amostras de telemetria, em segundos de vídeo",
    )
    ap.add_argument(
        "--rotulo",
        default=None,
        help="rótulo real do vídeo inteiro (alerta/fadigado), se conhecido — "
        "gravado junto das predições para facilitar a avaliação",
    )
    ap.add_argument("--silencioso", action="store_true")
    a = ap.parse_args()

    caminho = Path(a.video)
    if not caminho.exists():
        msg = f"Vídeo não encontrado: {caminho}"
        raise SystemExit(msg)

    cfg = carregar_config(Path(a.config))
    print(f"\nProcessando {caminho.name} ...")
    tel, preds, resumo = processar_video(
        caminho, cfg, a.limiar_ear, a.intervalo, verboso=not a.silencioso
    )

    if a.rotulo:
        for linha in preds:
            linha["real"] = a.rotulo

    saida = Path(a.saida)
    base = caminho.stem
    _escrever(saida / f"telemetria_{base}.csv", CAMPOS_TELEMETRIA, tel)
    campos_pred = CAMPOS_PREDICAO + (["real"] if a.rotulo else [])
    _escrever(saida / f"predicoes_{base}.csv", campos_pred, preds)

    print("\nResumo:")
    for k, v in resumo.items():
        print(f"  {k:26s} {v}")
    if not resumo["calibrado"]:
        print(
            "\n[ATENÇÃO] A calibração não concluiu — vídeo curto demais, sem rosto "
            "nos primeiros segundos ou qualidade de sinal insuficiente.\n"
            "          Use --limiar-ear para informar o limiar manualmente."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
