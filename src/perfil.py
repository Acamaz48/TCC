# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""perfil.py — Perfil persistente por usuário.

Contribuição original deste TCC.

POR QUE EXISTE
--------------
Duas razões, uma prática e uma metodológica.

Prática: a calibração de 10 s no início de cada sessão é atrito puro para quem
usa o sistema todo dia, e nas sessões experimentais de 2 h ela consome tempo do
protocolo. Se a pessoa é a mesma, a abertura ocular de referência dela também é.

Metodológica, e mais importante: fadiga é um DESVIO do estado normal da pessoa,
não um valor absoluto. Uma piscada de 180 ms pode ser perfeitamente normal para
um voluntário e já um sinal de sonolência para outro. Guardar a duração típica de
piscada de cada usuário permite calcular `desvio_piscada_pct` — quanto a piscada
atual se afastou da própria linha de base — que entra como componente do Índice
de Fadiga. Sem histórico, essa comparação é impossível.

PRIVACIDADE (LGPD)
------------------
O perfil guarda APENAS um apelido escolhido pelo usuário e números derivados:
abertura ocular de referência, limiar, ângulos de postura neutra e duração
mediana de piscada. Nenhum dado pessoal, nenhuma imagem, nenhum identificador
que permita reconhecer a pessoa fora deste sistema. O diretório `perfis/` está
no .gitignore e apagar o arquivo remove completamente o histórico do usuário.

CAMADAS
-------
- `PerfilDTO` (src/dto/perfil_dto.py): objeto de transferência de dados. Só
  carrega os campos e sabe converter-se de/para dict (o formato do JSON em
  disco). Não tem regra de negócio nem faz I/O.
- `PerfilService` (este arquivo): regras sobre o perfil (calibração válida,
  expiração, mescla de calibrações, consentimento, desvio de piscada) e
  persistência em disco.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import TYPE_CHECKING

from dto import PerfilDTO
from parsers import ANONIMO, normalizar_usuario

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

log = logging.getLogger("perfil")


