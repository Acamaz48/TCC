"""
perfil.py — Perfil persistente por usuário.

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
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

log = logging.getLogger("perfil")

# Apelidos viram nome de arquivo: restringimos o alfabeto para evitar tanto
# travessia de diretório quanto nomes inválidos no Windows.
_SEGURO = re.compile(r"[^a-zA-Z0-9_-]+")


def normalizar_usuario(nome: str) -> str:
    limpo = _SEGURO.sub("-", (nome or "").strip()).strip("-").lower()
    return limpo[:40] or "anonimo"


@dataclass
class Perfil:
    """Linha de base pessoal, persistida entre sessões."""
    usuario: str
    ear_base: float | None = None
    ear_limiar: float | None = None
    pitch_neutro: float = 0.0
    roll_neutro: float = 0.0
    piscada_mediana_s: float | None = None
    ultima_calibracao: str | None = None
    sessoes: int = 0

    # -- persistência -------------------------------------------------------
    @staticmethod
    def caminho(usuario: str, diretorio: Path) -> Path:
        return diretorio / f"{normalizar_usuario(usuario)}.json"

    @classmethod
    def carregar(cls, usuario: str, diretorio: Path) -> "Perfil | None":
        caminho = cls.caminho(usuario, diretorio)
        if not caminho.exists():
            return None
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            log.warning("Perfil de '%s' ilegível (%s) — recalibrando do zero.",
                        usuario, e)
            return None
        # Ignora chaves desconhecidas para que um perfil gravado por uma versão
        # mais nova não derrube uma mais antiga.
        campos = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in dados.items() if k in campos})

    def salvar(self, diretorio: Path):
        diretorio.mkdir(parents=True, exist_ok=True)
        caminho = self.caminho(self.usuario, diretorio)
        caminho.write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")
        log.info("Perfil de '%s' salvo em %s.", self.usuario, caminho)

    # -- lógica -------------------------------------------------------------
    @property
    def calibrado(self) -> bool:
        return self.ear_base is not None and self.ear_limiar is not None

    def dias_desde_calibracao(self) -> float | None:
        if not self.ultima_calibracao:
            return None
        try:
            quando = datetime.fromisoformat(self.ultima_calibracao)
        except ValueError:
            return None
        return (datetime.now() - quando).total_seconds() / 86400.0

    def expirado(self, validade_dias: float) -> bool:
        """Perfis velhos são recalibrados: óculos novos, outra mesa, outra luz."""
        dias = self.dias_desde_calibracao()
        return dias is not None and dias > validade_dias

    def atualizar(self, *, ear_base: float, ear_limiar: float,
                  pitch_neutro: float, roll_neutro: float,
                  piscada_mediana_s: float | None, peso_historico: float = 0.7):
        """Mescla uma nova calibração com o histórico por média ponderada.

        Uma recalibração isolada pode ter sido feita sob condições ruins (luz
        baixa, usuário já cansado). Dar peso 0,7 ao histórico faz o perfil
        convergir devagar em vez de saltar para o valor de uma única medição —
        na primeira calibração, sem histórico, o valor novo é adotado inteiro.
        """
        w = float(peso_historico)

        def mesclar(antigo, novo):
            if antigo is None:
                return novo
            if novo is None:
                return antigo
            return w * float(antigo) + (1.0 - w) * float(novo)

        self.ear_base = mesclar(self.ear_base, ear_base)
        self.ear_limiar = mesclar(self.ear_limiar, ear_limiar)
        self.pitch_neutro = float(mesclar(self.pitch_neutro, pitch_neutro))
        self.roll_neutro = float(mesclar(self.roll_neutro, roll_neutro))
        self.piscada_mediana_s = mesclar(self.piscada_mediana_s, piscada_mediana_s)
        self.ultima_calibracao = datetime.now().isoformat(timespec="seconds")
        self.sessoes += 1

    def desvio_piscada_pct(self, duracao_atual_s: float | None) -> float | None:
        """Quanto a piscada atual se afastou da típica DESTE usuário, em %.

        Positivo = piscadas mais longas que o normal da pessoa, que é a direção
        associada à sonolência. Devolve None enquanto não houver linha de base,
        para que o Índice de Fadiga simplesmente não considere o componente em
        vez de considerá-lo zero (ausência de dado não é ausência de fadiga).
        """
        if duracao_atual_s is None or not self.piscada_mediana_s:
            return None
        if self.piscada_mediana_s <= 0:
            return None
        return round(100.0 * (duracao_atual_s - self.piscada_mediana_s)
                     / self.piscada_mediana_s, 1)


def obter_usuario(cfg: dict, argumento: str | None, interativo: bool = True) -> str:
    """Resolve o apelido do usuário: argumento de CLI, prompt ou anônimo."""
    if argumento:
        return normalizar_usuario(argumento)
    if not cfg.get("perfil", {}).get("habilitado", True):
        return "anonimo"
    if not interativo:
        return "anonimo"
    try:
        resp = input("Apelido para o perfil (Enter = anonimo): ").strip()
    except (EOFError, KeyboardInterrupt):
        return "anonimo"
    return normalizar_usuario(resp)
