"""Static, self-contained HTML dashboard (secondary interface; the CLI and library work without it).

The page embeds its data (no network access, no external scripts or fonts) and
is written to a local file.  Charts: verified recoveries per policy (bars),
budget sweep (lines with crosshair tooltip), action matrix and per-case table
(table views of everything plotted), and the recommendation card of each
decision.  Palette: validated categorical slots 1-4 (see the dataviz notes in
docs/dashboard.md); text never wears series colors.
"""
from __future__ import annotations

import json
import os
import sqlite3
from html import escape
from typing import Any, Dict, List, Optional

KEEP = ("proposed_action", "why_ranked", "supporting_experiments", "estimated_cost_s", "abstained",
        "abstain_reason", "rules_fired", "reason", "manual_review", "fallback")


def _decisions(db: Optional[str], experiment_id: str) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    out: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    if not db or not os.path.exists(db):
        return out
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    try:
        rows = con.execute("SELECT * FROM decisions WHERE experiment_id=? ORDER BY case_id, policy, seq",
                           (experiment_id,)).fetchall()
    except sqlite3.OperationalError:
        return out
    for r in rows:
        rat = json.loads(r["rationale"])
        slim = {k: rat[k] for k in KEEP if k in rat}
        sup = slim.get("supporting_experiments")
        if isinstance(sup, dict) and "neighbours" in sup:
            slim["supporting_experiments"] = {k: v for k, v in sup.items() if k != "neighbours"}
        out.setdefault(r["case_id"], {}).setdefault(r["policy"], []).append(
            {"kind": r["kind"], "action": r["action_id"], "outcome": r["outcome"], "cost_s": r["cost_s"],
             "card": slim})
    return out


def _per_case(results_dir: str) -> List[Dict[str, str]]:
    p = os.path.join(results_dir, "per_case_outcomes.csv")
    if not os.path.exists(p):
        return []
    import csv
    with open(p) as fh:
        return [r for r in csv.DictReader(fh) if r["policy"] in ("A_fixed_sequence", "B_rules", "C_history_knn")]


def build_dashboard(results_path: str, db: Optional[str], out: str, back_link: Optional[str] = None) -> str:
    """Write the dashboard; ``back_link`` (optional) adds a link back to a home page, e.g. for a website copy."""
    res = json.load(open(results_path))
    data = {
        "summary": res["summary"], "ci": res["uncertainty_95ci"], "desc": res["descriptive"],
        "sweeps": res.get("sweeps", {}), "budget": res["budget"], "paired": res["paired_vs_baselines"],
        "cases": _per_case(os.path.dirname(os.path.abspath(results_path))),
        "decisions": _decisions(db, res["experiment_id"]),
        "experiment_id": res["experiment_id"],
        "fingerprint": (res.get("code_fingerprint") or {}).get("combined"),
    }
    html = TEMPLATE.replace("/*__DATA__*/null", json.dumps(data, default=str).replace("</", "<\\/"))
    back = f'<a class="back" href="{escape(back_link, quote=True)}">&larr; ConvergeLab home</a>' if back_link else ""
    html = html.replace("<!--__BACK__-->", back)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w") as fh:
        fh.write(html)
    return out


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ConvergeLab - benchmark dashboard</title>
<style>
.viz-root{color-scheme:light;--surface-1:#ffffff;--page:#f9f9f9;--text-primary:#191919;--text-secondary:#666666;
 --grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,0.10);
 --series-1:#257de0;--series-2:#f47230;--series-3:#00b894;--series-4:#f2a600;
 --ok-bg:#e3f4e8;--ok-fg:#17672e;--bad-bg:#fbe9e7;--bad-fg:#a4261c;--warn-bg:#fdf1dc;--warn-fg:#7a4f00;}
