import { STAGES, SCHEDULES, FOES, CREW, HZ } from './rules.js'
import { creature } from './actors.js'
import { portrait } from './faces.js'
import { icon } from './icons.js'
import { $, show } from './hud.js'
import { groups } from './recon.js'

function stars(n) {
  return '<span class="stars" role="img" aria-label="'+n+' 星">'+[1,2,3].map(i=>
    '<i class="'+(i<=n?'earned':'')+'">'+icon('star')+'</i>').join('')+'</span>'
}

// Accumulate actual damage and healing (capped at remaining HP). Recalling a
// unit must not erase their contribution, and observing a replay is read-only.
export function battleRecord(s) {
  const roster=new Map(),leaks=new Map()
  function enlist(id) {
    if(!roster.has(id))roster.set(id,{id,damage:0,healing:0,taken:0,kills:0,skills:0})
    return roster.get(id)
  }
  for(const u of s.crew)enlist(u.id)
  return {
    rows:()=>[...roster.values()],
    leaks:()=>[...leaks.entries()].sort((a,b)=>b[1]-a[1]),
    update(events) {
      for(const e of events){
        if(e.type==='leak')leaks.set(e.kind,(leaks.get(e.kind)||0)+1)
        if(e.type==='deploy')enlist(e.id)
        if(e.type==='hit')enlist(e.src).damage+=e.amount
        if(e.type==='strike')enlist(e.target).taken+=e.amount
        if(e.type==='heal')enlist(e.src).healing+=e.amount
        if(e.type==='kill')enlist(e.src).kills++
        if(e.type==='skill')enlist(e.id).skills++
      }
    },
  }
}
const pages={
  mission:['选择关卡','TIDELINE　/　行动地图'],
  intel:['敌情简报','INTEL　/　敌群与路线'],
  help:['操作手册','FIELD GUIDE　/　潮痕防线'],
  pause:['战术暂停','STANDBY　/　作战设置'],
  won:['防守成功','COMPLETE　/　行动报告'],
  lost:['信标失守','RETREAT　/　行动报告'],
}
function button(id,text,primary=false){
  return '<button id="'+id+'" class="'+(primary?'primary':'secondary')+'">'+text+'</button>'
}

function intel(s){
  const stage=STAGES[s.stage], waves=stage.waves
  const kinds=new Set(waves.flatMap(w=>w[1].map(group=>group[0])))
  const entriesByWave=groups(s.stage)
  const lines=waves.map((w,i)=>'<div class="wave-item '+(i===s.wave?'current':'')+'">'+
    '<b>第 '+(i+1)+' 波</b><small>'+w[0]+'s</small><span>'+
    entriesByWave.filter(g=>g.wave===i).map(g=>
      '<button data-group="'+g.index+'" title="查看'+FOES[g.kind].name+'路线">'+
      FOES[g.kind].name+' ×'+g.entries.length+icon('route')+'</button>').join('')+'</span></div>')
  const entries=[...kinds].map(kind=>'<div><canvas width="164" height="164" data-mob="'+kind+'"></canvas><p><b>'+FOES[kind].name+'</b>'+FOES[kind].note+'</p></div>')
  return '<p>'+stage.briefing+'</p><p class="scout-tip">'+icon('route')+
    '点选下方敌群，查看进场路线与时间</p>'+lines.join('')+'<section class="dossier">'+entries.join('')+'</section>'
}

const guide=[
  ['目标','海兽从珊瑚漩涡登陆，沿箭头前往灯塔。信标耐久归零即失守，零漏敌可得三星。'],
  ['回潮闸','未选人时点一处铜轮或按 G 开闸，首次回推前可以换闸。普通地面海兽沿原路退两格，每只只退一次。每波重新选闸，浮翼和渊冠不受影响。'],
  ['布防','点选或拖动队员到亮格，再点箭头或向外划定朝向。绯羽、砾岸、灯柚站石板，其他人站木质高台。铜轮上不能驻守。'],
  ['阻挡','同格的地面队员会拦住敌人。超过阻挡数的敌人继续前行，浮翼只能靠白汀和夜珀拦截。'],
  ['侦察','点顶部波次，再点敌群可预览进场路线。左右箭头切换敌群。时间从开战起算，查看时战斗暂停。'],
  ['技能','黄条满后，点击队员或下方的头像，选择释放技能。选人和查看简报期间战斗暂停。'],
  ['费用','每秒和每次击退各获得 1 点。准备时可免费撤回和转向。开战后撤回返还一半费用，16 秒后可再部署，灯柚只需 6 秒。'],
  ['演习','准备阶段点击顶部波次，选择「战术演习」观看本关布阵。点击「接管演习」或选中队员即可接手，本局不计入最高星级。'],
]
function contributions(record){
  const rows=record.rows().sort((a,b)=>b.damage-a.damage)
  if(!rows.length)return ''
  const columns=['damage','healing','taken','kills','skills']
  const peak=columns.map(key=>Math.max(...rows.map(u=>u[key])))
  const entries=rows.map(u=>{
    const op=CREW[u.id]
    const cells=columns.map((key,i)=>'<td class="'+(u[key]&&u[key]===peak[i]?'peak':'')+'">'+(u[key]||'–')+'</td>').join('')
    return '<tr style="--tint:'+op.color+'"><th scope="row"><span data-portrait="'+u.id+'"></span>'+op.name+'</th>'+cells+'</tr>'
  })
  return '<table class="scores"><thead><tr><th>队员</th><th>伤害</th><th>治疗</th><th>承伤</th><th>击退</th><th>技能</th></tr></thead><tbody>'+
    entries.join('')+'</tbody></table>'
}
function report(s,record){
  const leaks=record.leaks()
  const hints={
    crown:'渊冠半血后会加速。等它进入夜珀的射程再冻结，用汐音的治疗扛过冲击。',
    ray:'浮翼会飞越地面队员。让白汀和夜珀覆盖来路，等浮翼出现再开穿云。',
    shell:'岩甲能抵挡物理攻击。让砾岸拖住它，在邻近高台部署夜珀。',
    dart:'闪鳍会穿过满员的阻挡线。把灯柚留在后方补防。',
    bell:'水母会电击附近队员。让汐音覆盖前排，留意医疗范围。',
  }
  const fallback=
    ['让砾岸守住第二条栈桥，在相邻高台部署夜珀覆盖两路。','两座信标共用耐久。两翼都需要地面阻挡和高台火力。','在四路交汇处布置两道防线，用医疗支援前排。'][s.stage]
  const firstTry=s.stage===0&&record.rows().every(u=>u.id<2)
  const advice=firstTry?fallback:leaks.some(([kind])=>kind==='crown')?hints.crown:hints[leaks[0]?.[0]]||fallback
  const comment=leaks.length?'<em>突破防线　'+leaks.map(([kind,n])=>FOES[kind].name+' ×'+n).join('　')+'</em><br>'+advice:
    '所有海兽均被拦截，信标完好。'
  const stats=[['击退',s.kills+' / '+s.total],['耐久',s.life],['漏敌',s.escaped],['用时',(s.tick/HZ).toFixed(1)+'s']]
  const stage=STAGES[s.stage]
  return '<div class="grade">'+stars(s.stars)+'<span>海图 '+stage.code+'　'+stage.name+'</span></div>'+
    '<div class="report">'+stats.map(([name,v])=>'<span>'+name+'<b>'+v+'</b></span>').join('')+
    '</div>'+contributions(record)+'<p>回潮闸推回 '+s.swept+' 只海兽。'+comment+'</p>'
}

