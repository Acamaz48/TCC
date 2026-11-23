# Copyright (c) 2026 Arthur Camaz Pinto — TCC, Engenharia de Computação (IBMEC).
"""indice.py — Índice de Fadiga composto (0–100) e seus níveis.

Contribuição original deste TCC.

NOTA DE PROCEDÊNCIA: este módulo foi criado nesta iteração porque o Índice de
Fadiga era pressuposto por três outros requisitos (o PERCLOS P80 alimenta o
índice; o desvio de piscada entra como componente com peso; o modo dataset
classifica cada janela de 30 s pelo índice) mas não existia no código. A regra de
três estados que existia antes (`nivel_fadiga`, em hud.py) continua servindo o
semáforo do HUD; este módulo é a versão contínua e ponderada.

COMO FUNCIONA
-------------
Cada componente é normalizado para 0.0–1.0 dividindo a medida pelo seu próprio
limiar de alerta — ou seja, 1.0 significa "este indicador sozinho já está no
ponto de alerta". O índice é a média ponderada dos componentes ativos,
multiplicada por 100:

    indice = 100 × Σ(peso_i × componente_i) / Σ(peso_i)

A normalização pela soma dos pesos ATIVOS é o que permite ligar e desligar
componentes (como o desvio de piscada, que só existe depois de o perfil do
usuário acumular histórico) sem reescrever os demais pesos à mão: eles se
rebalanceiam sozinhos.

Nenhum componente satura o índice sozinho, por escolha de projeto: micro-sono
ativo com peso 0,25 leva o índice a 25 se todo o resto estiver zerado. Isso é
deliberado — o índice mede fadiga acumulada, e o alerta imediato de micro-sono
continua sendo emitido em paralelo pelo GerenciadorAlertas, que não depende
deste cálculo.

Os pesos default NÃO são derivados de dados: são uma hipótese inicial que
prioriza PERCLOS e micro-sono por serem os indicadores mais consolidados na
literatura. Ajustá-los com base na validação experimental (Etapa D) é um
resultado esperado do TCC, não um detalhe de implementação.
"""

from __future__ import annotations

import sys
from dataclasses import replace

from dto import NIVEL_SEM_SINAL, IndiceDTO, MetricasFadigaDTO, PosturaDTO

PESOS_PADRAO = {
    "perclos": 0.35,
    "microsono": 0.25,
    "postura": 0.20,
    "piscadas": 0.10,
    "bocejos": 0.10,
    "desvio_piscada": 0.10,
}

NIVEIS_PADRAO = {"moderado": 25.0, "alto": 50.0, "critico": 75.0}


def _clamp(v: float, minimo: float = 0.0, maximo: float = 1.0) -> float:
    return max(minimo, min(maximo, v))


def componentes(
    m: MetricasFadigaDTO | None,
    p: PosturaDTO,
    lim: dict,
    cfg_indice: dict,
    desvio_piscada_pct: float | None = None,
) -> dict:
    """Calcula cada componente normalizado em 0.0–1.0.

    Returns:
        Apenas os componentes que podem ser avaliados no momento: sem rosto
        detectado, o dicionário vem vazio e o índice não é atualizado (é
        diferente de ser zero — ausência de sinal não é ausência de fadiga).
    """
    if m is None:
        return {}

    comp: dict[str, float] = {}

    # PERCLOS P80 — a métrica contínua, não a versão por limiar.
    alerta_perclos = float(lim["perclos_alerta_pct"])
    if alerta_perclos > 0:
        comp["perclos"] = _clamp(float(m.perclos_p80) / alerta_perclos)

    # Micro-sono: ativo satura; fora do episódio, decai com o nº de episódios
    # recentes, para que a fadiga acumulada não some no instante em que o
    # usuário reabre os olhos.
    max_epis = max(1, int(cfg_indice.get("microsono_episodios_max", 3)))
    if m.microsono:
        comp["microsono"] = 1.0
    else:
        comp["microsono"] = _clamp(int(m.microsono_episodios) / max_epis)

    # Postura: proporção do tempo de alerta já cumprido.
    segundos_alerta = float(lim["postura_segundos_alerta"])
    if p.alerta_postura:
        comp["postura"] = 1.0
    elif segundos_alerta > 0:
        comp["postura"] = _clamp(float(p.segundos_ruim) / segundos_alerta)
    else:
        comp["postura"] = 0.0

    alerta_pisc = float(lim["piscadas_min_alerta"])
    if alerta_pisc > 0:
        comp["piscadas"] = _clamp(float(m.piscadas_por_min) / alerta_pisc)

    # Bocejos: normalizado por uma taxa horária de referência. O contador é
    # cumulativo na sessão, então sem essa normalização o componente cresceria
    # para sempre numa sessão longa.
    max_bocejos = float(cfg_indice.get("bocejos_por_hora_max", 6.0))
    if max_bocejos > 0:
        comp["bocejos"] = _clamp(int(m.bocejos_total) / max_bocejos)

    # Desvio da duração de piscada em relação ao histórico DO PRÓPRIO usuário.
    # Só entra quando o perfil já tem base suficiente.
    if desvio_piscada_pct is not None:
        comp["desvio_piscada"] = _clamp(max(0.0, desvio_piscada_pct) / 100.0)

    return comp


