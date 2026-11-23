# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
r"""som.py — Alarme sonoro de fadiga (contribuição original do TCC).

Toca um alerta audível conforme o Índice de Fadiga, para "despertar" o usuário
antes que o estado se agrave:

- ao entrar em ALTO (o amarelo chegando perto do vermelho): um bip-bip curto;
- em CRÍTICO, um alarme ESCALONADO: quanto mais tempo o índice permanece em
  CRÍTICO, mais insistente o som. São quatro degraus, cada um com um som
  próprio e um intervalo de repetição menor que o anterior (ver
  `alarme.escalonamento_segundos` e `alarme.repeticao_segundos`).

O som roda em uma THREAD separada e nunca bloqueia o loop de vídeo,
preservando o requisito de latência ≤ 50 ms/frame.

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

except ImportError:  # Linux/macOS

    def _beep(freq_hz: int, dur_ms: int) -> None:  # noqa: ARG001 — BEL não tem freq.
        sys.stdout.write("\a")
        sys.stdout.flush()
        time.sleep(dur_ms / 1000.0)


# padrões: lista de (frequência Hz, duração ms, pausa ms depois)
_PADROES = {
    "ALTO": [(880, 180, 120), (880, 180, 0)],  # bip-bip curto
    # Degraus do CRÍTICO: cada um é reconhecível de ouvido, sem olhar a tela.
    "CRITICO_1": [(880, 220, 80), (660, 320, 0)],  # dois tons descendo
    "CRITICO_2": [(1046, 160, 90)] * 3,  # três bipes agudos
    "CRITICO_3": [(1318, 90, 50)] * 6,  # rajada rápida
    "CRITICO_4": [(988, 220, 0), (740, 220, 0)] * 4,  # sirene de dois tons
    "ALERTA": [(660, 150, 0)],  # bip único: alertas pontuais (alertas.py)
}

NIVEL_CRITICO = "CRITICO"

# Padrões do config.json, se a seção "alarme" não os trouxer.
ESCALONAMENTO_PADRAO = (0.0, 20.0, 45.0, 90.0)  # s em CRÍTICO para cada degrau
REPETICAO_PADRAO = (30.0, 15.0, 8.0, 4.0)  # intervalo de repetição por degrau
TOLERANCIA_SAIDA_PADRAO = 5.0  # s fora do CRÍTICO sem zerar a contagem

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
    """Dispara o som do nível do índice, escalonando enquanto durar o CRÍTICO."""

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
        self.escalonar = bool(a.get("repetir_em_critico", True))
        self.escalonamento_s = tuple(
            float(v) for v in a.get("escalonamento_segundos", ESCALONAMENTO_PADRAO)
        )
        self.repeticao_s = tuple(
            float(v) for v in a.get("repeticao_segundos", REPETICAO_PADRAO)
        )
        self.tolerancia_saida_s = float(
            a.get("tolerancia_saida_segundos", TOLERANCIA_SAIDA_PADRAO)
        )
        self._ultimo: dict[str, float] = {}
        self._nivel_anterior: str | None = None
        # Estado do escalonamento do CRÍTICO.
        self._critico_desde: float | None = None
        self._fora_desde: float | None = None
        self._degrau_tocado = 0
        self._ultimo_toque = 0.0
        self.degrau = 0  # 0 fora do CRÍTICO; 1..N dentro dele

    # ------------------------------------------------------------------
    @staticmethod
    def _ordem(nivel: str) -> int:
        return {"BAIXO": 0, "MODERADO": 1, "ALTO": 2, NIVEL_CRITICO: 3}.get(nivel, -1)

    def reiniciar_cooldown(self) -> None:
        """Esquece os horários dos últimos alarmes (cooldown vencido)."""
        self._ultimo.clear()

    def segundos_em_critico(self, agora: float | None = None) -> float:
        """Há quanto tempo o índice está em CRÍTICO (0 se não estiver).

        Returns:
            Segundos desde a entrada no CRÍTICO atual.
        """
        if self._critico_desde is None or self.degrau == 0:
            return 0.0
        agora = time.monotonic() if agora is None else agora
        return agora - self._critico_desde

    # ------------------------------------------------------------------
    def atualizar(self, nivel: str | None, agora: float | None = None) -> bool:
        """Chamar a cada frame com o nível atual do índice.

        - Transição para um nível >= `nivel_minimo` abaixo do CRÍTICO (ex.:
          MODERADO→ALTO): toca uma vez, respeitando o cooldown.
        - CRÍTICO: toca o som do degrau ao entrar em cada degrau e o repete no
          intervalo do degrau enquanto o nível persistir. Sair do CRÍTICO por
          menos de `tolerancia_saida_s` não zera a contagem (índice oscilando
          em torno de 75 não reinicia a escalada).

        Returns:
            True quando um som foi disparado neste frame.
        """
        agora = time.monotonic() if agora is None else agora
        if not self.habilitado:
            self._nivel_anterior = nivel
            return False

        em_critico = nivel == NIVEL_CRITICO
        self._acompanhar_critico(agora, em_critico=em_critico)

        if em_critico:
            tocou = self._tocar_critico(agora)
        else:
            tocou = self._tocar_transicao(nivel, agora)
        self._nivel_anterior = nivel
        return tocou

    def _acompanhar_critico(self, agora: float, *, em_critico: bool) -> None:
        """Mantém o cronômetro do CRÍTICO, com tolerância a saídas curtas."""
        if em_critico:
            if self._critico_desde is None:
                self._critico_desde = agora
                self._degrau_tocado = 0
            self._fora_desde = None
            decorrido = agora - self._critico_desde
            self.degrau = sum(
                1 for limite in self.escalonamento_s if decorrido >= limite
            )
            return
        self.degrau = 0
        if self._critico_desde is None:
            return
        if self._fora_desde is None:
            self._fora_desde = agora
        elif agora - self._fora_desde > self.tolerancia_saida_s:
            self._critico_desde = None
            self._fora_desde = None
            self._degrau_tocado = 0

    def _tocar_critico(self, agora: float) -> bool:
        degrau = max(1, self.degrau)
        if degrau > self._degrau_tocado:
            entrada = self._degrau_tocado == 0
            self._degrau_tocado = degrau if self.escalonar else 1
            self._ultimo_toque = agora
            # Entrada no CRÍTICO respeita o cooldown (anti-flapping); a escalada
            # segue contando mesmo quando o primeiro som foi suprimido.
            if entrada:
                if agora - self._ultimo.get(NIVEL_CRITICO, -self.cooldown_s) < (
                    self.cooldown_s
                ):
                    return False
                self._ultimo[NIVEL_CRITICO] = agora
            return self._disparar(degrau, agora)
        if not self.escalonar:
            return False
        intervalo = self.repeticao_s[min(degrau, len(self.repeticao_s)) - 1]
        if agora - self._ultimo_toque >= intervalo:
            self._ultimo_toque = agora
            return self._disparar(degrau, agora)
        return False

    def _tocar_transicao(self, nivel: str | None, agora: float) -> bool:
        if nivel is None:
            return False
        subiu = self._ordem(nivel) >= self._ordem(self.nivel_minimo) and self._ordem(
            nivel
        ) > self._ordem(self._nivel_anterior or "BAIXO")
        if not subiu or agora - self._ultimo.get(nivel, -self.cooldown_s) < (
            self.cooldown_s
        ):
            return False
        self._ultimo[nivel] = agora
        self._tocador(nivel if nivel in _PADROES else "ALTO")
        log.warning("ALARME SONORO: Índice de Fadiga em nível %s.", nivel)
        return True

    def _disparar(self, degrau: int, agora: float) -> bool:
        self._tocador(f"{NIVEL_CRITICO}_{min(degrau, 4)}")
        log.warning(
            "ALARME SONORO: Índice CRÍTICO há %.0f s (degrau %d).",
            self.segundos_em_critico(agora),
            degrau,
        )
        return True


if __name__ == "__main__":
    # autoteste da LÓGICA (sem tocar som): uv run src/som.py
    tocados: list[str] = []
    a = AlarmeSonoro(
        {"alarme": {"habilitado": True, "cooldown_segundos": 60}},
        tocador=tocados.append,
    )
    linha_do_tempo = [
        # (t, nível, toca?, som esperado, descrição)
        (0, "BAIXO", False, None, "BAIXO nao toca"),
        (1, "MODERADO", False, None, "MODERADO abaixo do minimo"),
        (2, "ALTO", True, "ALTO", "transicao MODERADO->ALTO toca"),
        (3, "ALTO", False, None, "ALTO sustentado nao repete"),
        (4, "CRITICO", True, "CRITICO_1", "entrada no CRITICO: degrau 1"),
        (5, "CRITICO", False, None, "degrau 1 nao repete antes de 30 s"),
        (24, "CRITICO", True, "CRITICO_2", "20 s em CRITICO: degrau 2"),
        (30, "CRITICO", False, None, "degrau 2 nao repete antes de 15 s"),
        (39, "CRITICO", True, "CRITICO_2", "degrau 2 repete a cada 15 s"),
        (49, "CRITICO", True, "CRITICO_3", "45 s em CRITICO: degrau 3"),
        (57, "CRITICO", True, "CRITICO_3", "degrau 3 repete a cada 8 s"),
        (94, "CRITICO", True, "CRITICO_4", "90 s em CRITICO: degrau 4 (sirene)"),
        (98, "CRITICO", True, "CRITICO_4", "degrau 4 repete a cada 4 s"),
        (100, "ALTO", False, None, "saida curta do CRITICO nao toca"),
        (101, "CRITICO", False, None, "volta em < 5 s: segue no degrau 4"),
        (102, "CRITICO", True, "CRITICO_4", "...e mantem a repeticao de 4 s"),
        (110, "BAIXO", False, None, "saida do CRITICO"),
        (120, "BAIXO", False, None, "fora por > 5 s: escalada zera"),
        (125, "CRITICO", True, "CRITICO_1", "nova entrada recomeca no degrau 1"),
        (126, "BAIXO", False, None, "saida"),
        (140, "BAIXO", False, None, "escalada zera"),
        (141, "CRITICO", False, None, "reentrada no cooldown de 60 s nao toca"),
        (161, "CRITICO", True, "CRITICO_2", "mas a escalada continua contando"),
    ]
    falhas = []
    for t, nivel, toca, som_esperado, descricao in linha_do_tempo:
        antes = len(tocados)
        tocou = a.atualizar(nivel, agora=float(t))
        som = tocados[-1] if len(tocados) > antes else None
        if tocou != toca or som != som_esperado:
            falhas.append(f"t={t} {descricao}: tocou={tocou} som={som}")
    n = len(linha_do_tempo)
    print(f"ALARME: {n} casos,", "TODOS OK" if not falhas else f"FALHAS: {falhas}")
    raise SystemExit(1 if falhas else 0)