class PerfilService:
    """Regras de negócio e persistência dos perfis de um diretório."""

    def __init__(self, diretorio: Path, peso_historico: float = 0.7) -> None:
        self.diretorio = diretorio
        self.peso_historico = float(peso_historico)

    # -- persistência -------------------------------------------------------
    def listar_usuarios(self) -> list[str]:
        """Apelidos que já têm perfil salvo, em ordem alfabética.

        "anonimo" fica de fora: a interface já tem um botão próprio para ele.

        Returns:
            Lista de apelidos (vazia se o diretório não existir).
        """
        if not self.diretorio.is_dir():
            return []
        return sorted(
            p.stem for p in self.diretorio.glob("*.json") if p.stem != ANONIMO
        )

    def caminho(self, usuario: str) -> Path:
        """Arquivo JSON do perfil de `usuario`.

        Returns:
            Caminho do arquivo dentro do diretório de perfis.
        """
        return self.diretorio / f"{normalizar_usuario(usuario)}.json"

    def carregar(self, usuario: str) -> PerfilDTO | None:
        """Lê o perfil do disco.

        Returns:
            O perfil, ou None se não existir ou estiver ilegível.
        """
        caminho = self.caminho(usuario)
        if not caminho.exists():
            return None
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            log.warning(
                "Perfil de '%s' ilegível (%s) — recalibrando do zero.", usuario, e
            )
            return None
        return PerfilDTO.de_dict(dados)

    def salvar(self, perfil: PerfilDTO) -> None:
        """Grava o perfil em disco, criando o diretório se preciso."""
        self.diretorio.mkdir(parents=True, exist_ok=True)
        caminho = self.caminho(perfil.usuario)
        caminho.write_text(
            json.dumps(perfil.para_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        log.info("Perfil de '%s' salvo em %s.", perfil.usuario, caminho)

    # -- regras -------------------------------------------------------------
    @staticmethod
    def calibrado(perfil: PerfilDTO) -> bool:
        """Indica se o perfil já tem base e limiar de EAR.

        Returns:
            True se ambos estão definidos.
        """
        return perfil.ear_base is not None and perfil.ear_limiar is not None

    @staticmethod
    def dias_desde_calibracao(perfil: PerfilDTO) -> float | None:
        """Dias desde a última calibração.

        Returns:
            Dias decorridos, ou None se nunca calibrado ou data inválida.
        """
        if not perfil.ultima_calibracao:
            return None
        try:
            quando = datetime.fromisoformat(perfil.ultima_calibracao)
        except ValueError:
            return None
        if quando.tzinfo is None:
            # Perfis antigos gravaram hora local sem fuso: assume o fuso local,
            # para não subtrair datetime ingênuo de consciente (TypeError).
            quando = quando.astimezone()
        agora = datetime.now().astimezone()
        return (agora - quando).total_seconds() / 86400.0

    def expirado(self, perfil: PerfilDTO, validade_dias: float) -> bool:
        """Perfis velhos são recalibrados: óculos novos, outra mesa, outra luz.

        Returns:
            True se a última calibração passou de `validade_dias`.
        """
        dias = self.dias_desde_calibracao(perfil)
        return dias is not None and dias > validade_dias

    @staticmethod
    def invalidar_calibracao(perfil: PerfilDTO) -> None:
        """Descarta base e limiar de EAR, forçando uma nova calibração."""
        perfil.ear_base = perfil.ear_limiar = None

    @staticmethod
    def registrar_consentimento(
        perfil: PerfilDTO, *, decisao: bool, quando: str
    ) -> None:
        """Registra a decisão LGPD de exibição da imagem."""
        perfil.consentimento_imagem = decisao
        perfil.consentimento_em = quando

    def atualizar(
        self,
        perfil: PerfilDTO,
        *,
        ear_base: float,
        ear_limiar: float,
        pitch_neutro: float,
        roll_neutro: float,
        piscada_mediana_s: float | None,
    ) -> None:
        """Mescla uma nova calibração com o histórico por média ponderada.

        Uma recalibração isolada pode ter sido feita sob condições ruins (luz
        baixa, usuário já cansado). Dar peso 0,7 ao histórico faz o perfil
        convergir devagar em vez de saltar para o valor de uma única medição —
        na primeira calibração, sem histórico, o valor novo é adotado inteiro.
        """
        w = self.peso_historico

        def mesclar(antigo: float | None, novo: float | None) -> float | None:
            if antigo is None:
                return novo
            if novo is None:
                return antigo
            return w * float(antigo) + (1.0 - w) * float(novo)

        perfil.ear_base = mesclar(perfil.ear_base, ear_base)
        perfil.ear_limiar = mesclar(perfil.ear_limiar, ear_limiar)
        perfil.pitch_neutro = float(mesclar(perfil.pitch_neutro, pitch_neutro))
        perfil.roll_neutro = float(mesclar(perfil.roll_neutro, roll_neutro))
        perfil.piscada_mediana_s = mesclar(perfil.piscada_mediana_s, piscada_mediana_s)
        perfil.ultima_calibracao = (
            datetime.now().astimezone().isoformat(timespec="seconds")
        )
        perfil.sessoes += 1

    @staticmethod
    def desvio_piscada_pct(
        perfil: PerfilDTO, duracao_atual_s: float | None
    ) -> float | None:
        """Quanto a piscada atual se afastou da típica DESTE usuário, em %.

        Positivo = piscadas mais longas que o normal da pessoa, que é a direção
        associada à sonolência. Devolve None enquanto não houver linha de base,
        para que o Índice de Fadiga simplesmente não considere o componente em
        vez de considerá-lo zero (ausência de dado não é ausência de fadiga).

        Returns:
            Desvio percentual com uma casa decimal, ou None sem linha de base.
        """
        base = perfil.piscada_mediana_s
        if duracao_atual_s is None or not base or base <= 0:
            return None
        return round(100.0 * (duracao_atual_s - base) / base, 1)


def obter_usuario(
    cfg: dict,
    argumento: str | None,
    perguntar: Callable[[], str | None] | None = None,
) -> str:
    """Resolve o apelido do usuário: argumento de CLI, pergunta ou anônimo.

    Args:
        cfg: configuração (respeita "perfil": {"habilitado": false}).
        argumento: apelido vindo da linha de comando, se houver.
        perguntar: função da camada de interface que pergunta o apelido
            (devolve None se a pessoa desistir). Sem ela, usa "anonimo".

    Returns:
        Apelido normalizado.
    """
    if argumento:
        return normalizar_usuario(argumento)
    if not cfg.get("perfil", {}).get("habilitado", True) or perguntar is None:
        return ANONIMO
    return normalizar_usuario(perguntar())
