"""
dashboard.py — Painel interativo (estilo BI) de uma ou mais sessões de telemetria.

Contribuição original deste TCC. Complementa o relatorio.py: enquanto aquele gera
PNGs estáticos para colar na monografia, este gera uma PÁGINA HTML AUTOCONTIDA,
com filtro por sessão, indicadores de topo e gráficos com leitura ao passar o
mouse — o formato adequado para explorar os dados e para demonstrar o sistema.

O arquivo gerado não depende de nada externo: sem CDN, sem servidor, sem
biblioteca de gráficos. Os SVGs são desenhados por JavaScript embutido a partir
dos dados, também embutidos. Abre com duplo clique em qualquer navegador e pode
ser enviado por e-mail para o orientador.

100% OFFLINE: nada aqui é importado por src/main.py, então não pesa no orçamento
de 50 ms/frame nem vai para o Raspberry Pi.

Uso:
    python src/avaliacao/dashboard.py telemetria_fadiga.csv
    python src/avaliacao/dashboard.py telemetria_fadiga.csv --saida docs/resultados/painel.html
    python src/avaliacao/dashboard.py docs/datasets/telemetria_video.csv --titulo "UTA-RLDD 01"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parent.parent.parent

for _f in (sys.stdout, sys.stderr):
    try:
        _f.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


# ---------------------------------------------------------------------------
# Preparação dos dados
# ---------------------------------------------------------------------------
def carregar(caminho: Path) -> pd.DataFrame:
    df = pd.read_csv(caminho)
    if df.empty:
        raise SystemExit(f"{caminho} não contém amostras.")
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    if "sessao_id" not in df.columns:
        df["sessao_id"] = "unica"
    df["sessao_id"] = df["sessao_id"].astype(str)
    return df


def _num(v):
    """Converte para float aceitando ausência — o JSON leva null, e o gráfico
    abre um vão na linha em vez de fingir um valor que não foi medido."""
    if v is None or (isinstance(v, float) and pd.isna(v)) or pd.isna(v):
        return None
    try:
        return round(float(v), 4)
    except (TypeError, ValueError):
        return None


def _episodios(serie: pd.Series) -> int:
    v = serie.fillna(0).astype(int)
    return int(((v == 1) & (v.shift(fill_value=0) == 0)).sum())


def montar_sessao(df: pd.DataFrame, sid: str, cfg: dict) -> dict:
    s = df[df["sessao_id"] == sid].copy()
    if "timestamp" in s.columns and s["timestamp"].notna().any():
        s = s.sort_values("timestamp")
        t0 = s["timestamp"].iloc[0]
        minutos = ((s["timestamp"] - t0).dt.total_seconds() / 60.0).round(3).tolist()
        inicio = str(t0)
    else:
        minutos = list(range(len(s)))
        inicio = "—"

    col = lambda c: [_num(v) for v in s[c]] if c in s.columns else []  # noqa: E731
    tem = lambda c: c in s.columns and s[c].notna().any()              # noqa: E731

    intervalo = float(cfg.get("telemetria", {}).get("intervalo_registro_segundos", 5))
    lim = cfg.get("limiares", {})
    niveis = cfg.get("indice", {}).get("niveis", {})

    idx = s["indice_fadiga"].dropna() if tem("indice_fadiga") else pd.Series(dtype=float)
    lat = s["latencia_ms"].dropna() if tem("latencia_ms") else pd.Series(dtype=float)
    n_micro = _episodios(s["microsono"]) if "microsono" in s.columns else 0
    amostras_micro = int(s["microsono"].fillna(0).astype(int).sum()) if "microsono" in s.columns else 0

    alto = float(niveis.get("alto", 50.0))
    pct_alto = float((idx >= alto).mean() * 100) if len(idx) else None

    kpis = {
        "indice_medio": round(float(idx.mean()), 1) if len(idx) else None,
        "indice_max": round(float(idx.max()), 1) if len(idx) else None,
        "pct_tempo_alto": round(pct_alto, 1) if pct_alto is not None else None,
        "microsono_episodios": n_micro,
        "microsono_segundos": round(amostras_micro * intervalo),
        "bocejos": int(s["bocejos_total"].max()) if tem("bocejos_total") else 0,
        "perclos_p80_medio": round(float(s["perclos_p80"].mean()), 1) if tem("perclos_p80") else None,
        "perclos_p80_max": round(float(s["perclos_p80"].max()), 1) if tem("perclos_p80") else None,
        "piscadas_media": round(float(s["piscadas_por_min"].mean()), 1) if tem("piscadas_por_min") else None,
        "latencia_media": round(float(lat.mean()), 1) if len(lat) else None,
        "latencia_p95": round(float(lat.quantile(0.95)), 1) if len(lat) else None,
        "latencia_max": round(float(lat.max()), 1) if len(lat) else None,
        "pct_dentro_limiar": round(float((lat <= float(lim.get("latencia_max_ms", 50))).mean() * 100), 1) if len(lat) else None,
        "qualidade_media": round(float(s["qualidade_media"].mean()), 2) if tem("qualidade_media") else None,
        "pct_descartado": round(float(s["pct_frames_descartados"].mean()), 1) if tem("pct_frames_descartados") else None,
        "brilho_medio": round(float(s["brilho_medio"].mean()), 0) if tem("brilho_medio") else None,
        "amostras": len(s),
        "duracao_min": round(minutos[-1], 1) if minutos else 0,
        "inicio": inicio,
        "usuario": str(s["usuario"].iloc[0]) if tem("usuario") else None,
        "schema": int(s["schema_versao"].iloc[0]) if tem("schema_versao") else 1,
    }

    return {
        "id": sid,
        "minutos": minutos,
        "series": {
            "indice": col("indice_fadiga"),
            "ear": col("ear"),
            "perclos_p80": col("perclos_p80"),
            "perclos_simples": col("perclos_pct"),
            "piscadas": col("piscadas_por_min"),
            "pitch": col("pitch"),
            "roll": col("roll"),
            "qualidade": col("qualidade_media"),
            "latencia": col("latencia_ms"),
            "microsono": [int(v) if v is not None else 0 for v in col("microsono")],
        },
        "kpis": kpis,
    }


# ---------------------------------------------------------------------------
# Página
# ---------------------------------------------------------------------------
CSS = """
:root{
  color-scheme: light;
  /* Neutros com viés frio: a página é um painel de instrumentação, não papel. */
  --plano:#eef1f4; --carta:#ffffff; --carta-2:#f7f9fb;
  --tinta:#0d1319; --tinta-2:#48545f; --tinta-3:#7d8994;
  --fio:#dde3e9; --fio-forte:#c6cfd8;
  --acento:#2a78d6;
  --bom:#0ca30c; --atencao:#fab219; --serio:#ec835a; --critico:#d03b3b;
  --s1:#2a78d6; --s2:#eb6834; --s3:#1baf7a;
  --sombra:0 1px 2px rgba(13,19,25,.05), 0 8px 24px -12px rgba(13,19,25,.18);
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    color-scheme: dark;
    --plano:#0b0f13; --carta:#141a20; --carta-2:#1a2027;
    --tinta:#eef3f7; --tinta-2:#a3b0bc; --tinta-3:#75818d;
    --fio:#232b33; --fio-forte:#323c46;
    --acento:#3987e5;
    --bom:#0ca30c; --atencao:#fab219; --serio:#ec835a; --critico:#e05a5a;
    --s1:#3987e5; --s2:#d95926; --s3:#199e70;
    --sombra:0 1px 2px rgba(0,0,0,.4), 0 8px 24px -12px rgba(0,0,0,.6);
  }
}
:root[data-theme="dark"]{
  color-scheme: dark;
  --plano:#0b0f13; --carta:#141a20; --carta-2:#1a2027;
  --tinta:#eef3f7; --tinta-2:#a3b0bc; --tinta-3:#75818d;
  --fio:#232b33; --fio-forte:#323c46;
  --acento:#3987e5;
  --bom:#0ca30c; --atencao:#fab219; --serio:#ec835a; --critico:#e05a5a;
  --s1:#3987e5; --s2:#d95926; --s3:#199e70;
  --sombra:0 1px 2px rgba(0,0,0,.4), 0 8px 24px -12px rgba(0,0,0,.6);
}

