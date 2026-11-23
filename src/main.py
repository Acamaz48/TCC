# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""main.py — Loop principal do monitor de fadiga por webcam.

Captura → Face Mesh → qualidade → métricas → índice → alertas → telemetria,
com medição de latência por frame (meta ≤ 50 ms).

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
import webbrowser
from pathlib import Path
from typing import TYPE_CHECKING, Any

import cv2

sys.path.insert(0, str(Path(__file__).parent))

from alertas import GerenciadorAlertas
from armazenamento import Telemetria
from avaliacao.dashboard import PAINEL_PADRAO, contar_amostras, gerar_painel
from deteccao_face import DetectorFacial
from dto import PerfilDTO, PosturaDTO
from hud import HUD, ajustar_a_janela, classificar_brilho, medir_brilho
from indice import calcular as calcular_indice
from janelas import (
    ha_interface,
    perguntar_apelido,
    perguntar_consentimento,
    perguntar_ver_relatorio,
)
from latencia import MedidorLatencia
from metricas import CalibradorEAR, MonitorFadiga, calcular_ear, calcular_mar
from parsers import ANONIMO
from perfil import PerfilService, obter_usuario
from postura import MonitorPostura, estimar_angulos
from qualidade import AvaliadorQualidade
from som import AlarmeSonoro

if TYPE_CHECKING:
    from collections.abc import Sequence

    import numpy as np

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger("main")

RAIZ = Path(__file__).resolve().parent.parent
FLAG_CONSENTIMENTO = RAIZ / "consentimento.flag"
JANELA = "Monitor de Fadiga - TCC"


def carregar_config() -> dict:
    """Lê o config.json da raiz do projeto.

    Returns:
        A configuração como dicionário.
    """
    with Path(RAIZ / "config.json").open(encoding="utf-8") as f:
        return json.load(f)


def borrar_rosto(
    frame: np.ndarray, landmarks: Sequence[Any] | None, margem: float = 0.25
) -> None:
    """Borra a região do rosto na janela (modo privacidade, LGPD).

    Aplica um borrão pesado na caixa dos landmarks com margem extra; se não
    houver rosto detectado neste frame, borra o quadro inteiro — assim o
    rosto nunca "vaza" nos frames em que a detecção falha. Afeta SOMENTE a
    exibição: as métricas já foram calculadas antes, sobre o frame original.
    """
    h, w = frame.shape[:2]
    if landmarks is None:
        frame[:] = cv2.GaussianBlur(frame, (51, 51), 30)
        return
    xs = [lm.x for lm in landmarks]
    ys = [lm.y for lm in landmarks]
    mx = (max(xs) - min(xs)) * margem
    my = (max(ys) - min(ys)) * margem
    x1 = max(0, int((min(xs) - mx) * w))
    x2 = min(w, int((max(xs) + mx) * w))
    y1 = max(0, int((min(ys) - my) * h))
    y2 = min(h, int((max(ys) + my) * h))
    if x2 > x1 and y2 > y1:
        roi = frame[y1:y2, x1:x2]
        frame[y1:y2, x1:x2] = cv2.GaussianBlur(roi, (71, 71), 40)


def obter_consentimento(cfg: dict, usuario: str, perfil: PerfilDTO | None) -> bool:
    """Consentimento LGPD por usuário, perguntado logo após o apelido.

    Devolve True para exibir o rosto normalmente e False para exibi-lo
    BORRADO na janela (modo privacidade). A decisão — sim ou não — fica
    registrada no perfil do usuário com data/hora e não é perguntada de
    novo; para mudar de ideia, basta apagar o perfil em 'perfis/'.
    No modo anônimo o aceite vai para o consentimento.flag, e a recusa
    vale só para a sessão atual.

    Returns:
        True para exibir o rosto; False para borrá-lo na janela.
    """
    if not cfg["lgpd"]["exigir_consentimento"]:
        return True
    if perfil is not None and perfil.consentimento_em is not None:
        return perfil.consentimento_imagem  # decisão já registrada em outra sessão
    if perfil is None and FLAG_CONSENTIMENTO.exists():
        return True  # modo anônimo já consentido nesta máquina

    decisao = perguntar_consentimento(usuario) if ha_interface() else None
    if decisao is None:
        # Fechou o termo sem responder: nada é registrado (não há consentimento)
        # e, por precaução, o rosto fica borrado nesta sessão.
        log.warning(
            "Termo sem resposta (janela fechada ou sem interface) — nada "
            "registrado; rosto borrado nesta sessão e o termo será apresentado "
            "de novo na próxima."
        )
        return False
    quando = time.strftime("%Y-%m-%d %H:%M:%S")
    if perfil is not None:
        PerfilService.registrar_consentimento(perfil, decisao=decisao, quando=quando)
    elif decisao:
        FLAG_CONSENTIMENTO.write_text(quando)
    return decisao