def calcular(
    m: MetricasFadigaDTO | None,
    p: PosturaDTO,
    lim: dict,
    cfg_indice: dict | None = None,
    desvio_piscada_pct: float | None = None,
) -> IndiceDTO:
    """Índice 0–100, nível textual e a contribuição de cada componente.

    Testes de sanidade (`python src/indice.py --autoteste`):
      tudo zerado                      -> indice 0,   nivel BAIXO
      micro-sono ativo e mais nada     -> indice 25,  nivel MODERADO
      PERCLOS no limiar e mais nada    -> indice 35,  nivel MODERADO
      todos os componentes no máximo   -> indice 100, nivel CRITICO
      sem rosto (m=None)               -> indice None, nivel SEM SINAL

    Returns:
        O índice (0–100, ou None sem rosto), o nível, os componentes
        (0.0–1.0) e as contribuições (pontos de cada componente).
    """
    cfg_indice = cfg_indice or {}
    pesos = {**PESOS_PADRAO, **(cfg_indice.get("pesos") or {})}
    niveis = {**NIVEIS_PADRAO, **(cfg_indice.get("niveis") or {})}
    usar_desvio = bool(cfg_indice.get("usar_desvio_piscada", True))

    comp = componentes(
        m, p, lim, cfg_indice, desvio_piscada_pct if usar_desvio else None
    )
    if not comp:
        return IndiceDTO.sem_sinal()

    ativos = {k: float(pesos.get(k, 0.0)) for k in comp}
    total = sum(ativos.values())
    if total <= 0:
        return IndiceDTO(indice=0.0, nivel="BAIXO", componentes=comp)

    contribuicoes = {k: 100.0 * ativos[k] * comp[k] / total for k in comp}
    valor = sum(contribuicoes.values())

    if valor >= float(niveis["critico"]):
        nivel = "CRITICO"
    elif valor >= float(niveis["alto"]):
        nivel = "ALTO"
    elif valor >= float(niveis["moderado"]):
        nivel = "MODERADO"
    else:
        nivel = "BAIXO"

    return IndiceDTO(
        indice=round(valor, 1),
        nivel=nivel,
        componentes={k: round(v, 3) for k, v in comp.items()},
        contribuicoes={k: round(v, 1) for k, v in contribuicoes.items()},
    )


# Cores BGR do nível, para o HUD não precisar reimplementar a associação.
CORES_NIVEL = {
    "BAIXO": (76, 175, 80),
    "MODERADO": (0, 190, 245),
    "ALTO": (0, 140, 255),
    "CRITICO": (60, 60, 220),
    NIVEL_SEM_SINAL: (140, 140, 140),
}


def _autoteste() -> int:
    lim = {
        "perclos_alerta_pct": 15.0,
        "piscadas_min_alerta": 25,
        "postura_segundos_alerta": 10.0,
    }
    cfg = {
        "usar_desvio_piscada": False,
        "bocejos_por_hora_max": 6.0,
        "microsono_episodios_max": 3,
    }
    p_zero = PosturaDTO.sem_rosto()
    m_zero = MetricasFadigaDTO(
        ear=0.3,
        ear_suave=0.3,
        abertura=1.0,
        mar=0.0,
        olho_fechado=False,
        microsono=False,
        microsono_episodios=0,
        piscadas_por_min=0,
        duracao_piscada_s=None,
        perclos_p80=0.0,
        perclos_simples=0.0,
        bocejos_total=0,
        bocejando=False,
    )

    def met(**kw: float) -> MetricasFadigaDTO:
        return replace(m_zero, **kw)

    casos = [
        ("sem rosto", None, p_zero, None, "SEM SINAL"),
        ("tudo zerado", met(), p_zero, 0.0, "BAIXO"),
        ("micro-sono ativo", met(microsono=True), p_zero, 25.0, "MODERADO"),
        ("PERCLOS no limiar", met(perclos_p80=15.0), p_zero, 35.0, "MODERADO"),
        (
            "alerta de postura",
            met(),
            replace(p_zero, alerta_postura=True),
            20.0,
            "BAIXO",
        ),
        ("piscadas no limiar", met(piscadas_por_min=25), p_zero, 10.0, "BAIXO"),
        (
            "tudo no maximo",
            met(
                microsono=True, perclos_p80=99.0, piscadas_por_min=99, bocejos_total=99
            ),
            replace(p_zero, alerta_postura=True),
            100.0,
            "CRITICO",
        ),
    ]

    falhas = 0
    for nome, m, p, esperado, nivel_esp in casos:
        r = calcular(m, p, lim, cfg)
        ok = (r.indice == esperado) and (r.nivel == nivel_esp)
        falhas += 0 if ok else 1
        print(
            f"  [{'ok ' if ok else 'FALHOU'}] {nome:22s} "
            f"esperado={esperado!s:>6s}/{nivel_esp:9s} "
            f"obtido={r.indice!s:>6s}/{r.nivel}"
        )
    print(f"\n{len(casos) - falhas}/{len(casos)} casos passaram.")
    return 1 if falhas else 0


if __name__ == "__main__":
    if "--autoteste" in sys.argv:
        raise SystemExit(_autoteste())
    print(__doc__)