@media (prefers-color-scheme: dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
 --surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;
 --border:rgba(255,255,255,0.10);--series-1:#338ced;--series-2:#e76624;--series-3:#00a888;--series-4:#d28e05;
 --ok-bg:#133a21;--ok-fg:#7fe0a0;--bad-bg:#40191a;--bad-fg:#ffa49c;--warn-bg:#3b2b0b;--warn-fg:#f4c869;}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--surface-1:#191919;--page:#0b0b0b;--text-primary:#efefef;
 --text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,0.10);
 --series-1:#338ced;--series-2:#e76624;--series-3:#00a888;--series-4:#d28e05;
 --ok-bg:#133a21;--ok-fg:#7fe0a0;--bad-bg:#40191a;--bad-fg:#ffa49c;--warn-bg:#3b2b0b;--warn-fg:#f4c869;}
body{margin:0}
.viz-root{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--page);color:var(--text-primary);
 padding:24px;min-height:100vh;box-sizing:border-box}
h1{font-size:20px;margin:0 0 4px} h2{font-size:15px;margin:0 0 12px}
.sub{color:var(--text-secondary);font-size:13px;margin:0 0 20px;max-width:900px}
.tiles{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px}
.tile{background:var(--surface-1);border:1px solid var(--border);border-radius:8px;padding:12px 16px;min-width:170px}
.tile .l{font-size:12px;color:var(--text-secondary)} .tile .v{font-size:26px;font-weight:600;margin-top:4px}
.tile .d{font-size:12px;color:var(--text-secondary);margin-top:2px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:8px;padding:16px;margin-bottom:16px}
.row{display:grid;grid-template-columns:1fr 1fr;gap:16px} @media (max-width:1000px){.row{grid-template-columns:1fr}}
svg text{fill:var(--text-secondary);font-size:11px} svg .lbl{fill:var(--text-primary);font-size:12px}
table{border-collapse:collapse;font-size:12px;width:100%} th,td{word-break:break-word;padding:4px 8px;border-bottom:1px solid var(--grid);text-align:left}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.row.cases{grid-template-columns:3fr 2fr} .note{font-size:12px;color:var(--text-secondary);margin:6px 0 0}
.seg{display:inline-flex;gap:0;margin:0 0 8px} .seg button{border-radius:0} .seg button:first-child{border-radius:5px 0 0 5px}
.seg button:last-child{border-radius:0 5px 5px 0} .seg button[aria-pressed="true"]{background:var(--grid);font-weight:600}
.legend{display:flex;gap:14px;font-size:12px;color:var(--text-secondary);margin:0 0 6px;flex-wrap:wrap}
.key{display:inline-block;width:14px;height:2px;vertical-align:middle;margin-right:5px}
.tip{position:fixed;pointer-events:none;background:var(--surface-1);border:1px solid var(--border);border-radius:6px;
 padding:6px 8px;font-size:12px;display:none;box-shadow:0 2px 8px rgba(0,0,0,.12);z-index:5}
.tip b{font-weight:600}
.back{display:inline-block;font-size:13px;color:var(--text-secondary);text-decoration:none;margin:0 0 10px}
.back:hover{color:var(--text-primary);text-decoration:underline}
.filters{display:flex;gap:10px;margin:0 0 10px;align-items:center;font-size:12px;color:var(--text-secondary)}
select,button{font:inherit;font-size:12px;padding:3px 6px;background:var(--surface-1);color:var(--text-primary);
 border:1px solid var(--border);border-radius:5px}