def novo_calibrador(cfg: dict) -> CalibradorEAR:
    """Cria um calibrador de EAR zerado a partir da seção "calibracao".

    Returns:
        Um `CalibradorEAR` pronto para receber amostras.
    """
    c = cfg["calibracao"]
    return CalibradorEAR(
        duracao_s=float(c["ear_segundos"]),
        amostras_min=int(c["ear_amostras_minimas"]),
        fator=float(c["fator_limiar"]),
    )


def aplicar_perfil(
    perfil: PerfilDTO,
    cal: CalibradorEAR,
    monitor: MonitorFadiga,
    postura: MonitorPostura,
) -> None:
    """Injeta a linha de base salva, dispensando a calibração desta sessão."""
    cal.definir(perfil.ear_base, perfil.ear_limiar)
    monitor.definir_base(perfil.ear_base, perfil.ear_limiar)
    postura.definir_neutro(perfil.pitch_neutro, perfil.roll_neutro)


def oferecer_relatorio(cfg: dict, usuario: str, sessao_id: str) -> None:
    """Ao fim da sessão, pergunta se a pessoa quer ver o painel e o abre.

    O painel mostra só as sessões DESTE usuário (no modo anônimo, só esta
    sessão): numa máquina compartilhada, ninguém vê a telemetria dos outros.
    """
    csv = Path(cfg["telemetria"]["csv_fallback"])
    amostras = contar_amostras(csv, sessao_id) if csv.exists() else 0
    if amostras == 0:
        log.info("Sessão sem amostras de telemetria — relatório não oferecido.")
        return
    if not perguntar_ver_relatorio(amostras):
        return
    filtro = {"sessao_id": sessao_id} if usuario == ANONIMO else {"usuario": usuario}
    gerar_painel(csv, cfg, PAINEL_PADRAO, f"Telemetria de Fadiga — {usuario}", **filtro)
    log.info("Painel gerado em %s — abrindo no navegador.", PAINEL_PADRAO)
    webbrowser.open(PAINEL_PADRAO.as_uri())