*{box-sizing:border-box}
body{
  margin:0; background:var(--plano); color:var(--tinta);
  font-family:"IBM Plex Sans","Segoe UI",system-ui,sans-serif;
  font-size:15px; line-height:1.55; -webkit-font-smoothing:antialiased;
}
.env{max-width:1180px; margin:0 auto; padding:28px 20px 72px;
     display:flex; flex-direction:column; gap:22px}

h1,h2,h3{font-family:"IBM Plex Sans Condensed","IBM Plex Sans",sans-serif;
         margin:0; text-wrap:balance; font-weight:600}
h1{font-size:29px; letter-spacing:-.015em}
h2{font-size:13px; text-transform:uppercase; letter-spacing:.09em; color:var(--tinta-2)}
.mono{font-family:"IBM Plex Mono",ui-monospace,monospace; font-variant-numeric:tabular-nums}

/* ---- cabeçalho ---- */
.topo{display:flex; flex-wrap:wrap; gap:18px; align-items:flex-end;
      justify-content:space-between; border-bottom:1px solid var(--fio);
      padding-bottom:18px}
.topo p{margin:4px 0 0; color:var(--tinta-2); font-size:13.5px; max-width:58ch}
.controles{display:flex; gap:10px; align-items:center; flex-wrap:wrap}
label{font-size:11px; text-transform:uppercase; letter-spacing:.08em;
      color:var(--tinta-3); display:block; margin-bottom:5px}
