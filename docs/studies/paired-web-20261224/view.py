"""Write a standalone paired-outcome viewer. All data is from the local, public export."""
import json
import re
import sys
from pathlib import Path

STUDY = Path(__file__).resolve().parent
sys.path.insert(0, str(STUDY))
from cases import CASES
from summarize import public_data

LAYOUT = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<title>双端试玩时机 · 若境配对试验</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f6f5f0;color:#1c3233;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1000px;margin:auto;padding:40px 30px}header{display:flex;justify-content:space-between;align-items:center;
padding-bottom:18px;border-bottom:1px solid #cbd4cd}header span{font-weight:700;letter-spacing:2px;color:#226559}
a{color:#176251;text-underline-offset:4px}h1{font-size:clamp(26px,4.8vw,44px);line-height:1.22;margin:30px 0 10px;letter-spacing:-.04em}
h2{font-size:21px;margin:0 0 12px}p{margin:6px 0 16px}small,.quiet,footer{font-size:13px;color:#506461}
nav,.pick{display:flex;align-items:center;flex-wrap:wrap;gap:6px}nav{justify-content:space-between;margin:24px 0 14px}
button,select{font:inherit;cursor:pointer;padding:6px 14px;background:#fff;color:inherit;border-radius:6px;border:1px solid #ccd4cf}
button[aria-pressed=true]{background:#1c4641;color:white;border-color:#1c4641}
button:hover,select:hover{border-color:#177463}button:focus-visible,select:focus-visible{outline:3px solid #ee9936}
#results{display:grid;grid-template-columns:1fr 1fr;gap:14px}
article{background:#fff;border:1px solid #dce2dc;border-radius:12px;padding:19px 22px}
article div{display:flex;align-items:center;justify-content:space-between;gap:8px}strong{font-variant-numeric:tabular-nums;font-size:30px}
progress{display:block;border:0;height:8px;margin:10px 0 14px;width:100%;border-radius:6px;overflow:hidden;background:#edf0ec}
progress::-webkit-progress-bar{background:#edf0ec}progress::-webkit-progress-value{background:var(--ink)}progress::-moz-progress-bar{background:var(--ink)}
#statement{margin:16px 0 26px;font-weight:600}
.note{background:#e8efe8;padding:12px 17px;border-left:3px solid #226559;margin-top:16px}
.note b{color:#164f43}.note p{margin:3px 0 0}
article p{margin:4px 0;font-size:14px}article small{display:block}article{min-width:0}
.table{display:grid;grid-template-columns:1.6fr repeat(4,1fr);gap:6px;text-align:center;align-items:stretch}
.table>span{padding:6px;font-size:13px;color:#516360;align-self:center}
.title{font-weight:700;text-align:left;align-self:center}.title small{font-weight:400;margin-right:9px}
.pill{width:100%;padding:11px 4px;border:1px solid transparent;font-weight:600}
.pass{background:#c9eade;color:#0b5b47}.held{background:#f9e6b9;color:#714d04}
.missed{background:#fad0ca;color:#9f2821}.fail{background:#e5e8e5;color:#4d5e5e}
.pill[aria-expanded=true]{box-shadow:inset 0 0 0 2px #17413d;border-color:#fff}
.pill[aria-expanded=true]::after{content:" ▴"}
.detail{grid-column:1/-1;text-align:left;margin:3px 0 10px;background:white;border-left:4px solid #357467;padding:16px 20px;
overflow-wrap:anywhere}.detail p{margin:6px 0}.detail b{margin-right:12px}
footer{margin:28px 0 8px;border-top:1px solid #cbd4cd;padding-top:18px}
@media(max-width:640px){body{font-size:14px}main{padding:22px 13px}header{font-size:12px}
#results{gap:8px}article{padding:12px}article div{display:block}strong{display:block;font-size:24px}article small{font-size:12px}article small span{display:block}
button,select{padding:6px 10px}nav{gap:12px}.table{gap:4px;grid-template-columns:1.48fr repeat(4,1fr)}
.table>span{font-size:12px;padding:2px}.title{font-size:13px;line-height:1.4;overflow-wrap:anywhere}.title small{display:block;font-size:11px}
.pill{font-size:12px;padding:7px 1px;min-height:42px}.detail{padding:12px}footer{font-size:12px}
article p{font-size:12px}.note{padding:10px 12px}.note p{font-size:13px}
.pick{display:grid;grid-template-columns:1fr 1.4fr 1fr;width:100%}.pick button{padding:6px 3px}#metric{width:100%}
.pill[aria-expanded=true]::after{content:""}}
</style></head>
<body><main>
<header><span>若境　研究记录</span><span>2026.12.24</span><a href="README.md">研究说明</a></header>
<h1>提前试玩能提高交付率吗？</h1>
<p>12 道题，每组各做两次，共 48 次。延后组从验证或修复阶段开始自动试玩，提前组在制作阶段也可以启动。两组都允许主创主动试玩。</p>
<aside class="note"><b>这次试验没有显示出稳定的交付提升。</b>
<p>全部题目中，提前组多 1 份合格品。只看生成了必测规则的实时与回合题，提前组少 2 份。叙事与改版题都没有自动试玩报告。</p></aside>
<nav><div class="pick" id="filter"></div>
<select id="metric" aria-label="比较指标"><option value="qualified">正式交付且独立全过</option><option value="official">正式交付</option><option value="independent">独立全过</option><option value="played">有可计时的有效操作</option><option value="early">制作期触发自动试玩</option></select></nav>
<section id="results" aria-live="polite"></section><div id="statement"></div>
<h2>同一道题的两次重复</h2>
<p class="quiet">点击格子查看停止原因、必测规则和复验。下表始终显示正式交付与独立验收两项结果。仅独立表示路线全过但未正式交付。</p>
<div class="table" id="table"></div>
<footer>每份合格品摊销所选组全部已回报 Token，带 * 的数值为下限。38–41 号制作进程中断，保留在分母。首个有效输入按所在试玩起止时间给出区间，缺响应读数时不计时。手机指 Edge 模拟触控。补充复验保留原评分。<p><a href="runs.json">试次明细</a>　<a href="results.json">汇总数据</a>　<a href="diagnostics.json">验收记录</a>　<a href="cases.py">题面</a></p></footer>
</main><script>
const rows=@@rows@@, cases=@@cases@@;
const $=id=>document.getElementById(id), fmt=n=>n.toLocaleString("zh-CN");
const labels={before:"延后组",after:"提前组"};
const reasons={verified_delivery:"正式交付",run_token_budget:"运行总额度不足",build_budget:"阶段额度不足",timeout:"运行超时",
model_connection:"模型连接中断",worker_interrupted:"制作进程中断",completed:"制作任务完成",max_steps:"步数用尽",tool_limit:"工具用尽"};
const phases={build:"制作",verify:"验证",repair:"修复"};
const areas={validate:"工程校验",run:"运行检查",gameplay:"玩法",production_input:"输入证据",production_scaffold:"初始工程检查",target:"改版目标",undo:"撤回"};
const rules={main:"主路线",window:"首窗连按",loss:"未达胜利分数",empty:"资源不足",full:"资源已满",locked:"集齐前进门",early:"等待前进门"};
function checkName(k){
 if(!k.startsWith("rule_"))return areas[k]||k;
 const [,name,device]=k.split("_");return (rules[name]||name)+"（"+(device==="desktop"?"键盘":"触控")+"）"
}
function el(tag,text,css){const x=document.createElement(tag);x.textContent=text;x.className=css||"";return x}
let category="全部";
function details(r){
 const d=el("div","","detail");d.id="detail";
 const stop=r.stop==="build_budget"?phases[r.last_budget_phase]+"阶段额度不足":reasons[r.stop]||r.stop;
 d.append(el("b",r.id+" · "+cases[r.case]+" · "+labels[r.arm]+" · 第 "+r.repeat+" 次"),el("span",stop));
 d.append(el("p","独立路线通过 "+r.passed_routes+" / "+r.routes+"　|　"+r.requests+" 次请求　|　已回报 "+fmt(r.tokens)+" Token"+(r.usage_complete?"":"（回执不全）")+"　|　"+(r.seconds==null?"用时未知":"制作 "+Math.round(r.seconds)+" 秒")));
 const first=r.first_input_start_s==null?(r.captured_input?"有输入和同一步截图，缺响应读数":"未取得符合计时条件的输入证据"):"首次有效输入在第 "+Math.floor(r.first_input_start_s)+" 至 "+Math.ceil(r.first_input_end_s)+" 秒之间";
 d.append(el("p",first+"。自动试玩取得 "+r.paired_reports+" 份报告。"+(r.paired_in_build?"制作期 "+r.paired_in_build+" 份，其中 "+r.early_current+" 份对应最终版。":"")));
 if(r.rule_count)d.append(el("p","最终版自动生成的必测规则通过 "+r.rule_passed+" / "+r.rule_count+" 项。"));
 for(const [status,prefix] of [["failed","实测未通过"],["unverified","未验证"]]){
   const missing=Object.keys(r.unmet).filter(k=>r.unmet[k]===status);
   if(missing.length)d.append(el("p",prefix+"的必需项有 "+missing.map(checkName).join("、")+"。"))
 }
 if(!r.official&&!Object.keys(r.unmet).length)d.append(el("p","归档清单的必需项均通过，缺少候选版本确认。"));
 if(r.repair)d.append(el("p",r.repair_replays.includes("passed")?"制作期留下的原失败路线已按相同操作和断言复验通过。":"已记录原失败路线，未取得修复后复验通过的证据。"));
 if(r.unchanged)d.append(el("p","最终工程与起始版本相同。"));
 if(r.base_regression)d.append(el("p","改版后原有路线出现回归。"));
 if(r.failed.length)d.append(el("p","独立检查未通过的路线有 "+r.failed.join("、")+"。","quiet"));
 if("delayed_pass" in r)d.append(el("p","补充诊断每次松开后多等 800 毫秒，原失败路线"+(r.delayed_pass?"全部通过。":"仍未全部通过。")));
 if(r.window_counts)d.append(el("p","另按自动规则复验首窗，键盘计数为 "+r.window_counts[0].join("、")+"，触控为 "+r.window_counts[1].join("、")+"。预期为 0、1、1。正式记录仍为未验证。"));
 if(r.copy_pass)d.append(el("p","另在临时副本修正一处条件，全部原定路线均通过。原件未改。"));
 return d
}
function draw(){
 const key=$("metric").value, list=rows.filter(r=>category==="全部"||r.category===category||category==="实时与回合"&&r.rule_count);
 for(const b of $("filter").children)b.setAttribute("aria-pressed",b.textContent===category);
 const score=r=>key==="played"?r.first_input_start_s!=null:key==="early"?r.paired_in_build>0:r[key];
 $("results").replaceChildren();
 for(const [arm,label] of Object.entries(labels)){
  const group=list.filter(r=>r.arm===arm), qty=group.filter(score).length;
  const a=el("article",""),heading=el("div",""),bar=el("progress","");heading.append(el("b",label),el("strong",qty+" / "+group.length));
  bar.setAttribute("aria-label",label);bar.max=group.length||1;bar.value=qty;bar.style.setProperty("--ink",arm==="before"?"#596c82":"#17755d");
  const total=group.reduce((v,r)=>v+r.tokens,0), n=group.filter(r=>r.qualified).length;
  const cost=el("small",n?"每份合格品摊销 ":"暂无合格品，无法计算摊销");
  if(n)cost.append(el("span",fmt(Math.round(total/n))+" Token"+(group.every(r=>r.usage_complete)?"":" *")));
  const groupSum=key=>group.reduce((n,r)=>n+r[key],0);
  a.append(heading,bar,el("p","独立路线通过 "+groupSum("passed_routes")+" / "+groupSum("routes")));
  if(groupSum("rule_count"))a.append(el("p","必测规则通过 "+groupSum("rule_passed")+" / "+groupSum("rule_count")));
  a.append(cost);$("results").append(a)
 }
 const table=$("table");table.replaceChildren();
 for(const title of ["题目","① 延后","① 提前","② 延后","② 提前"])table.append(el("span",title));
 let wins=0,loss=0,equal=0;
 for(const name of Object.keys(cases)){
  const group=list.filter(r=>r.case===name);if(!group.length)continue;
  const h=el("div",cases[name],"title");h.prepend(el("small",group[0].category));table.append(h);
  let last;
  for(const repeat of [1,2]){
   const pair=Object.keys(labels).map(arm=>group.find(r=>r.repeat===repeat&&r.arm===arm));
   if(pair.every(Boolean)){const diff=Number(score(pair[1]))-Number(score(pair[0]));if(diff>0)wins++;else if(diff<0)loss++;else equal++}
   for(const r of pair){
    if(!r){last=el("span","—");table.append(last);continue}
    const [word,cls]=r.qualified?["两项通过","pass"]:r.official?["仅交付","missed"]:r.independent?["仅独立","held"]:["均未过","fail"];
    const b=el("button",word,"pill "+cls);b.setAttribute("aria-expanded","false");
    b.setAttribute("aria-label",cases[name]+" 第"+repeat+"次 "+labels[r.arm]+" "+word);
    b.onclick=()=>{const open=b.getAttribute("aria-expanded")==="true";$("detail")?.remove();
      for(const p of table.querySelectorAll("button"))p.setAttribute("aria-expanded","false");
      if(!open){last.after(details(r));b.setAttribute("aria-expanded","true")}};
    last=b;table.append(b)
   }
  }
 }
 $("statement").textContent="按所选指标，"+wins+" 对仅提前组达标，"+loss+" 对仅延后组达标，"+equal+" 对结果相同。"
}
for(const label of ["全部","实时与回合",...new Set(rows.map(r=>r.category))]){
 const b=el("button",label);b.onclick=()=>{category=label;draw()};$("filter").append(b)
}
$("metric").onchange=draw;draw();
</script></body></html>"""


def render(rows, notes):
    names = {k: re.search("《(.*?)》", task)[1] for k, (_, task) in CASES.items()}
    def encode(obj):
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    values = []
    for row in rows:
        fields = ("id", "case", "category", "arm", "repeat", "official", "independent", "qualified", "stop",
                  "routes", "passed_routes", "requests", "tokens", "usage_complete", "seconds", "first_input_start_s",
                  "first_input_end_s", "paired_reports", "paired_in_build", "base_regression", "last_budget_phase",
                  "captured_input", "repair", "repair_replays")
        values.append(dict(failed=list(row["failures"]), unchanged=row["initial"] == row["revision"],
                           rule_count=len(row["required_rules"]), rule_passed=list(row["required_rules"].values()).count("passed"),
                           **notes[row["id"]],
                           **{k: row[k] for k in fields}))
    return LAYOUT.replace("@@rows@@", encode(values)).replace("@@cases@@", encode(names))


if __name__ == "__main__":
    rows, _, notes = public_data()
    (STUDY / "index.html").write_text(render(rows, notes), encoding="utf8", newline="\n")