tr.case{cursor:pointer} tr.case:hover td{background:var(--grid)} tr.sel td{background:var(--grid)}
tr.sel td:first-child{box-shadow:inset 3px 0 0 var(--series-1)}
pre{white-space:pre-wrap;font-size:12px;background:var(--page);padding:8px;border-radius:6px;max-height:420px;overflow:auto}
.scroll{max-height:600px;overflow:auto}
.scroll thead th{position:sticky;top:0;background:var(--surface-1);z-index:1}
.pill{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11px;font-weight:600;white-space:nowrap}
.pill.ok{background:var(--ok-bg);color:var(--ok-fg)} .pill.bad{background:var(--bad-bg);color:var(--bad-fg)}
.pill.warn{background:var(--warn-bg);color:var(--warn-fg)} .pill.neu{background:var(--grid);color:var(--text-secondary)}
td.id{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:11.5px;word-break:normal}
.trail{font-size:12.5px;max-height:600px;overflow:auto}
.trail .hd{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:0 0 10px}
.trail .hd b{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px}
.step{border:1px solid var(--border);border-radius:8px;padding:8px 10px;margin:0 0 8px;background:var(--page)}
.step .top{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.step .num{color:var(--text-secondary);font-variant-numeric:tabular-nums} .step .kind{color:var(--text-secondary)}
.step .act{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-weight:600}
.step .cost{margin-left:auto;color:var(--text-secondary);font-variant-numeric:tabular-nums}
.step dl{display:grid;grid-template-columns:max-content 1fr;gap:3px 10px;margin:6px 0 0}
.step dt{color:var(--text-secondary)} .step dd{margin:0}
details{margin-top:4px} summary{cursor:pointer;color:var(--text-secondary);font-size:12px}
</style></head>
<body><div class="viz-root"><!--__BACK__-->
<div style="display:flex;justify-content:space-between;align-items:baseline">
<h1>ConvergeLab: recovery policy comparison</h1>
<button id="theme" type="button">Toggle theme</button></div>
<p class="sub">Generated benchmark of 2D compression/contact models solved with CalculiX. These are benchmark
results, not results on any industrial model or data. "Verified" means the converged run also passed every required
verification check; "converged, verification incomplete" is never counted as verified.</p>
<p class="sub" id="expid"></p>
<div class="tiles" id="tiles"></div>
<div class="row">
 <div class="card"><h2>Verified recoveries per policy (same cases, same budget)</h2><div id="bars"></div><p class="note" id="barsNote"></p></div>
 <div class="card"><h2 id="sweepTitle">Budget sweep: compute budget per case</h2>
  <div class="seg" role="group" aria-label="Metric"><button type="button" id="mVer">Verified recoveries</button><button type="button" id="mCost">Total CPU-s spent</button></div>
  <div class="legend" id="sweepLegend"></div><div id="sweep"></div><p class="note" id="sweepNote"></p></div>
</div>
<div class="card"><h2>Policy table (values behind the charts; 95 % cluster-bootstrap intervals)</h2><div id="ptable"></div></div>
<div class="card"><h2>Action matrix: each action executed from the same initial state</h2><div id="mtable"></div></div>
<div class="card"><h2>Cases and decisions</h2>
 <div class="filters"><label>Family <select id="fam"><option value="">all</option></select></label>
  <label>Policy <select id="pol"><option value="C_history_knn">C history ranking</option><option value="B_rules">B evidence rules</option><option value="A_fixed_sequence">A fixed sequence</option></select></label></div>
 <div class="row cases"><div class="scroll" id="ctable"></div><div class="trail" id="cardview" aria-live="polite">Select a case to see the decision trail and recommendation cards.</div></div>
</div>
<div class="tip" id="tip"></div>
</div>
<script>
const D = /*__DATA__*/null;
const NS = "http://www.w3.org/2000/svg";
const LABEL = {A_fixed_sequence:"A fixed sequence", B_rules:"B evidence rules", C_history_knn:"C history ranking",
 C_without_contact_features:"C without contact features", C_without_residual_features:"C without residual features",
 C_abstain_to_manual:"C abstain to manual", oracle_upper_bound:"Oracle (uses outcomes)"};
const tip = document.getElementById("tip");
function el(tag, attrs, parent, text){const e=document.createElementNS(NS,tag);for(const k in attrs)e.setAttribute(k,attrs[k]);
 if(text!==undefined)e.textContent=text;if(parent)parent.appendChild(e);return e;}
function h(tag, text, parent, cls){const e=document.createElement(tag);if(text!==undefined&&text!==null)e.textContent=text;if(cls)e.className=cls;if(parent)parent.appendChild(e);return e;}
function showTip(ev, rows){tip.replaceChildren();rows.forEach(([v,l])=>{const d=h("div",null,tip);h("b",v,d);d.appendChild(document.createTextNode(" "+l));});
 tip.style.display="block";tip.style.left=(ev.clientX+12)+"px";tip.style.top=(ev.clientY+12)+"px";}
function hideTip(){tip.style.display="none";}
function niceStep(max,n){const raw=Math.max(max,1e-9)/n,p=10**Math.floor(Math.log10(raw)),f=raw/p;return (f<=1?1:f<=2?2:f<=5?5:10)*p;}
function niceTicks(max,n,integer){let st=niceStep(max,n);if(integer)st=Math.max(1,Math.round(st));const out=[];for(let v=0;v<=max+st*0.999;v+=st)out.push(+v.toFixed(10));return out;}
const fmt=(x,n=0)=>x===null||x===undefined||Number.isNaN(x)?"-":Number(x).toLocaleString(undefined,{maximumFractionDigits:n,minimumFractionDigits:n});
document.getElementById("expid").textContent="Experiment: "+D.experiment_id+(D.fingerprint?" | policy code fingerprint "+D.fingerprint:"");
// tiles
(function(){const t=document.getElementById("tiles"),d=D.desc,s=D.summary;
 const tiles=[["Benchmark cases",d.n_cases,d.n_groups+" base-model groups"],["Recovery cases",d.recovery_cases,"did not converge, or rejected by verification"],
 ["Recoverable by one action",d.recoverable_within_limit_by_some_action,"within the per-attempt limit"],
 ["Verified: A / B / C",[s.A_fixed_sequence,s.B_rules,s.C_history_knn].map(x=>x.verified_recoveries).join(" / "),"of "+s.A_fixed_sequence.n_cases+" recovery cases"]];
 tiles.forEach(([l,v,dd])=>{const c=h("div",null,t,"tile");h("div",l,c,"l");h("div",String(v),c,"v");h("div",dd,c,"d");});})();
// bars (single series -> one color; value at the tip)
(function(){const names=Object.keys(D.summary).filter(k=>LABEL[k]);const W=560,rowH=30,left=200,right=60,top=8;
 const H=top+names.length*rowH+24;const ticks=niceTicks(Math.max(...names.map(n=>D.summary[n].n_cases)),4,true);const max=ticks[ticks.length-1];
 const svg=el("svg",{viewBox:`0 0 ${W} ${H}`,width:"100%",role:"img","aria-label":"Verified recoveries per policy"},document.getElementById("bars"));
 const x=v=>left+(W-left-right)*v/max;
 ticks.forEach(v=>{el("line",{x1:x(v),x2:x(v),y1:top,y2:H-20,stroke:"var(--grid)","stroke-width":1},svg);
  el("text",{x:x(v),y:H-6,"text-anchor":"middle"},svg,String(v));});
 el("line",{x1:left,x2:left,y1:top,y2:H-20,stroke:"var(--axis)","stroke-width":1},svg);
 names.forEach((n,i)=>{const m=D.summary[n],y=top+i*rowH+6,bh=18,w=Math.max(0,x(m.verified_recoveries)-left);
  el("text",{x:left-8,y:y+13,"text-anchor":"end",class:"lbl"},svg,LABEL[n]);
  const p=el("path",{d:w>4?`M${left},${y}h${w-4}a4,4 0 0 1 4,4v${bh-8}a4,4 0 0 1 -4,4h${-(w-4)}z`:`M${left},${y}h${w}v${bh}h${-w}z`,
   fill:n==="oracle_upper_bound"?"var(--axis)":"var(--series-1)"},svg);
  el("text",{x:left+w+6,y:y+13,class:"lbl"},svg,String(m.verified_recoveries));
  const hit=el("rect",{x:left,y:y-5,width:W-left,height:rowH,fill:"transparent",tabindex:0},svg);
  const ci=(D.ci[n]||{}).verified_fraction;
  const rows=[[String(m.verified_recoveries)+" / "+m.n_cases,"verified"],[fmt(m.total_cost_s)+" CPU-s","total cost"]];
  if(ci)rows.push([`${fmt(100*ci[1])}-${fmt(100*ci[2])} %`,"95 % interval"]);
  hit.addEventListener("pointermove",e=>showTip(e,[[LABEL[n],""],...rows]));hit.addEventListener("pointerleave",hideTip);
  hit.addEventListener("focus",e=>{const r=hit.getBoundingClientRect();showTip({clientX:r.left+left,clientY:r.top},[[LABEL[n],""],...rows]);});
  hit.addEventListener("blur",hideTip);});})();
// sweep lines (4 series: legend + direct end labels + crosshair tooltip; metric toggle)
(function(){const sw=(D.sweeps||{}).max_cost_s;if(!sw)return;const keys=["A","B","C","oracle"],
 names={A:"A fixed sequence",B:"B evidence rules",C:"C history ranking",oracle:"Oracle"},col={A:"var(--series-1)",B:"var(--series-2)",C:"var(--series-3)",oracle:"var(--series-4)"};
 const xs=Object.keys(sw).map(Number).sort((a,b)=>a-b);const W=560,H=280,l=48,r=110,t=10,b=34;
 const row=v=>sw[String(v)]||sw[v.toFixed(1)];
 const lg=document.getElementById("sweepLegend");keys.forEach(k=>{const s=h("span",null,lg);const kk=h("span",null,s,"key");kk.style.background=col[k];s.appendChild(document.createTextNode(names[k]));});
 const host=document.getElementById("sweep"),note=document.getElementById("sweepNote"),bV=document.getElementById("mVer"),bC=document.getElementById("mCost");
 const same=m=>keys.filter(k=>k!=="oracle").every(k=>xs.every(v=>row(v)[k][m]===row(v).A[m]));
 const coinc=m=>{const groups={};keys.forEach(k=>{const sig=xs.map(v=>row(v)[k][m]).join(",");(groups[sig]=groups[sig]||[]).push(names[k]);});
  return Object.values(groups).filter(g=>g.length>1);};
 function draw(m){host.replaceChildren();bV.setAttribute("aria-pressed",String(m===0));bC.setAttribute("aria-pressed",String(m===1));
  const unit=m===0?"verified":"CPU-s";const get=(v,k)=>row(v)[k][m];
  const ticks=niceTicks(Math.max(1,...xs.flatMap(v=>keys.map(k=>get(v,k)))),4,true),ymax=ticks[ticks.length-1];
  const svg=el("svg",{viewBox:`0 0 ${W} ${H}`,width:"100%",role:"img","aria-label":(m===0?"Verified recoveries":"Total CPU-s spent")+" versus budget per case"},host);
  const X=v=>l+(W-l-r)*(Math.log(v)-Math.log(xs[0]))/(Math.log(xs[xs.length-1])-Math.log(xs[0])),Y=v=>t+(H-t-b)*(1-v/ymax);
  ticks.forEach(v=>{el("line",{x1:l,x2:W-r,y1:Y(v),y2:Y(v),stroke:"var(--grid)"},svg);el("text",{x:l-6,y:Y(v)+4,"text-anchor":"end"},svg,fmt(v));});
  xs.forEach(v=>el("text",{x:X(v),y:H-14,"text-anchor":"middle"},svg,String(v)));
  el("text",{x:(l+W-r)/2,y:H-1,"text-anchor":"middle"},svg,"max CPU-s per case (log scale)");
  const ends=[];keys.forEach(k=>{const pts=xs.map(v=>[X(v),Y(get(v,k))]);
   el("path",{d:"M"+pts.map(p=>p.join(",")).join("L"),fill:"none",stroke:col[k],"stroke-width":2,"stroke-linejoin":"round","stroke-linecap":"round"},svg);
   pts.forEach(p=>el("circle",{cx:p[0],cy:p[1],r:4,fill:col[k],stroke:"var(--surface-1)","stroke-width":2},svg));
   ends.push({k,y:pts[pts.length-1][1],x:pts[pts.length-1][0]});});
  ends.sort((a,b)=>a.y-b.y);const collide=ends.some((e,i)=>i>0&&e.y-ends[i-1].y<13);
  if(!collide)ends.forEach(e=>el("text",{x:e.x+8,y:e.y+4,class:"lbl"},svg,names[e.k]));  // converging lines: legend + tooltip only
  const cross=el("line",{x1:0,x2:0,y1:t,y2:H-b,stroke:"var(--axis)",visibility:"hidden"},svg);
  const hit=el("rect",{x:l,y:t,width:W-l-r,height:H-t-b,fill:"transparent"},svg);
  hit.addEventListener("pointermove",e=>{const bb=svg.getBoundingClientRect(),px=(e.clientX-bb.left)*W/bb.width;
   let best=xs[0];xs.forEach(v=>{if(Math.abs(X(v)-px)<Math.abs(X(best)-px))best=v;});cross.setAttribute("x1",X(best));cross.setAttribute("x2",X(best));cross.setAttribute("visibility","visible");
   showTip(e,[["budget "+best+" CPU-s",""],...keys.map(k=>[fmt(get(best,k)),names[k]+" ("+unit+")"])]);});
  hit.addEventListener("pointerleave",()=>{cross.setAttribute("visibility","hidden");hideTip();});
  const c=coinc(m);note.textContent=c.length?"Overlapping lines (identical values at every budget): "+c.map(g=>g.join(", ")).join("; ")+".":"";}
 bV.addEventListener("click",()=>draw(0));bC.addEventListener("click",()=>draw(1));
 draw(same(0)?1:0);})();
(function(){const s=D.summary,o=s.oracle_upper_bound,n=document.getElementById("barsNote");if(!o)return;
 const abc=[s.A_fixed_sequence,s.B_rules,s.C_history_knn];
 if(abc.every(m=>m&&m.verified_recoveries===o.verified_recoveries))n.textContent="A, B and C each reach the oracle bound ("+o.verified_recoveries+" of "+o.n_cases+
  "): on this case set a better choice of action cannot add verified recoveries; it can only change the compute spent.";})();
// tables
function table(parent, head, rows, numeric){const tb=h("table",null,parent),tr=h("tr",null,h("thead",null,tb));
 head.forEach((x,i)=>h("th",x,tr,numeric[i]?"n":""));const body=h("tbody",null,tb);
 rows.forEach(r=>{const row=h("tr",null,body);r.forEach((x,i)=>h("td",x,row,numeric[i]?"n":""));});return tb;}
(function(){const rows=Object.keys(D.summary).filter(k=>LABEL[k]).map(n=>{const m=D.summary[n],c=D.ci[n]||{};
 const vf=c.verified_fraction,mc=c.mean_cost_s;return [LABEL[n],m.verified_recoveries+" / "+m.n_cases,
 vf?`${fmt(100*vf[0])} % [${fmt(100*vf[1])}, ${fmt(100*vf[2])}]`:"-",fmt(m.total_cost_s),mc?`${fmt(mc[0],1)} [${fmt(mc[1],1)}, ${fmt(mc[2],1)}]`:"-",
 fmt(m.cost_per_verified_recovery_s,1),String(m.wasted_attempts),String(m.converged_but_rejected_attempts),String(m.abstentions)];});
 table(document.getElementById("ptable"),["policy","verified","verified fraction","total CPU-s","mean CPU-s/case","CPU-s per verified","wasted attempts","converged but rejected","abstentions"],rows,[0,1,1,1,1,1,1,1,1]);
 const am=D.desc.action_matrix;table(document.getElementById("mtable"),["action","applicable","verified","verified within limit","converged but rejected","converged, verification incomplete","median CPU-s"],
 Object.keys(am).map(a=>[a,String(am[a].applicable),String(am[a].verified),String(am[a].verified_within_limit),String(am[a].converged_but_rejected),String(am[a].converged_incomplete),fmt(am[a].median_cost_s,1)]),[0,1,1,1,1,1,1]);})();
const STATE={verification_passed:["verified","ok"],recovered_verified:["recovered, verified","ok"],
 verification_failed:["converged, rejected","bad"],not_recovered:["not recovered","bad"],
 not_applicable:["did not converge","neu"],converged_verification_incomplete:["converged, verification incomplete","warn"]};
function pill(state,parent){const v=STATE[state]||[state||"-","neu"];return h("span",v[0],parent,"pill "+v[1]);}
function idText(x,parent){String(x).split("_").forEach((p,i,a)=>{parent.appendChild(document.createTextNode(p+(i<a.length-1?"_":"")));if(i<a.length-1)parent.appendChild(document.createElement("wbr"));});}
function trail(view,c,polName,dec){view.replaceChildren();const hd=h("div",null,view,"hd");const b=h("b",null,hd);idText(c.case_id,b);
 h("span",polName,hd,"kind");pill(c.final_state,hd);h("span",fmt(Number(c.cost_s),1)+" CPU-s",hd,"kind");
 if(!dec.length){h("p","No decision recorded (baseline verified, or no supported action).",view,"note");return;}
 dec.forEach((d,i)=>{const st=h("div",null,view,"step"),top=h("div",null,st,"top");h("span","#"+(i+1),top,"num");
  h("span",d.kind,top,"kind");if(d.action)h("span",d.action,top,"act");if(d.outcome)pill(d.outcome,top);
  h("span",d.cost_s===null||d.cost_s===undefined?"-":Number(d.cost_s).toFixed(1)+" CPU-s",top,"cost");
  const k=d.card||{},dl=h("dl",null,st);const row=(t,v)=>{if(v===undefined||v===null||v==="")return;h("dt",t,dl);h("dd",String(v),dl);};
  row("why",k.why_ranked);if(k.abstained)row("abstained",k.abstain_reason||"yes");row("stop reason",k.reason);
  const se=k.supporting_experiments;if(se&&typeof se==="object")row("support",se.count?se.count+" comparable cases"+(se.verified!==undefined?", "+se.verified+" verified":""):(se.note||"none"));
  if(k.estimated_cost_s!==undefined&&k.estimated_cost_s!==null)row("expected cost",fmt(k.estimated_cost_s,1)+" CPU-s");
  if(k.rules_fired&&k.rules_fired.length)row("rules fired",k.rules_fired.join(", "));
  const det=h("details",null,st);h("summary","raw record",det);h("pre",JSON.stringify(d,null,1),det);});}
(function(){const fam=document.getElementById("fam"),pol=document.getElementById("pol"),host=document.getElementById("ctable"),view=document.getElementById("cardview");
 [...new Set(D.cases.map(c=>c.family))].sort().forEach(f=>{const o=h("option",f,fam);o.value=f;});
 function render(){host.replaceChildren();const rows=D.cases.filter(c=>c.policy===pol.value&&(!fam.value||c.family===fam.value));
  const tb=h("table",null,host),tr=h("tr",null,h("thead",null,tb));["case","baseline category","final state","CPU-s","actions tried"].forEach((x,i)=>h("th",x,tr,i===3?"n":""));
  const body=h("tbody",null,tb);let first=null;rows.forEach(c=>{const r=h("tr",null,body,"case");r.tabIndex=0;
   idText(c.case_id,h("td",null,r,"id"));const bc=h("td",String(c.baseline_category||"-").replaceAll("_"," "),r);bc.title=c.baseline_category;pill(c.final_state,h("td",null,r));
   h("td",fmt(Number(c.cost_s),1),r,"n");h("td",c.actions?c.actions.split("|").join(" › "):"-",r);
   const show=()=>{body.querySelectorAll("tr.sel").forEach(x=>x.classList.remove("sel"));r.classList.add("sel");
    trail(view,c,pol.options[pol.selectedIndex].text,((D.decisions[c.case_id]||{})[pol.value])||[]);};
   r.addEventListener("click",show);r.addEventListener("keydown",e=>{if(e.key==="Enter")show();});if(!first)first=show;});
  if(first)first();else view.textContent="No case for this filter.";}
 fam.addEventListener("change",render);pol.addEventListener("change",render);render();})();
document.getElementById("theme").addEventListener("click",()=>{const r=document.documentElement;
 const dark=r.getAttribute("data-theme")==="dark"||(!r.hasAttribute("data-theme")&&matchMedia("(prefers-color-scheme: dark)").matches);
 r.setAttribute("data-theme",dark?"light":"dark");});
</script></body></html>
"""