select{
  font:inherit; font-family:"IBM Plex Mono",monospace; font-size:13px;
  background:var(--carta); color:var(--tinta); border:1px solid var(--fio-forte);
  border-radius:6px; padding:7px 11px; min-width:210px;
}
select:focus-visible{outline:2px solid var(--acento); outline-offset:2px}

/* ---- barra de identificação da sessão ---- */
.faixa{display:flex; flex-wrap:wrap; gap:0; background:var(--carta);
       border:1px solid var(--fio); border-radius:10px; overflow:hidden}
.faixa div{padding:11px 16px; border-right:1px solid var(--fio); flex:1 1 auto}
.faixa div:last-child{border-right:none}
.faixa dt{font-size:10.5px; text-transform:uppercase; letter-spacing:.08em;
          color:var(--tinta-3); margin:0}
.faixa dd{margin:2px 0 0; font-size:14px; font-family:"IBM Plex Mono",monospace}

/* ---- KPIs ---- */
.kpis{display:grid; gap:14px;
      grid-template-columns:repeat(auto-fit,minmax(178px,1fr))}
.kpi{background:var(--carta); border:1px solid var(--fio); border-radius:10px;
     padding:15px 16px 14px; box-shadow:var(--sombra); position:relative;
     overflow:hidden; display:flex; flex-direction:column; gap:3px}
/* A faixa de severidade codifica o estado na FORMA, não só na cor. */
.kpi::before{content:""; position:absolute; inset:0 auto 0 0; width:3px;
             background:var(--fio-forte)}
.kpi[data-sev="bom"]::before{background:var(--bom)}
.kpi[data-sev="atencao"]::before{background:var(--atencao)}
.kpi[data-sev="serio"]::before{background:var(--serio)}
.kpi[data-sev="critico"]::before{background:var(--critico)}
.kpi .rot{font-size:11px; text-transform:uppercase; letter-spacing:.07em;
          color:var(--tinta-3)}
.kpi .val{font-family:"IBM Plex Sans",sans-serif; font-size:31px; font-weight:600;
          line-height:1.1; letter-spacing:-.02em}
.kpi .val .un{font-size:15px; font-weight:400; color:var(--tinta-2); margin-left:2px}
.kpi .sub{font-size:12px; color:var(--tinta-2)}
.kpi.destaque{grid-column:span 2}
@media(max-width:560px){.kpi.destaque{grid-column:span 1}}

.pill{display:inline-flex; align-items:center; gap:5px; align-self:flex-start;
      font-size:11px; font-weight:600; letter-spacing:.05em; text-transform:uppercase;
      padding:2px 8px; border-radius:999px; border:1px solid currentColor;
      margin-top:2px}
.pill::before{content:""; width:6px; height:6px; border-radius:50%;
              background:currentColor}
.pill[data-sev="bom"]{color:var(--bom)}
.pill[data-sev="atencao"]{color:#8a6100}
.pill[data-sev="serio"]{color:#a34a20}
.pill[data-sev="critico"]{color:var(--critico)}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]) .pill[data-sev="atencao"]{color:var(--atencao)}
  :root:not([data-theme="light"]) .pill[data-sev="serio"]{color:var(--serio)}
}
:root[data-theme="dark"] .pill[data-sev="atencao"]{color:var(--atencao)}
:root[data-theme="dark"] .pill[data-sev="serio"]{color:var(--serio)}

/* ---- cartões de gráfico ---- */
.grade{display:grid; gap:16px; grid-template-columns:repeat(auto-fit,minmax(330px,1fr))}
.carta{background:var(--carta); border:1px solid var(--fio); border-radius:10px;
       padding:16px 18px 12px; box-shadow:var(--sombra);
       display:flex; flex-direction:column; gap:10px}
.carta.larga{grid-column:1/-1}
.cab{display:flex; justify-content:space-between; align-items:baseline; gap:12px;
     flex-wrap:wrap}
.cab p{margin:0; font-size:12.5px; color:var(--tinta-3); flex:1 1 100%}
.legenda{display:flex; gap:14px; flex-wrap:wrap; font-size:12px; color:var(--tinta-2)}
.legenda span{display:inline-flex; align-items:center; gap:6px}
.legenda i{width:13px; height:3px; border-radius:2px; display:inline-block}
.tela{position:relative}
svg{display:block; width:100%; height:auto; overflow:visible}
.vazio{color:var(--tinta-3); font-size:13px; padding:26px 0; text-align:center}

.dica{position:absolute; pointer-events:none; opacity:0; transition:opacity .1s;
      background:var(--tinta); color:var(--carta); border-radius:6px;
      padding:7px 10px; font-size:12px; font-family:"IBM Plex Mono",monospace;
      white-space:nowrap; z-index:5; transform:translate(-50%,-118%);
      box-shadow:0 4px 14px rgba(0,0,0,.25)}
