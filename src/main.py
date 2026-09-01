"""
main.py — Loop principal: captura → Face Mesh → qualidade → métricas → índice →
alertas → telemetria, com medição de latência por frame (meta ≤ 50 ms).

Todo o desenho de tela vive em src/hud.py: este arquivo apenas monta o
dicionário de estado e chama hud.desenhar(). Isso mantém o loop legível e
permite desligar a interface inteira num só ponto para o modo headless do
Raspberry Pi (config.json -> "hud"."habilitado": false).

Privacy by design (LGPD): frames processados apenas em RAM e descartados;
persistem somente vetores numéricos e índices de fadiga. O perfil guarda apenas
um apelido e números derivados — nunca imagem nem dado pessoal.

USO
    python src/main.py                      # pergunta o apelido no terminal
    python src/main.py --usuario arthur     # carrega o perfil e pula a calibração
    python src/main.py --anonimo            # não usa nem grava perfil
"""

from __future__ import annotations
import argparse
import json
import logging
import sys
import time
import uuid
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).parent))

from alertas import GerenciadorAlertas
from armazenamento import Telemetria
from deteccao_face import DetectorFacial
from hud import HUD, classificar_brilho, medir_brilho
from indice import calcular as calcular_indice
from latencia import MedidorLatencia
from metricas import CalibradorEAR, MonitorFadiga, calcular_ear, calcular_mar
from perfil import Perfil, obter_usuario
from postura import MonitorPostura, estimar_angulos
from qualidade import AvaliadorQualidade

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("main")

RAIZ = Path(__file__).resolve().parent.parent
FLAG_CONSENTIMENTO = RAIZ / "consentimento.flag"


def carregar_config() -> dict:
    with open(RAIZ / "config.json", encoding="utf-8") as f:
        return json.load(f)


def obter_consentimento(cfg: dict) -> bool:
    """TCLE simplificado em tela — o TCLE formal impresso fica em docs/."""
    if not cfg["lgpd"]["exigir_consentimento"]:
        return True
    if FLAG_CONSENTIMENTO.exists():
        return True
    print(
        "\n=== TERMO DE CONSENTIMENTO (resumo) ===\n"
        "Este sistema monitora sinais de fadiga pela webcam.\n"
        "Nenhuma imagem é gravada ou transmitida: os frames são processados\n"
        "em memória e descartados; persistem apenas índices numéricos.\n"
    )
    resp = input("Você consente com o monitoramento? (s/N): ").strip().lower()
    if resp == "s":
        FLAG_CONSENTIMENTO.write_text(time.strftime("%Y-%m-%d %H:%M:%S"))
        return True
    return False


def novo_calibrador(cfg: dict) -> CalibradorEAR:
    c = cfg["calibracao"]
    return CalibradorEAR(
        duracao_s=float(c["ear_segundos"]),
        amostras_min=int(c["ear_amostras_minimas"]),
        fator=float(c["fator_limiar"]),
    )


def aplicar_perfil(perfil: Perfil, cal: CalibradorEAR, monitor: MonitorFadiga,
                   postura: MonitorPostura):
    """Injeta a linha de base salva, dispensando a calibração desta sessão."""
    cal.definir(perfil.ear_base, perfil.ear_limiar)
    monitor.definir_base(perfil.ear_base, perfil.ear_limiar)
    postura.definir_neutro(perfil.pitch_neutro, perfil.roll_neutro)


