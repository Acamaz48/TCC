"""
alertas.py — Publicação de alertas de pausa via MQTT.

Adaptado de: mariaclaudiafreitas/Projeto-Reconhecimento-do-comportamento-humano
(branch arthur, mosquitto.py / nova.py). Tornado opcional e tolerante a falhas:
sem broker, o sistema segue funcionando e apenas loga no console.
"""

from __future__ import annotations
import json
import logging
import time

log = logging.getLogger("alertas")


class GerenciadorAlertas:
    COOLDOWN_S = 120  # evita spam do mesmo alerta

    def __init__(self, cfg: dict):
        m = cfg["mqtt"]
        self.topico = m["topico"]
        self._ultimo: dict[str, float] = {}
        self._cliente = None
        if m.get("habilitado"):
            try:
                import paho.mqtt.client as mqtt
                self._cliente = mqtt.Client()
                self._cliente.connect(m["broker"], int(m["porta"]), keepalive=30)
                self._cliente.loop_start()
                log.info("MQTT conectado em %s:%s", m["broker"], m["porta"])
            except Exception as e:  # noqa: BLE001
                log.warning("MQTT indisponível (%s) — alertas só no console.", e)
                self._cliente = None

    def _pode_emitir(self, tipo: str) -> bool:
        agora = time.monotonic()
        if agora - self._ultimo.get(tipo, 0.0) < self.COOLDOWN_S:
            return False
        self._ultimo[tipo] = agora
        return True

    def emitir(self, tipo: str, mensagem: str, dados: dict | None = None) -> bool:
        """tipos: microsono | perclos | bocejos | postura | piscadas

        Devolve True quando o alerta foi de fato emitido e False quando foi
        suprimido pelo cooldown. O HUD usa esse retorno para acionar o banner na
        tela, de modo que banner e MQTT compartilham exatamente o mesmo controle
        de tempo — não existe uma segunda janela de cooldown que possa divergir.
        """
        if not self._pode_emitir(tipo):
            return False
        payload = json.dumps(
            {"tipo": tipo, "mensagem": mensagem, "dados": dados or {}},
            ensure_ascii=False,
        )
        log.warning("ALERTA [%s]: %s", tipo, mensagem)
        if self._cliente is not None:
            try:
                self._cliente.publish(self.topico, payload)
            except Exception as e:  # noqa: BLE001
                log.warning("Falha ao publicar MQTT: %s", e)
        return True

    def fechar(self):
        if self._cliente is not None:
            self._cliente.loop_stop()
            self._cliente.disconnect()