.dica.on{opacity:1}

/* ---- tabela ---- */
.rolagem{overflow-x:auto; border:1px solid var(--fio); border-radius:10px;
         background:var(--carta)}
table{border-collapse:collapse; width:100%; font-size:12.5px;
      font-family:"IBM Plex Mono",monospace; font-variant-numeric:tabular-nums}
th,td{padding:7px 12px; text-align:right; white-space:nowrap;
      border-bottom:1px solid var(--fio)}
th{position:sticky; top:0; background:var(--carta-2); color:var(--tinta-2);
   font-weight:600; font-size:11px; text-transform:uppercase; letter-spacing:.05em}
td:first-child,th:first-child{text-align:left}
tbody tr:last-child td{border-bottom:none}
tbody tr:hover{background:var(--carta-2)}
details>summary{cursor:pointer; font-size:13px; color:var(--tinta-2);
                padding:4px 0; list-style-position:inside}
details>summary:focus-visible{outline:2px solid var(--acento); outline-offset:3px}

footer{color:var(--tinta-3); font-size:12.5px; border-top:1px solid var(--fio);
       padding-top:16px; display:flex; flex-direction:column; gap:5px}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""

JS = r"""
const NIVEIS = D.niveis, LIM = D.limiares;
const cor = n => getComputedStyle(document.documentElement)
                   .getPropertyValue(n).trim();
const el = document.getElementById.bind(document);
const fmt = (v,d=1) => v===null||v===undefined ? "—" : Number(v).toFixed(d);

function severidade(v){
  if(v===null||v===undefined) return "";
  if(v >= NIVEIS.critico) return "critico";
  if(v >= NIVEIS.alto) return "serio";
  if(v >= NIVEIS.moderado) return "atencao";
  return "bom";
}
const NOME_NIVEL = {bom:"Baixo", atencao:"Moderado", serio:"Alto", critico:"Critico"};

/* ---------- desenho de graficos em SVG ---------- */
function grafico(alvo, cfg){
  const box = el(alvo); if(!box) return;
  const dados = cfg.series.filter(s => s.valores.some(v => v!==null));
  if(!dados.length){ box.innerHTML = '<p class="vazio">Sem dados para esta serie nesta sessao.</p>'; return; }

  const W=760, H=cfg.altura||190, ml=46, mr=14, mt=10, mb=26;
  const x = cfg.x, n = x.length;
  const todos = dados.flatMap(s=>s.valores).filter(v=>v!==null)
        .concat(cfg.refs? cfg.refs.map(r=>r.v) : []);
  let lo = cfg.min!==undefined ? cfg.min : Math.min(...todos);
  let hi = cfg.max!==undefined ? cfg.max : Math.max(...todos);
  if(hi===lo){ hi=lo+1; lo=lo-1; }
  const pad=(hi-lo)*0.12; lo-=pad; hi+=pad;
  if(cfg.min!==undefined) lo=cfg.min;

  const px = i => ml + (n<2?0:(i/(n-1))*(W-ml-mr));
  const py = v => mt + (1-(v-lo)/(hi-lo))*(H-mt-mb);

  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${cfg.titulo}">`;

  /* faixas de severidade ao fundo (so no grafico do indice) */
  if(cfg.faixas){
    const bandas=[[0,NIVEIS.moderado,"--bom"],[NIVEIS.moderado,NIVEIS.alto,"--atencao"],
                  [NIVEIS.alto,NIVEIS.critico,"--serio"],[NIVEIS.critico,100,"--critico"]];
    for(const [a,b,c] of bandas){
      const y1=py(Math.min(b,hi)), y2=py(Math.max(a,lo));
      if(y2>y1) s+=`<rect x="${ml}" y="${y1}" width="${W-ml-mr}" height="${y2-y1}"
                    fill="${cor(c)}" opacity="0.075"/>`;
    }
  }

  /* grade horizontal + rotulos do eixo y */
  const passos=4;
  for(let i=0;i<=passos;i++){
    const v=lo+(hi-lo)*i/passos, y=py(v);
    s+=`<line x1="${ml}" x2="${W-mr}" y1="${y}" y2="${y}" stroke="${cor('--fio')}" stroke-width="1"/>`;
    s+=`<text x="${ml-8}" y="${y+4}" text-anchor="end" font-size="10.5"
         fill="${cor('--tinta-3')}" font-family="IBM Plex Mono,monospace">${fmt(v, cfg.casas??0)}</text>`;
  }
  /* eixo x: inicio, meio, fim */
  [0, Math.floor((n-1)/2), n-1].forEach(i=>{
    if(i<0||i>=n) return;
    s+=`<text x="${px(i)}" y="${H-8}" text-anchor="middle" font-size="10.5"
         fill="${cor('--tinta-3')}" font-family="IBM Plex Mono,monospace">${fmt(x[i],1)}</text>`;
  });

  /* linhas de referencia, sempre rotuladas: a cor nunca informa sozinha */
  (cfg.refs||[]).forEach(r=>{
    if(r.v<lo||r.v>hi) return;
    s+=`<line x1="${ml}" x2="${W-mr}" y1="${py(r.v)}" y2="${py(r.v)}"
         stroke="${cor(r.cor||'--critico')}" stroke-width="1.2" stroke-dasharray="5 4"/>`;
    s+=`<text x="${W-mr}" y="${py(r.v)-5}" text-anchor="end" font-size="10.5"
         fill="${cor(r.cor||'--critico')}" font-family="IBM Plex Mono,monospace">${r.txt}</text>`;
  });

  /* series */
  dados.forEach(serie=>{
    let d="", aberto=false;
    serie.valores.forEach((v,i)=>{
      if(v===null){ aberto=false; return; }
      d += (aberto?" L":" M") + px(i).toFixed(1) + " " + py(v).toFixed(1);
      aberto=true;
    });
    if(serie.area){
      const primeiro=serie.valores.findIndex(v=>v!==null);
      let ultimo=-1; serie.valores.forEach((v,i)=>{ if(v!==null) ultimo=i; });
      if(primeiro>=0 && ultimo>primeiro){
        s+=`<path d="${d} L ${px(ultimo).toFixed(1)} ${py(lo).toFixed(1)}
             L ${px(primeiro).toFixed(1)} ${py(lo).toFixed(1)} Z"
             fill="${cor(serie.cor)}" opacity="0.10"/>`;
      }
    }
    s+=`<path d="${d}" fill="none" stroke="${cor(serie.cor)}" stroke-width="2"
         stroke-linejoin="round" stroke-linecap="round"/>`;
  });

  /* camada de leitura: mira + marcadores */
  s+=`<g class="mira" opacity="0">
        <line y1="${mt}" y2="${H-mb}" stroke="${cor('--fio-forte')}" stroke-width="1"/>
        ${dados.map(d=>`<circle r="4" fill="${cor(d.cor)}" stroke="${cor('--carta')}" stroke-width="2"/>`).join("")}
      </g>`;
  s+=`<rect x="${ml}" y="${mt}" width="${W-ml-mr}" height="${H-mt-mb}" fill="transparent" class="captura"/>`;
  s+="</svg>";
  box.innerHTML = s + '<div class="dica"></div>';

  /* interacao */
  const svg=box.querySelector("svg"), mira=box.querySelector(".mira"),
        dica=box.querySelector(".dica"), pontos=[...mira.querySelectorAll("circle")];
  const mover = ev=>{
    const r=svg.getBoundingClientRect();
    const cx=((ev.touches?ev.touches[0].clientX:ev.clientX)-r.left)/r.width*W;
    let i=Math.round((cx-ml)/((W-ml-mr)||1)*(n-1));
    i=Math.max(0,Math.min(n-1,i));
    mira.setAttribute("opacity","1");
    mira.querySelector("line").setAttribute("x1",px(i));
    mira.querySelector("line").setAttribute("x2",px(i));
    let linhas=[`<b>${fmt(x[i],1)} min</b>`];
    dados.forEach((d,k)=>{
      const v=d.valores[i];
      if(v===null){ pontos[k].setAttribute("opacity","0"); return; }
      pontos[k].setAttribute("opacity","1");
      pontos[k].setAttribute("cx",px(i)); pontos[k].setAttribute("cy",py(v));
      linhas.push(`${d.nome}: ${fmt(v,cfg.casasDica??2)}${d.un||""}`);
    });
    dica.innerHTML=linhas.join("<br>");
    dica.classList.add("on");
    dica.style.left=(px(i)/W*100)+"%";
    dica.style.top=(mt/H*r.height)+"px";
  };
  const sair=()=>{ mira.setAttribute("opacity","0"); dica.classList.remove("on"); };
  svg.addEventListener("mousemove",mover);
  svg.addEventListener("touchmove",mover,{passive:true});
  svg.addEventListener("mouseleave",sair);
  svg.addEventListener("touchend",sair);
}

function histograma(alvo, valores, limite){
  const box=el(alvo); if(!box) return;
  const v=valores.filter(x=>x!==null);
  if(!v.length){ box.innerHTML='<p class="vazio">Sem dados de latencia.</p>'; return; }
  const W=760,H=190,ml=46,mr=14,mt=10,mb=26, nb=Math.min(24,Math.max(6,Math.ceil(Math.sqrt(v.length))));
  const lo=Math.min(...v), hi=Math.max(...v)||1, larg=(hi-lo)/nb||1;
  const baldes=new Array(nb).fill(0);
  v.forEach(x=>{ baldes[Math.min(nb-1,Math.floor((x-lo)/larg))]++; });
  const topo=Math.max(...baldes);
  const px=i=>ml+(i/nb)*(W-ml-mr), py=c=>mt+(1-c/topo)*(H-mt-mb);
  let s=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Distribuicao da latencia">`;
  for(let i=0;i<=4;i++){
    const y=mt+(1-i/4)*(H-mt-mb);
    s+=`<line x1="${ml}" x2="${W-mr}" y1="${y}" y2="${y}" stroke="${cor('--fio')}"/>`;
    s+=`<text x="${ml-8}" y="${y+4}" text-anchor="end" font-size="10.5"
         fill="${cor('--tinta-3')}" font-family="IBM Plex Mono,monospace">${Math.round(topo*i/4)}</text>`;
  }
  baldes.forEach((c,i)=>{
    if(!c) return;
    const x=px(i)+1, w=Math.max(1,(W-ml-mr)/nb-2);  /* vao de 2px entre barras */
    s+=`<rect x="${x}" y="${py(c)}" width="${w}" height="${H-mb-py(c)}"
         fill="${cor('--s1')}" rx="2"><title>${(lo+i*larg).toFixed(1)}–${(lo+(i+1)*larg).toFixed(1)} ms: ${c}</title></rect>`;
  });
  [lo,(lo+hi)/2,hi].forEach((val,k)=>{
    s+=`<text x="${ml+k*(W-ml-mr)/2}" y="${H-8}" text-anchor="${k===0?'start':k===2?'end':'middle'}"
         font-size="10.5" fill="${cor('--tinta-3')}" font-family="IBM Plex Mono,monospace">${val.toFixed(0)} ms</text>`;
  });
  if(limite>=lo && limite<=hi){
    const xl=ml+((limite-lo)/(hi-lo))*(W-ml-mr);
    s+=`<line x1="${xl}" x2="${xl}" y1="${mt}" y2="${H-mb}" stroke="${cor('--critico')}" stroke-width="1.2"/>`;
    s+=`<text x="${xl-5}" y="${mt+12}" text-anchor="end" font-size="10.5" fill="${cor('--critico')}"
         font-family="IBM Plex Mono,monospace">requisito ${limite} ms</text>`;
  }
  box.innerHTML=s+"</svg>";
}

/* ---------- montagem ---------- */
function kpi(rot, val, un, sub, sev){
  return `<div class="kpi"${sev?` data-sev="${sev}"`:""}>
    <span class="rot">${rot}</span>
    <span class="val">${val}${un?`<span class="un">${un}</span>`:""}</span>
    ${sub?`<span class="sub">${sub}</span>`:""}</div>`;
}

function render(sid){
  const s = D.sessoes.find(x=>x.id===sid) || D.sessoes[0];
  const k = s.kpis, sev = severidade(k.indice_medio);

  el("faixa").innerHTML = [
    ["Sessão", s.id], ["Perfil", k.usuario||"—"], ["Início", k.inicio],
    ["Duração", k.duracao_min+" min"], ["Amostras", k.amostras],
    ["Formato", "v"+k.schema],
  ].map(([a,b])=>`<div><dt>${a}</dt><dd>${b}</dd></div>`).join("");

  const cartoes = [];
  if(k.indice_medio!==null){
    cartoes.push(`<div class="kpi destaque" data-sev="${sev}">
      <span class="rot">Índice de Fadiga médio</span>
      <span class="val">${fmt(k.indice_medio)}<span class="un">/100</span></span>
      <span class="pill" data-sev="${sev}">${NOME_NIVEL[sev]}</span>
      <span class="sub">pico de ${fmt(k.indice_max)} · ${fmt(k.pct_tempo_alto)}% do tempo em nível Alto ou acima</span>
    </div>`);
  }
  cartoes.push(kpi("Micro-sono", k.microsono_episodios, "",
    `${k.microsono_segundos}s acumulados`,
    k.microsono_episodios>2?"critico":k.microsono_episodios>0?"atencao":"bom"));
  if(k.perclos_p80_medio!==null)
    cartoes.push(kpi("PERCLOS P80 médio", fmt(k.perclos_p80_medio), "%",
      `pico ${fmt(k.perclos_p80_max)}% · alerta ${LIM.perclos_alerta_pct}%`,
      k.perclos_p80_medio>=LIM.perclos_alerta_pct?"critico":"bom"));
  if(k.piscadas_media!==null)
    cartoes.push(kpi("Piscadas", fmt(k.piscadas_media), "/min",
      `alerta acima de ${LIM.piscadas_min_alerta}/min`,
      k.piscadas_media>LIM.piscadas_min_alerta?"atencao":"bom"));
  cartoes.push(kpi("Bocejos", k.bocejos, "", "acumulado na sessão",
    k.bocejos>=2?"atencao":"bom"));
  if(k.latencia_p95!==null)
    cartoes.push(kpi("Latência p95", fmt(k.latencia_p95), " ms",
      `${fmt(k.pct_dentro_limiar)}% dentro de ${LIM.latencia_max_ms} ms`,
      k.pct_dentro_limiar>=99?"bom":"critico"));
  if(k.qualidade_media!==null)
    cartoes.push(kpi("Qualidade do sinal", fmt(k.qualidade_media,2), "",
      `${fmt(k.pct_descartado)}% dos frames descartados`,
      k.qualidade_media>=0.7?"bom":k.qualidade_media>=0.5?"atencao":"critico"));
  if(k.brilho_medio!==null)
    cartoes.push(kpi("Iluminação", fmt(k.brilho_medio,0), "", "brilho médio 0–255",
      (k.brilho_medio>=80&&k.brilho_medio<=180)?"bom":"atencao"));
  el("kpis").innerHTML = cartoes.join("");

  const x = s.minutos, S = s.series;
  grafico("g-indice", {titulo:"Indice de Fadiga", x, altura:210, faixas:true,
    min:0, max:100, casas:0, casasDica:1,
    series:[{nome:"Índice", valores:S.indice, cor:"--s1", area:true}],
    refs:[{v:NIVEIS.alto, txt:"nível Alto", cor:"--serio"}]});

  grafico("g-perclos", {titulo:"PERCLOS", x, min:0, casas:0, casasDica:1,
    series:[{nome:"P80", valores:S.perclos_p80, cor:"--s1", un:"%"},
            {nome:"Por limiar", valores:S.perclos_simples, cor:"--s2", un:"%"}],
    refs:[{v:LIM.perclos_alerta_pct, txt:"alerta"}]});

  grafico("g-ear", {titulo:"EAR", x, casas:2, casasDica:3,
    series:[{nome:"EAR", valores:S.ear, cor:"--s1"}]});

  grafico("g-piscadas", {titulo:"Piscadas por minuto", x, min:0, casas:0, casasDica:0,
    series:[{nome:"Piscadas", valores:S.piscadas, cor:"--s1", un:"/min"}],
    refs:[{v:LIM.piscadas_min_alerta, txt:"alerta"}]});

  grafico("g-postura", {titulo:"Postura cervical", x, casas:0, casasDica:1,
    series:[{nome:"Pitch", valores:S.pitch, cor:"--s1", un:"°"},
            {nome:"Roll", valores:S.roll, cor:"--s2", un:"°"}],
    refs:[{v:LIM.inclinacao_frontal_graus, txt:"pitch ±"},
          {v:-LIM.inclinacao_frontal_graus, txt:""}]});

  grafico("g-qualidade", {titulo:"Qualidade do sinal", x, min:0, max:1,
    casas:1, casasDica:2,
    series:[{nome:"Qualidade", valores:S.qualidade, cor:"--s3", area:true}],
    refs:[{v:0.5, txt:"corte"}]});

  histograma("g-latencia", S.latencia, LIM.latencia_max_ms);

  const cols=["min","indice","p80","ear","pisc","pitch","roll","qual","lat"];
  const linhas = x.map((t,i)=>`<tr><td>${fmt(t,1)}</td>
    <td>${fmt(S.indice[i],1)}</td><td>${fmt(S.perclos_p80[i],1)}</td>
    <td>${fmt(S.ear[i],3)}</td><td>${fmt(S.piscadas[i],0)}</td>
    <td>${fmt(S.pitch[i],1)}</td><td>${fmt(S.roll[i],1)}</td>
    <td>${fmt(S.qualidade[i],2)}</td><td>${fmt(S.latencia[i],1)}</td></tr>`).join("");
  el("tabela").innerHTML =
    `<thead><tr>${cols.map(c=>`<th>${c}</th>`).join("")}</tr></thead><tbody>${linhas}</tbody>`;
}

const sel = el("sessao");
sel.innerHTML = D.sessoes.map(s=>{
  const k=s.kpis;
  return `<option value="${s.id}">${s.id} · ${k.duracao_min} min · ${k.inicio.slice(0,16)}</option>`;
}).join("");
sel.addEventListener("change", e=>render(e.target.value));
render(D.sessoes[D.sessoes.length-1].id);
sel.value = D.sessoes[D.sessoes.length-1].id;
"""

