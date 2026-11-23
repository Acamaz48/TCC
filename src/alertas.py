# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""alertas.py — Publicação de alertas de pausa via MQTT.

Adaptado de: mariaclaudiafreitas/Projeto-Reconhecimento-do-comportamento-humano
(branch arthur, mosquitto.py / nova.py). Tornado opcional e tolerante a falhas:
sem broker, o sistema segue funcionando e apenas loga no console.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import paho.mqtt.client as mqtt

import som

log = logging.getLogger("alertas")


class GerenciadorAlertas:
    """Emite alertas no console, por bip e (se habilitado) via MQTT."""

    COOLDOWN_S = 120  # evita spam do mesmo alerta

    def __init__(self, cfg: dict) -> None:
        """Conecta ao broker MQTT, se habilitado no config.

        Args:
            cfg: Configuração completa (usa as seções "mqtt" e "alarme").
        """
        m = cfg["mqtt"]
        self.topico = m["topico"]
        self._ultimo: dict[str, float] = {}
        self._cliente = None
        # Bip curto a cada alerta emitido (desligável em config.json -> alarme).
        a = cfg.get("alarme", {})
        self.som = bool(a.get("habilitado", True)) and bool(
            a.get("som_em_alertas", True)
        )
        if m.get("habilitado"):
            try:
                self._cliente = mqtt.Client()
                self._cliente.connect(m["broker"], int(m["porta"]), keepalive=30)
                self._cliente.loop_start()
                log.info("MQTT conectado em %s:%s", m["broker"], m["porta"])
            except Exception as e:  # noqa: BLE001 — sem broker, segue no console
                log.warning("MQTT indisponível (%s) — alertas só no console.", e)
                self._cliente = None

    def _pode_emitir(self, tipo: str) -> bool:
        agora = time.monotonic()
        if agora - self._ultimo.get(tipo, 0.0) < self.COOLDOWN_S:
            return False
        self._ultimo[tipo] = agora
        return True

    def emitir(self, tipo: str, mensagem: str, dados: dict | None = None) -> bool:
        """Emite um alerta, respeitando o cooldown do seu tipo.

        Tipos: microsono | perclos | bocejos | postura | piscadas.

        O HUD usa o retorno para acionar o banner na tela, de modo que banner e
        MQTT compartilham exatamente o mesmo controle de tempo — não existe uma
        segunda janela de cooldown que possa divergir.

        Returns:
            True quando o alerta foi de fato emitido e False quando foi
            suprimido pelo cooldown.
        """
        if not self._pode_emitir(tipo):
            return False
        payload = json.dumps(
            {"tipo": tipo, "mensagem": mensagem, "dados": dados or {}},
            ensure_ascii=False,
        )
        log.warning("ALERTA [%s]: %s", tipo, mensagem)
        if self.som:
            som.tocar("ALERTA")
        if self._cliente is not None:
            try:
                self._cliente.publish(self.topico, payload)
            except Exception as e:  # noqa: BLE001 — MQTT nunca derruba o monitor
                log.warning("Falha ao publicar MQTT: %s", e)
        return True

    def fechar(self) -> None:
        """Encerra o loop MQTT e desconecta do broker, se conectado."""
        if self._cliente is not None:
            self._cliente.loop_stop()
            self._cliente.disconnect()


def _demo() -> int:
    """Roda só este módulo: `uv run src/alertas.py`.

    Lê o bloco "mqtt" do config.json, emite um alerta de cada tipo e, por fim,
    repete um tipo para mostrar o cooldown suprimindo o envio. Para ver as
    mensagens chegando no broker, em outro terminal:
    `mosquitto_sub -h localhost -t fadiga/alertas -v`.

    Returns:
        Código de saída do processo (0 = sucesso).
    """
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    raiz = Path(__file__).resolve().parent.parent
    cfg = json.loads((raiz / "config.json").read_text(encoding="utf-8"))
    log.info(
        "Tópico: %s | broker habilitado: %s",
        cfg["mqtt"]["topico"],
        cfg["mqtt"].get("habilitado"),
    )

    alertas = GerenciadorAlertas(cfg)
    try:
        testes = {
            "microsono": "Olhos fechados por tempo prolongado",
            "perclos": "PERCLOS acima do limiar",
            "bocejos": "Muitos bocejos no último minuto",
            "postura": "Cabeça inclinada fora da postura neutra",
            "piscadas": "Frequência de piscadas anormal",
        }
        for tipo, mensagem in testes.items():
            emitido = alertas.emitir(tipo, f"[teste] {mensagem}", {"teste": True})
            log.info("%-9s -> %s", tipo, "emitido" if emitido else "suprimido")
            time.sleep(0.5)

        # Mesmo tipo de novo dentro do cooldown: deve ser suprimido.
        emitido = alertas.emitir("perclos", "[teste] repetido", {"teste": True})
        log.info(
            "perclos repetido -> %s (esperado: suprimido)",
            "emitido" if emitido else "suprimido",
        )
        time.sleep(0.5)  # dá tempo do loop MQTT despachar antes de desconectar
    finally:
        alertas.fechar()
    return 0


if __name__ == "__main__":
    raise SystemExit(_demo())