export function displayMenu(page,s,settings,training,record,mapPreview) {
  const stage=STAGES[s.stage]
  const [title,kicker]=pages[page]
  $('dialog').dataset.page=page
  $('eyebrow').textContent=kicker
  $('dialog-title').textContent=title
  show('dismiss',page!=='lost'&&page!=='won')
  let body='',actions=button('close-menu','返回',true)
  switch(page) {
    case 'mission':
      body=STAGES.map((level,index)=>'<button data-level="'+index+'" class="map-option '+(s.stage===index?'current':'')+'">'+
        '<strong>'+level.code+'</strong><span><b>'+level.name+'</b>　<em>'+level.difficulty+'</em><small>'+
        level.waves.length+' 波 · '+SCHEDULES[index].length+' 只 · 上限 '+level.cap+' 人</small></span>'+stars(settings.best[index])+'</button>').join('')+
        '<p>选择关卡会重新进入部署阶段。各关最高星级保存在本机。</p>'
      break
    case 'intel':
      body=intel(s)
      if(s.phase==='prep'){
        body+='<p>战术演习会从初始阵容出发，途中可接管。演习不计入最高星级。</p>'
        actions=button('exercise','战术演习')+actions
      }
      break
    case 'help':
      body=guide.map(([label,desc],i)=>'<div class="guide"><i>0'+(i+1)+'</i><p><b>'+label+'</b>'+desc+'</p></div>').join('')+
        '<p class="shortcuts">1–6 选人　方向键移动与定向　回车选格　E 施放技能　F 倍速　空格开始或暂停　Esc 返回</p>'
      actions=button('close-menu','明白了',true)
      break
    case 'pause':
      body='<p><b>'+stage.name+'</b>　'+stage.briefing+'</p>'+
        [['sound','音效',settings.sound],['music','音乐',settings.music],['less','减少闪光和震动',settings.less]]
          .map(([key,label,on])=>'<button id="toggle-'+key+'" data-setting="'+key+'" aria-pressed="'+on+'" class="setting">'+label+'<span>'+(on?'开':'关')+'</span></button>').join('')
      actions=button('levels','关卡')+button('retry','重新部署')+button('close-menu','继续',true)
      break
    case 'won':
    case 'lost': {
      $('dialog-title').textContent=(training?'演习':'正式行动')+' · '+title
      const next=s.phase==='won'&&s.stage<STAGES.length-1
      body=report(s,record)+(training?'<p><em>演习结束，本局成绩不计入关卡纪录。</em></p>':'')
      actions=button('levels','选择关卡')+button('retry','重新部署',!next)+(next?button('next-stage','下一关',true):'')
      break
    }
  }
  $('content').innerHTML=body
  $('actions').innerHTML=actions
  for(const button of $('content').querySelectorAll('[data-level]'))button.prepend(mapPreview(+button.dataset.level))
  for(const face of $('content').querySelectorAll('[data-portrait]'))face.append(portrait(+face.dataset.portrait,86))
  for(const canvas of document.querySelectorAll('[data-mob]')){
    const c=canvas.getContext('2d'),kind=canvas.dataset.mob,scale=kind==='crown'?1.13:1.57
    c.translate(77,kind==='crown'?146:kind==='ray'?154:124)
    c.scale(scale,scale)
    creature(c,{kind,id:1,dx:1},.2)
  }
  if(!$('dialog').open)$('dialog').showModal()
  $('content').scrollTop=0
  $('dialog').querySelector('.primary')?.focus({preventScroll:true})
}
