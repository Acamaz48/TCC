# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
r"""som.py — Alarme sonoro de fadiga (contribuição original do TCC).

Toca um alerta audível quando o Índice de Fadiga sobe de nível, para
"despertar" o usuário antes que o estado se agrave: um aviso curto ao
entrar em ALTO (o amarelo chegando perto do vermelho) e um alarme mais
insistente em CRÍTICO. O som roda em uma THREAD separada e nunca bloqueia
o loop de vídeo, preservando o requisito de latência ≤ 50 ms/frame.

Backends, do melhor para o fallback:
  1. winsound.Beep (nativo do Windows, sem dependência);
  2. caractere BEL ('\a') no terminal, que funciona em qualquer sistema.

Tudo configurável na seção "alarme" do config.json.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

log = logging.getLogger("som")

try:  # Windows
    import winsound

    def _beep(freq_hz: int, dur_ms: int) -> None:
        winsound.Beep(int(freq_hz), int(dur_ms))

except ImportError:  # Linux/macOS (Raspberry Pi incluso)

    def _beep(freq_hz: int, dur_ms: int) -> None:  # noqa: ARG001 — BEL não tem freq.
        sys.stdout.write("\a")
        sys.stdout.flush()
        time.sleep(dur_ms / 1000.0)


# padrões: lista de (frequência Hz, duração ms, pausa ms depois)
_PADROES = {
    "ALTO": [(880, 180, 120), (880, 180, 0)],  # bip-bip curto
    "CRITICO": [(1046, 250, 100)] * 3 + [(784, 400, 0)],  # insistente
    "ALERTA": [(660, 150, 0)],  # bip único: alertas pontuais (alertas.py)
}

# Trava ÚNICA do módulo: alarme do índice e bip de alerta não se sobrepõem.
_TOCANDO = threading.Lock()


def tocar(nome: str) -> None:
    """Toca o padrão `nome` em uma thread, sem bloquear quem chamou.

    Se já houver um som tocando, este é descartado (não enfileira nem sobrepõe).
    """
    padrao = _PADROES.get(nome)
    if padrao is None:
        return

    def _executa() -> None:
        if not _TOCANDO.acquire(blocking=False):
            return  # já há um som tocando; não sobrepor
        try:
            for freq, dur, pausa in padrao:
                _beep(freq, dur)
                if pausa:
                    time.sleep(pausa / 1000.0)
        except Exception as e:  # noqa: BLE001 — som nunca derruba o monitor
            log.warning("Falha ao tocar som: %s", e)
        finally:
            _TOCANDO.release()

    threading.Thread(target=_executa, daemon=True, name="alarme-sonoro").start()


class AlarmeSonoro:
    """Dispara o padrão sonoro do nível, com cooldown e sem bloquear o loop."""

    def __init__(self, cfg: dict, *, tocador: Callable[[str], None] = tocar) -> None:
        """Lê a seção "alarme" do config.

        Args:
            cfg: Configuração completa (usa só a seção "alarme").
            tocador: Função que toca um padrão pelo nome. O padrão é `tocar`;
                o autoteste injeta uma função muda para testar só a lógica.
        """
        self._tocador = tocador
        a = cfg.get("alarme", {})
        self.habilitado = bool(a.get("habilitado", True))
        self.nivel_minimo = str(a.get("nivel_minimo", "ALTO")).upper()
        self.cooldown_s = float(a.get("cooldown_segundos", 60))
        self.repetir_em_critico = bool(a.get("repetir_em_critico", True))
        self._ultimo: dict[str, float] = {}
        self._nivel_anterior: str | None = None

    # ------------------------------------------------------------------
    @staticmethod
    def _ordem(nivel: str) -> int:
        return {"BAIXO": 0, "MODERADO": 1, "ALTO": 2, "CRITICO": 3}.get(nivel, -1)

    def reiniciar_cooldown(self) -> None:
        """Esquece os horários dos últimos alarmes (cooldown vencido)."""
        self._ultimo.clear()

    # ------------------------------------------------------------------
    def atualizar(self, nivel: str | None) -> bool:
        """Chamar a cada frame com o nível atual do índice.

        Toca na TRANSIÇÃO para um nível >= nivel_minimo (ex.: MODERADO→ALTO,
        o "amarelo chegando no vermelho") e, se repetir_em_critico, reitera
        o alarme a cada cooldown enquanto o nível CRÍTICO persistir.

        Returns:
            True quando um alarme foi disparado neste frame.
        """
        if not self.habilitado or nivel is None:
            self._nivel_anterior = nivel
            return False

        agora = time.monotonic()
        subiu_de_nivel = self._ordem(nivel) >= self._ordem(
            self.nivel_minimo
        ) and self._ordem(nivel) > self._ordem(self._nivel_anterior or "BAIXO")
        persistiu_critico = (
            self.repetir_em_critico
            and nivel == "CRITICO"
            and (agora - self._ultimo.get("CRITICO", 0.0)) >= self.cooldown_s
        )
        self._nivel_anterior = nivel

        if not (subiu_de_nivel or persistiu_critico):
            return False
        if subiu_de_nivel and (agora - self._ultimo.get(nivel, 0.0)) < self.cooldown_s:
            return False

        self._ultimo[nivel] = agora
        self._tocador(nivel if nivel in _PADROES else "ALTO")
        log.warning("ALARME SONORO: Índice de Fadiga em nível %s.", nivel)
        return True


if __name__ == "__main__":
    # autoteste da LÓGICA (sem tocar som): python src/som.py --autoteste
    a = AlarmeSonoro(
        {"alarme": {"habilitado": True, "cooldown_segundos": 60}},
        tocador=lambda _nome: None,  # silencia
    )
    casos = [
        (a.atualizar("BAIXO"), False, "BAIXO nao toca"),
        (a.atualizar("MODERADO"), False, "MODERADO abaixo do minimo"),
        (a.atualizar("ALTO"), True, "transicao MODERADO->ALTO toca"),
        (a.atualizar("ALTO"), False, "ALTO sustentado nao repete"),
        (a.atualizar("CRITICO"), True, "transicao ALTO->CRITICO toca"),
        (a.atualizar("CRITICO"), False, "CRITICO dentro do cooldown nao repete"),
        (a.atualizar("BAIXO"), False, "voltar a BAIXO nao toca"),
        # oscilar BAIXO->CRITICO logo apos um alarme respeita o cooldown (anti-spam)
        (a.atualizar("CRITICO"), False, "flapping dentro do cooldown nao repete"),
    ]
    a.reiniciar_cooldown()  # simula cooldown vencido
    a.atualizar("BAIXO")
    casos.append((a.atualizar("CRITICO"), True, "apos cooldown, BAIXO->CRITICO toca"))
    falhas = [m for r, esperado, m in casos if r != esperado]
    print("ALARME: 8 casos,", "TODOS OK" if not falhas else f"FALHAS: {falhas}")