def main() -> int:
    ap = argparse.ArgumentParser(description="Monitor de fadiga por webcam.")
    ap.add_argument("--usuario", default=None,
                    help="apelido do perfil (pula a calibração se já existir)")
    ap.add_argument("--anonimo", action="store_true",
                    help="não carrega nem grava perfil")
    args = ap.parse_args()

    cfg = carregar_config()
    if not obter_consentimento(cfg):
        log.info("Consentimento negado. Encerrando sem coletar dados.")
        return 0

    # ------- perfil do usuário -------
    cfg_perfil = cfg.get("perfil", {})
    dir_perfis = RAIZ / cfg_perfil.get("diretorio", "perfis")
    usar_perfil = bool(cfg_perfil.get("habilitado", True)) and not args.anonimo
    usuario = obter_usuario(cfg, args.usuario, interativo=usar_perfil) \
        if usar_perfil else "anonimo"
    perfil = Perfil.carregar(usuario, dir_perfis) if usar_perfil else None
    if perfil and perfil.expirado(float(cfg_perfil.get("validade_dias", 30))):
        log.info("Perfil de '%s' tem %.0f dias — recalibrando.",
                 usuario, perfil.dias_desde_calibracao() or 0)
        perfil.ear_base = perfil.ear_limiar = None
    if perfil is None and usar_perfil:
        perfil = Perfil(usuario=usuario)

    cam_cfg = cfg["camera"]
    cap = cv2.VideoCapture(int(cam_cfg["indice"]))
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, cam_cfg["largura"])
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cam_cfg["altura"])
    cap.set(cv2.CAP_PROP_FPS, cam_cfg["fps"])
    if not cap.isOpened():
        log.error("Não foi possível abrir a câmera %s.", cam_cfg["indice"])
        return 1

    detector = DetectorFacial()
    monitor = MonitorFadiga(cfg)
    postura = MonitorPostura(cfg)
    calibrador = novo_calibrador(cfg)
    qualidade = AvaliadorQualidade(cfg)
    medidor = MedidorLatencia(limiar_ms=float(cfg["limiares"]["latencia_max_ms"]))
    alertas = GerenciadorAlertas(cfg)
    telemetria = Telemetria(cfg, sessao_id=uuid.uuid4().hex[:8], usuario=usuario)
    hud = HUD(cfg)

    if perfil and perfil.calibrado:
        aplicar_perfil(perfil, calibrador, monitor, postura)
        log.info("Perfil '%s' carregado (%d sessões): limiar EAR %.3f, "
                 "neutro pitch %.1f roll %.1f. Calibração dispensada — 'c' recalibra.",
                 usuario, perfil.sessoes, perfil.ear_limiar,
                 perfil.pitch_neutro, perfil.roll_neutro)

    cfg_hud = cfg.get("hud", {})
    lim = cfg["limiares"]
    cfg_idc = cfg.get("indice", {})
    mostrar_janela = bool(cfg_hud.get("habilitado", True))
    intervalo_brilho = int(cfg_hud.get("intervalo_brilho_frames", 15))
    faixas_brilho = cfg_hud.get("brilho", {"baixa_max": 80.0, "adequada_max": 180.0})
    intervalo_reg = float(cfg["telemetria"]["intervalo_registro_segundos"])

    ultimo_registro = 0.0
    inicio_sessao = time.monotonic()
    n_frames = 0
    brilho_valor: float | None = None
    brilho_classe: str | None = None

    if mostrar_janela:
        log.info("Sistema iniciado. 'q' sai, 'c' recalibra, 'h' alterna o HUD, "
                 "'l' alterna a legenda detalhada.")
    else:
        log.info("Sistema iniciado em modo headless. Ctrl+C para sair.")

    try:
        while True:
            ret, frame = cap.read()
            if not ret:
                log.error("Falha ao capturar frame.")
                break

            medidor.inicio()
            agora = time.monotonic()
            h, w = frame.shape[:2]
            landmarks = detector.processar(frame)
            n_frames += 1

            # ------- iluminação do ambiente (amostrada, não a cada frame) -------
            if n_frames % intervalo_brilho == 1 or brilho_valor is None:
                brilho_valor = medir_brilho(frame)
                brilho_classe = classificar_brilho(brilho_valor, faixas_brilho)

            # ------- qualidade do sinal -------
            # Roda ANTES das métricas: um frame ruim é descartado em vez de
            # contaminar o PERCLOS, as piscadas e o índice com valores inventados.
            q = qualidade.avaliar(frame, landmarks, brilho_valor)

            m = None
            p = {"pitch": None, "roll": None, "yaw": None, "postura_ruim": False,
                 "alerta_postura": False, "segundos_ruim": 0.0}
            desvio_piscada = None

            if landmarks is not None and q["utilizavel"]:
                ear = calcular_ear(landmarks, w, h)
                mar = calcular_mar(landmarks, w, h)
                angulos = estimar_angulos(landmarks, w, h)
                hud.registrar_ear(ear)

                if calibrador.limiar is None:
                    calibrador.alimentar(ear, agora=agora)
                    postura.coletar_neutro(angulos)
                    if calibrador.limiar is not None:
                        monitor.definir_base(calibrador.base, calibrador.limiar)
                        postura.consolidar_neutro()
                        log.info("EAR calibrado: base %.3f, limiar %.3f | "
                                 "postura neutra: pitch %.1f roll %.1f",
                                 calibrador.base, calibrador.limiar,
                                 postura.pitch_neutro, postura.roll_neutro)
                else:
                    m = monitor.atualizar(ear, mar, agora=agora)
                    p = postura.atualizar(angulos, agora=agora)
                    if perfil:
                        desvio_piscada = perfil.desvio_piscada_pct(
                            m.get("duracao_piscada_s"))

            idc = calcular_indice(m, p, lim, cfg_idc, desvio_piscada)

            if m is not None:
                # ------- regras de alerta (objetivo específico 3) -------
                if m["microsono"]:
                    if alertas.emitir("microsono",
                                      "Sinal de micro-sono detectado. Faça uma pausa.",
                                      {"ear": m["ear"]}):
                        hud.acionar_banner("PAUSA RECOMENDADA — sinal de micro-sono")
                if m["perclos_p80"] >= float(lim["perclos_alerta_pct"]):
                    if alertas.emitir("perclos",
                                      "Fadiga ocular elevada (PERCLOS). Pausa recomendada.",
                                      {"perclos_p80": m["perclos_p80"]}):
                        hud.acionar_banner("PAUSA RECOMENDADA — fadiga ocular (PERCLOS)")
                if m["piscadas_por_min"] > int(lim["piscadas_min_alerta"]):
                    if alertas.emitir("piscadas", "Frequência de piscadas elevada.",
                                      {"piscadas_min": m["piscadas_por_min"]}):
                        hud.acionar_banner("ATENÇÃO — frequência de piscadas elevada")
                if p["alerta_postura"]:
                    if alertas.emitir("postura",
                                      "Postura cervical inadequada sustentada. Ajuste a posição.",
                                      {"pitch": p["pitch"], "roll": p["roll"]}):
                        hud.acionar_banner("ATENÇÃO — ajuste a postura cervical")

            lat_ms = medidor.fim()

            # ------- telemetria periódica -------
            if m is not None and (agora - ultimo_registro) >= intervalo_reg:
                telemetria.registrar(
                    m, p, lat_ms, brilho_medio=brilho_valor, indice=idc,
                    qualidade_media=qualidade.qualidade_media,
                    pct_frames_descartados=qualidade.pct_descartados,
                    desvio_piscada_pct=desvio_piscada)
                qualidade.reiniciar_acumulado()
                ultimo_registro = agora

            # ------- interface (desligada por completo no modo edge) -------
            if not mostrar_janela:
                continue

            est = medidor.estatisticas()
            hud.desenhar(frame, {
                "m": m,
                "p": p,
                "landmarks": landmarks,
                "latencia_ms": lat_ms,
                "fps": est["fps_estimado"],
                "luz": (brilho_classe, brilho_valor) if brilho_valor is not None else None,
                "calibrando": calibrador.limiar is None,
                "progresso": calibrador.progresso,
                "sessao_s": agora - inicio_sessao,
                "ear_limiar": calibrador.limiar,
                "qualidade": q,
                "indice": idc,
                "usuario": usuario,
                "desvio_piscada_pct": desvio_piscada,
            })

            cv2.imshow("Monitor de Fadiga - TCC", frame)
            tecla = cv2.waitKey(1) & 0xFF
            if tecla == ord("q"):
                break
            if tecla == ord("c"):
                calibrador = novo_calibrador(cfg)
                log.info("Recalibrando EAR e postura neutra...")
            if tecla == ord("h"):
                hud.habilitado = not hud.habilitado
                log.info("HUD %s.", "ligado" if hud.habilitado else "desligado")
            if tecla == ord("l"):
                hud.legenda_detalhada = not hud.legenda_detalhada
                log.info("Legenda %s.",
                         "detalhada" if hud.legenda_detalhada else "compacta")

    except KeyboardInterrupt:
        log.info("Interrompido pelo usuário.")
    finally:
        # O perfil só é atualizado se esta sessão realmente calibrou algo — uma
        # sessão que apenas reusou o perfil não deve reescrevê-lo.
        if perfil and calibrador.limiar is not None and calibrador.base is not None:
            perfil.atualizar(
                ear_base=calibrador.base, ear_limiar=calibrador.limiar,
                pitch_neutro=postura.pitch_neutro, roll_neutro=postura.roll_neutro,
                piscada_mediana_s=monitor.duracao_piscada_mediana,
                peso_historico=float(cfg_perfil.get("peso_historico", 0.7)))
            perfil.salvar(dir_perfis)

        est = medidor.estatisticas()
        log.info("Latência final: %s", est)
        cap.release()
        cv2.destroyAllWindows()
        detector.fechar()
        alertas.fechar()
        telemetria.fechar()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