HTML = """<title>{titulo}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans+Condensed:wght@600&family=IBM+Plex+Sans:wght@400;600&display=swap">
<style>{css}</style>

<div class="env">
  <header class="topo">
    <div>
      <h1>{titulo}</h1>
      <p>Sessões de monitoramento de fadiga por webcam. Índice composto, métricas
         oculares, postura cervical, qualidade do sinal e desempenho — a partir da
         telemetria numérica gravada pelo sistema. Nenhuma imagem foi registrada.</p>
    </div>
    <div class="controles">
      <div>
        <label for="sessao">Sessão</label>
        <select id="sessao"></select>
      </div>
    </div>
  </header>

  <dl class="faixa" id="faixa"></dl>
  <div class="kpis" id="kpis"></div>

  <section class="carta larga">
    <div class="cab"><h2>Índice de Fadiga ao longo da sessão</h2>
      <p>Média ponderada de PERCLOS, micro-sono, postura, piscadas e bocejos. As
         faixas de fundo marcam os níveis Baixo, Moderado, Alto e Crítico.</p></div>
    <div class="tela" id="g-indice"></div>
  </section>

  <div class="grade">
    <section class="carta">
      <div class="cab"><h2>PERCLOS</h2>
        <div class="legenda">
          <span><i style="background:var(--s1)"></i>P80 (contínuo)</span>
          <span><i style="background:var(--s2)"></i>Por limiar</span>
        </div>
        <p>O P80 mede o tempo com o olho 80% ou mais fechado; a versão por limiar
           dispara já em fechamento parcial e serve de comparação.</p></div>
      <div class="tela" id="g-perclos"></div>
    </section>

    <section class="carta">
      <div class="cab"><h2>EAR</h2>
        <p>Abertura ocular instantânea. Cada vale é uma piscada.</p></div>
      <div class="tela" id="g-ear"></div>
    </section>

    <section class="carta">
      <div class="cab"><h2>Piscadas por minuto</h2>
        <p>Janela móvel de 60 segundos.</p></div>
      <div class="tela" id="g-piscadas"></div>
    </section>

    <section class="carta">
      <div class="cab"><h2>Postura cervical</h2>
        <div class="legenda">
          <span><i style="background:var(--s1)"></i>Pitch (frontal)</span>
          <span><i style="background:var(--s2)"></i>Roll (lateral)</span>
        </div>
        <p>Ângulos relativos à postura neutra do usuário, em graus.</p></div>
      <div class="tela" id="g-postura"></div>
    </section>

    <section class="carta">
      <div class="cab"><h2>Qualidade do sinal</h2>
        <p>Abaixo de 0,50 o frame é descartado e as métricas ficam congeladas.</p></div>
      <div class="tela" id="g-qualidade"></div>
    </section>

    <section class="carta">
      <div class="cab"><h2>Latência de processamento</h2>
        <p>Distribuição do tempo por frame, contra o requisito de projeto.</p></div>
      <div class="tela" id="g-latencia"></div>
    </section>
  </div>

  <details>
    <summary>Ver a tabela de dados desta sessão</summary>
    <div class="rolagem" style="margin-top:10px; max-height:420px; overflow-y:auto">
      <table id="tabela"></table>
    </div>
  </details>

  <footer>
    <span>Monitor de Fadiga — TCC de Engenharia de Computação, IBMEC. {fonte}</span>
    <span>Privacidade por design: apenas índices numéricos são persistidos;
          nenhum frame é gravado ou transmitido.</span>
  </footer>
</div>

<script>const D = {dados};</script>
<script>{js}</script>
"""


