# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""armazenamento.py — Telemetria de fadiga → MySQL (opcional) com fallback CSV.

Adaptado de: mariaclaudiafreitas/.../connector.py + emocao.sql (branch arthur),
redesenhado para índices de fadiga (nunca frames/vídeo — privacy by design).
Credencial via variável de ambiente (nunca hardcoded).
"""

from __future__ import annotations

import csv
import logging
import os
from datetime import datetime
from pathlib import Path

import mysql.connector

from dto import IndiceDTO, MetricasFadigaDTO, PosturaDTO
from parsers import ANONIMO

log = logging.getLogger("armazenamento")

# Versão do formato da telemetria. Incrementar SEMPRE que CAMPOS mudar.
#   1 — formato original
#   2 — + brilho_medio
#   3 — + perclos_p80, indice_fadiga, indice_nivel, qualidade_media,
#       pct_frames_descartados, desvio_piscada_pct, usuario, schema_versao
SCHEMA_VERSAO = 3

# Colunas NOVAS entram sempre no FIM da lista: um leitor que espera o formato
# antigo continua achando as colunas dele nas mesmas posições, e o
# src/avaliacao/relatorio.py consegue ler CSVs de qualquer versão.
CAMPOS = [
    "timestamp",
    "sessao_id",
    "ear",
    "mar",
    "perclos_pct",
    "piscadas_por_min",
    "bocejos_total",
    "microsono",
    "pitch",
    "roll",
    "latencia_ms",
    "brilho_medio",
    "perclos_p80",
    "indice_fadiga",
    "indice_nivel",
    "qualidade_media",
    "pct_frames_descartados",
    "desvio_piscada_pct",
    "usuario",
    "schema_versao",
]


class Telemetria:
    """Grava amostras de telemetria no CSV e, se habilitado, no MySQL."""

    def __init__(self, cfg: dict, sessao_id: str, usuario: str = ANONIMO) -> None:
        """Conecta ao MySQL (se habilitado) e prepara o CSV de fallback.

        Args:
            cfg: Configuração completa (usa as seções "banco" e "telemetria").
            sessao_id: Identificador da sessão gravado em cada amostra.
            usuario: Apelido normalizado do usuário (ou ANONIMO).
        """
        self.sessao_id = sessao_id
        self.usuario = usuario
        self._conn = None
        b = cfg["banco"]
        if b.get("habilitado"):
            try:
                self._conn = mysql.connector.connect(
                    host=b["host"],
                    port=int(b["porta"]),
                    user=b["usuario"],
                    password=os.environ.get(b["senha_env"], ""),
                    database=b["database"],
                )
                log.info("MySQL conectado (%s).", b["database"])
            except Exception as e:  # noqa: BLE001 — sem banco, segue no CSV
                log.warning("MySQL indisponível (%s) — usando CSV.", e)
                self._conn = None

        self._csv_path = Path(cfg["telemetria"]["csv_fallback"])
        self._preparar_csv()

    def _preparar_csv(self) -> None:
        """Cria o CSV, ou arquiva o antigo se o cabeçalho mudou.

        O arquivo é append-only entre sessões. Quando a lista de CAMPOS muda (foi
        o caso da inclusão de 'brilho_medio'), continuar acrescentando linhas
        largas a um arquivo de cabeçalho estreito produziria um CSV corrompido,
        que só apareceria como erro semanas depois, na hora de analisar os dados.
        Preferimos arquivar o antigo com sufixo e começar um novo — nenhum dado
        coletado é perdido.
        """
        if not self._csv_path.exists():
            with Path(self._csv_path).open("w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(CAMPOS)
            return

        with Path(self._csv_path).open(newline="", encoding="utf-8") as f:
            cabecalho = next(csv.reader(f), [])
        if cabecalho == CAMPOS:
            return

        carimbo = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
        antigo = self._csv_path.with_name(
            f"{self._csv_path.stem}_formato-antigo-{carimbo}{self._csv_path.suffix}"
        )
        self._csv_path.rename(antigo)
        log.warning(
            "Cabeçalho do CSV mudou. Arquivo anterior preservado em %s.", antigo.name
        )
        with Path(self._csv_path).open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow(CAMPOS)

    def registrar(  # noqa: PLR0913 — um parâmetro por coluna, opcionais keyword-only
        self,
        m: MetricasFadigaDTO,
        p: PosturaDTO,
        latencia_ms: float,
        *,
        brilho_medio: float | None = None,
        indice: IndiceDTO | None = None,
        qualidade_media: float | None = None,
        pct_frames_descartados: float | None = None,
        desvio_piscada_pct: float | None = None,
        timestamp: str | None = None,
    ) -> None:
        """Grava uma amostra no MySQL (se ativo) e sempre no CSV.

        `timestamp` só é passado no modo dataset, onde o tempo vem do vídeo e
        não do relógio de parede.
        """
        indice = indice or IndiceDTO.sem_sinal()
        # Hora local ingênua: é o formato histórico da coluna, lido pelos
        # relatórios e dashboards.
        agora = datetime.now()  # noqa: DTZ005 — formato local histórico do CSV
        linha = {
            "timestamp": timestamp or agora.isoformat(timespec="seconds"),
            "sessao_id": self.sessao_id,
            "ear": m.ear,
            "mar": m.mar,
            "perclos_pct": m.perclos_pct,
            "piscadas_por_min": m.piscadas_por_min,
            "bocejos_total": m.bocejos_total,
            "microsono": int(m.microsono),
            "pitch": p.pitch,
            "roll": p.roll,
            "latencia_ms": round(latencia_ms, 1),
            "brilho_medio": None if brilho_medio is None else round(brilho_medio, 1),
            "perclos_p80": m.perclos_p80,
            "indice_fadiga": indice.indice,
            "indice_nivel": indice.nivel,
            "qualidade_media": (
                None if qualidade_media is None else round(qualidade_media, 3)
            ),
            "pct_frames_descartados": (
                None
                if pct_frames_descartados is None
                else round(pct_frames_descartados, 1)
            ),
            "desvio_piscada_pct": desvio_piscada_pct,
            "usuario": self.usuario,
            "schema_versao": SCHEMA_VERSAO,
        }
        if self._conn is not None:
            try:
                cur = self._conn.cursor()
                cur.execute(
                    """INSERT INTO telemetria_fadiga
                       (sessao_id, ear, mar, perclos_pct, piscadas_por_min,
                        bocejos_total, microsono, pitch, roll, latencia_ms,
                        brilho_medio, perclos_p80, indice_fadiga, indice_nivel,
                        qualidade_media, pct_frames_descartados,
                        desvio_piscada_pct, usuario, schema_versao)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                               %s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        linha["sessao_id"],
                        linha["ear"],
                        linha["mar"],
                        linha["perclos_pct"],
                        linha["piscadas_por_min"],
                        linha["bocejos_total"],
                        linha["microsono"],
                        linha["pitch"],
                        linha["roll"],
                        linha["latencia_ms"],
                        linha["brilho_medio"],
                        linha["perclos_p80"],
                        linha["indice_fadiga"],
                        linha["indice_nivel"],
                        linha["qualidade_media"],
                        linha["pct_frames_descartados"],
                        linha["desvio_piscada_pct"],
                        linha["usuario"],
                        linha["schema_versao"],
                    ),
                )
                self._conn.commit()
                cur.close()
                # SEM return: o CSV é gravado SEMPRE, mesmo com o MySQL ativo.
                # Redundância deliberada: o banco serve às consultas analíticas
                # e o CSV alimenta dashboard.py / página web e funciona como
                # cópia de segurança dos dados de pesquisa.
            except Exception as e:  # noqa: BLE001 — falha do banco cai para o CSV
                log.warning("Falha MySQL (%s) — caindo para CSV.", e)
                self._conn = None
        with Path(self._csv_path).open("a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([linha[c] for c in CAMPOS])

    def fechar(self) -> None:
        """Fecha a conexão com o MySQL, se aberta."""
        if self._conn is not None:
            self._conn.close()
