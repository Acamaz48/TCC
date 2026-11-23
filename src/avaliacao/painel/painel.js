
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
  if(cfg.max!==undefined) hi=cfg.max;  /* escala fixa (ex.: indice 0-100) */

  /* um ponto so (ex.: primeiro dia) fica centralizado, nao colado no eixo */
  const px = i => ml + (n<2 ? (W-ml-mr)/2 : (i/(n-1))*(W-ml-mr));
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
  [...new Set([0, Math.floor((n-1)/2), n-1])].forEach(i=>{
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

/* ---------- evolucao por dia (varios dias do mesmo perfil) ---------- */
function renderDias(){
  const dias = D.dias || [];
  if(!dias.length) return;
  el("secao-dias").hidden = false;
  const rot = dias.map(d => d.dia.slice(8,10)+"/"+d.dia.slice(5,7));
  const cols = ["Dia","Sessões","Minutos","Índice médio","Pico","% Alto+",
                "PERCLOS P80","Piscadas/min","Micro-sonos","Bocejos"];
  const linhas = dias.map((d,i)=>{
    const sev = severidade(d.indice_medio);
    return `<tr><td>${rot[i]}/${d.dia.slice(0,4)}</td><td>${d.sessoes}</td>
      <td>${fmt(d.minutos,1)}</td>
      <td>${fmt(d.indice_medio)}${sev?` (${NOME_NIVEL[sev]})`:""}</td>
      <td>${fmt(d.indice_max)}</td><td>${fmt(d.pct_tempo_alto)}%</td>
      <td>${fmt(d.perclos_p80_medio)}%</td><td>${fmt(d.piscadas_media)}</td>
      <td>${d.microsono_episodios}</td><td>${d.bocejos}</td></tr>`;
  }).join("");
  el("tabela-dias").innerHTML =
    `<thead><tr>${cols.map(c=>`<th>${c}</th>`).join("")}</tr></thead><tbody>${linhas}</tbody>`;
}
renderDias();

const sel = el("sessao");
sel.innerHTML = D.sessoes.map(s=>{
  const k=s.kpis;
  return `<option value="${s.id}">${s.id} · ${k.duracao_min} min · ${k.inicio.slice(0,16)}</option>`;
}).join("");
sel.addEventListener("change", e=>render(e.target.value));
render(D.sessoes[D.sessoes.length-1].id);
sel.value = D.sessoes[D.sessoes.length-1].id;