def main() -> int:  # noqa: C901, PLR0912, PLR0914, PLR0915 — loop de captura; dividir arrisca a latência de 50 ms/frame
    """Ponto de entrada: perfil, consentimento, calibração e loop de captura.

    Returns:
        Código de saída do processo (0 em sucesso, 1 se a câmera falhar).
    """
    ap = argparse.ArgumentParser(description="Monitor de fadiga por webcam.")
    ap.add_argument(
        "--usuario",
        default=None,
        help="apelido do perfil (pula a calibração se já existir)",
    )
    ap.add_argument(
        "--anonimo", action="store_true", help="não carrega nem grava perfil"
    )
    args = ap.parse_args()

    cfg = carregar_config()

    # ------- perfil do usuário (o apelido vem ANTES do consentimento) -------
    cfg_perfil = cfg.get("perfil", {})
    perfis = PerfilService(
        RAIZ / cfg_perfil.get("diretorio", "perfis"),
        peso_historico=float(cfg_perfil.get("peso_historico", 0.7)),
    )
    tem_janelas = ha_interface()
    usar_perfil = bool(cfg_perfil.get("habilitado", True)) and not args.anonimo
    usuario = (
        obter_usuario(
            cfg,
            args.usuario,
            perguntar=(lambda: perguntar_apelido(perfis.listar_usuarios()))
            if tem_janelas
            else None,
        )
        if usar_perfil
        else ANONIMO
    )
    perfil = perfis.carregar(usuario) if usar_perfil else None
    if perfil and perfis.expirado(perfil, float(cfg_perfil.get("validade_dias", 30))):
        log.info(
            "Perfil de '%s' tem %.0f dias — recalibrando.",
            usuario,
            perfis.dias_desde_calibracao(perfil) or 0,
        )
        perfis.invalidar_calibracao(perfil)
    if perfil is None and usar_perfil:
        perfil = PerfilDTO(usuario=usuario)

    # ------- consentimento LGPD de exibição da imagem (por usuário) -------
    exibir_rosto = obter_consentimento(cfg, usuario, perfil)
    # borrão em tempo de execução: a tecla 'p' alterna, mas SÓ para quem
    # consentiu exibir o rosto — quem negou fica travado no borrão (LGPD).
    borrar_ativo = not exibir_rosto
    if not exibir_rosto:
        log.info(
            "Exibição do rosto NEGADA por '%s' — rosto será borrado na janela "
            "(modo privacidade). O monitoramento segue normal.",
            usuario,
        )
    if perfil is not None and perfil.consentimento_em is not None:
        perfis.salvar(perfil)  # registra a decisão mesmo se a sessão cair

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
    sessao_id = uuid.uuid4().hex[:8]
    telemetria = Telemetria(cfg, sessao_id=sessao_id, usuario=usuario)
    hud = HUD(cfg)

    if perfil and perfis.calibrado(perfil):
        aplicar_perfil(perfil, calibrador, monitor, postura)
        log.info(
            "Perfil '%s' carregado (%d sessões): limiar EAR %.3f, "
            "neutro pitch %.1f roll %.1f. Calibração dispensada — 'c' recalibra.",
            usuario,
            perfil.sessoes,
            perfil.ear_limiar,
            perfil.pitch_neutro,
            perfil.roll_neutro,
        )

    cfg_hud = cfg.get("hud", {})
    lim = cfg["limiares"]
    cfg_idc = cfg.get("indice", {})
    alarme = AlarmeSonoro(cfg)
    mostrar_janela = bool(cfg_hud.get("habilitado", True))
    intervalo_brilho = int(cfg_hud.get("intervalo_brilho_frames", 15))
    faixas_brilho = cfg_hud.get("brilho", {"baixa_max": 80.0, "adequada_max": 180.0})
    intervalo_reg = float(cfg["telemetria"]["intervalo_registro_segundos"])

    ultimo_registro = 0.0
    inicio_sessao = time.monotonic()
    n_frames = 0
    brilho_valor: float | None = None
    brilho_classe: str | None = None

    redimensionar = bool(cfg_hud.get("janela_redimensionavel", True))
    if mostrar_janela:
        # WINDOW_NORMAL deixa a janela ser redimensionada e maximizada; o frame
        # é encaixado no tamanho atual a cada quadro (hud.ajustar_a_janela).
        cv2.namedWindow(
            JANELA, cv2.WINDOW_NORMAL if redimensionar else cv2.WINDOW_AUTOSIZE
        )
        if redimensionar:
            cv2.resizeWindow(JANELA, int(cam_cfg["largura"]), int(cam_cfg["altura"]))
        log.info(
            "Sistema iniciado. 'q' sai, 'c' recalibra, 'p' privacidade, "
            "'h' alterna o HUD, 'l' alterna a legenda detalhada."
        )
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
            p = PosturaDTO.sem_rosto()
            desvio_piscada = None

            if landmarks is not None and q.utilizavel:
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
                        log.info(
                            "EAR calibrado: base %.3f, limiar %.3f | "
                            "postura neutra: pitch %.1f roll %.1f",
                            calibrador.base,
                            calibrador.limiar,
                            postura.pitch_neutro,
                            postura.roll_neutro,
                        )
                else:
                    m = monitor.atualizar(ear, mar, agora=agora)
                    p = postura.atualizar(angulos, agora=agora)
                    if perfil:
                        desvio_piscada = perfis.desvio_piscada_pct(
                            perfil, m.duracao_piscada_s
                        )

            idc = calcular_indice(m, p, lim, cfg_idc, desvio_piscada)

            # ------- alarme sonoro: ALTO avisa; CRÍTICO escala com o tempo -------
            if alarme.atualizar(idc.nivel):
                if alarme.degrau:
                    hud.acionar_banner(
                        f"ALARME {alarme.degrau}/4 — Índice CRÍTICO há "
                        f"{alarme.segundos_em_critico():.0f} s: faça uma pausa"
                    )
                else:
                    hud.acionar_banner(
                        f"ALARME — Índice de Fadiga em nível {idc.nivel}: "
                        "faça uma pausa"
                    )

            if m is not None:
                # ------- regras de alerta (objetivo específico 3) -------
                if m.microsono and alertas.emitir(
                    "microsono",
                    "Sinal de micro-sono detectado. Faça uma pausa.",
                    {"ear": m.ear},
                ):
                    hud.acionar_banner("PAUSA RECOMENDADA — sinal de micro-sono")
                if m.perclos_p80 >= float(lim["perclos_alerta_pct"]) and alertas.emitir(
                    "perclos",
                    "Fadiga ocular elevada (PERCLOS). Pausa recomendada.",
                    {"perclos_p80": m.perclos_p80},
                ):
                    hud.acionar_banner("PAUSA RECOMENDADA — fadiga ocular (PERCLOS)")
                if m.piscadas_por_min > int(
                    lim["piscadas_min_alerta"]
                ) and alertas.emitir(
                    "piscadas",
                    "Frequência de piscadas elevada.",
                    {"piscadas_min": m.piscadas_por_min},
                ):
                    hud.acionar_banner("ATENÇÃO — frequência de piscadas elevada")
                if p.alerta_postura and alertas.emitir(
                    "postura",
                    "Postura cervical inadequada sustentada. Ajuste a posição.",
                    {"pitch": p.pitch, "roll": p.roll},
                ):
                    hud.acionar_banner("ATENÇÃO — ajuste a postura cervical")

            lat_ms = medidor.fim()

            # ------- telemetria periódica -------
            if m is not None and (agora - ultimo_registro) >= intervalo_reg:
                telemetria.registrar(
                    m,
                    p,
                    lat_ms,
                    brilho_medio=brilho_valor,
                    indice=idc,
                    qualidade_media=qualidade.qualidade_media,
                    pct_frames_descartados=qualidade.pct_descartados,
                    desvio_piscada_pct=desvio_piscada,
                )
                qualidade.reiniciar_acumulado()
                ultimo_registro = agora

            # ------- interface (desligada por completo no modo headless) -------
            if not mostrar_janela:
                continue

            if borrar_ativo:
                borrar_rosto(frame, landmarks)

            est = medidor.estatisticas()
            hud.desenhar(
                frame,
                {
                    "m": m,
                    "p": p,
                    "landmarks": landmarks,
                    "latencia_ms": lat_ms,
                    "fps": est.fps_estimado,
                    "luz": (brilho_classe, brilho_valor)
                    if brilho_valor is not None
                    else None,
                    "calibrando": calibrador.limiar is None,
                    "progresso": calibrador.progresso,
                    "sessao_s": agora - inicio_sessao,
                    "ear_limiar": calibrador.limiar,
                    "qualidade": q,
                    "indice": idc,
                    "usuario": usuario,
                    "desvio_piscada_pct": desvio_piscada,
                    "privacidade": borrar_ativo,
                    "privacidade_travada": not exibir_rosto,
                },
            )

            if redimensionar:
                _, _, larg_janela, alt_janela = cv2.getWindowImageRect(JANELA)
                frame = ajustar_a_janela(frame, larg_janela, alt_janela)
            cv2.imshow(JANELA, frame)
            tecla = cv2.waitKey(1) & 0xFF
            if tecla == ord("q"):
                break
            if tecla == ord("c"):
                calibrador = novo_calibrador(cfg)
                log.info("Recalibrando EAR e postura neutra...")
            if tecla == ord("p"):
                if exibir_rosto:
                    borrar_ativo = not borrar_ativo
                    log.info(
                        "Modo privacidade %s pela tecla 'p'.",
                        "ATIVADO" if borrar_ativo else "desativado",
                    )
                else:
                    log.info(
                        "Tecla 'p' ignorada: o usuário não consentiu "
                        "exibir o rosto — borrão permanece ativo."
                    )
            if tecla == ord("h"):
                hud.habilitado = not hud.habilitado
                log.info("HUD %s.", "ligado" if hud.habilitado else "desligado")
            if tecla == ord("l"):
                hud.legenda_detalhada = not hud.legenda_detalhada
                log.info(
                    "Legenda %s.", "detalhada" if hud.legenda_detalhada else "compacta"
                )

    except KeyboardInterrupt:
        log.info("Interrompido pelo usuário.")
    finally:
        # O perfil só é atualizado se esta sessão realmente calibrou algo — uma
        # sessão que apenas reusou o perfil não deve reescrevê-lo.
        if perfil and calibrador.limiar is not None and calibrador.base is not None:
            perfis.atualizar(
                perfil,
                ear_base=calibrador.base,
                ear_limiar=calibrador.limiar,
                pitch_neutro=postura.pitch_neutro,
                roll_neutro=postura.roll_neutro,
                piscada_mediana_s=monitor.duracao_piscada_mediana,
            )
            perfis.salvar(perfil)

        est = medidor.estatisticas()
        log.info("Latência final: %s", est)
        cap.release()
        cv2.destroyAllWindows()
        detector.fechar()
        alertas.fechar()
        telemetria.fechar()

    if tem_janelas:
        oferecer_relatorio(cfg, usuario, sessao_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