def gerar(df: pd.DataFrame, cfg: dict, titulo: str, fonte: str) -> str:
    sessoes = [montar_sessao(df, sid, cfg)
               for sid in dict.fromkeys(df["sessao_id"])]
    dados = {
        "sessoes": sessoes,
        "limiares": {k: v for k, v in cfg.get("limiares", {}).items()
                     if isinstance(v, (int, float))},
        "niveis": {**{"moderado": 25.0, "alto": 50.0, "critico": 75.0},
                   **cfg.get("indice", {}).get("niveis", {})},
    }
    return (HTML.replace("{css}", CSS)
                .replace("{js}", JS)
                .replace("{titulo}", titulo)
                .replace("{fonte}", fonte)
                .replace("{dados}", json.dumps(dados, ensure_ascii=False)))


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Gera um painel HTML interativo a partir de um CSV de telemetria.")
    ap.add_argument("csv", help="CSV de telemetria gerado pelo main.py")
    ap.add_argument("--saida", default=None,
                    help="arquivo .html de saída (padrão: docs/resultados/painel.html)")
    ap.add_argument("--config", default=str(RAIZ / "config.json"))
    ap.add_argument("--titulo", default="Telemetria de Fadiga")
    a = ap.parse_args()

    caminho = Path(a.csv)
    if not caminho.exists():
        raise SystemExit(f"Arquivo não encontrado: {caminho}")

    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    df = carregar(caminho)
    saida = Path(a.saida) if a.saida else RAIZ / "docs" / "resultados" / "painel.html"
    saida.parent.mkdir(parents=True, exist_ok=True)

    html = gerar(df, cfg, a.titulo, f"Fonte: {caminho.name}")
    saida.write_text(html, encoding="utf-8")

    n_ses = df["sessao_id"].nunique()
    print(f"\n  gerado: {saida}")
    print(f"  {len(df)} amostras em {n_ses} sessão(ões)")
    print(f"  tamanho: {saida.stat().st_size / 1024:.0f} KB (autocontido)")
    print("\n  Abra com duplo clique — não precisa de servidor nem de internet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
