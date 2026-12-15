import { HZ, PULSE, STAGES, CREW, FOES, FACING, DIR, clamp, canDeploy } from './rules.js'
import { icon } from './icons.js'
import { portrait } from './faces.js'
import { suggestion } from './drills.js'

export const $ = id => document.getElementById(id)
export const show = (id, ok) => { if ($(id).hidden===!!ok) $(id).hidden=!ok }
const write=(id,text)=>{
  if($(id).textContent!==String(text))$(id).textContent=text
}
const html=(id,text)=>{
  const elem=$(id)
  if(elem.dataset.copy!==text){elem.innerHTML=text;elem.dataset.copy=text}
}
const toggle=(elem,key,force)=>elem.classList.toggle(key,!!force)
function buildCard(id) {
  const op=CREW[id]
  const btn=document.createElement('button')
  btn.id='unit-'+id
  btn.dataset.unit=id
  btn.className='card'
  btn.style.setProperty('--tint',op.color)
  btn.innerHTML='<span class="pic"></span><i class="class">'+icon('class'+id)+'</i><span class="fee"></span>'+
    '<span class="badge" hidden></span><b>'+op.name+'</b><small class="key">'+(id+1)+'</small><i class="sp"></i>'
  btn.querySelector('.pic').append(portrait(id))
  $('crew').append(btn)
  const fee=btn.querySelector('.fee'),badge=btn.querySelector('.badge'),sp=btn.querySelector('.sp')
  let signature=''
  return s=>{
    const u=s.crew.find(a=>a.id===id)
    const cool=Math.ceil(s.cool[id]/HZ), ready=u?.sp>=op.sp*HZ
    const active=Math.ceil((u?.active||0)/HZ)
    const limit=s.crew.length>=STAGES[s.stage].cap
    const blocked=!u&&(limit||s.dp<op.cost)
    const code=[!!u,cool,ready,active,blocked,s.phase].join('-')
    if(code!==signature){
      signature=code
      fee.hidden=!!u
      badge.hidden=!u
      sp.hidden=!u
      fee.textContent=cool?cool+'s':op.cost
      badge.innerHTML=ready?icon('bolt')+'就绪':active?'生效 '+active+'s':'在场'
      toggle(btn,'cool',cool)
      toggle(btn,'ready',ready)
      toggle(btn,'unavailable',blocked)
      const label=op.name+' · '+op.role+' · '+(u?(ready?'技能就绪':'在场'):cool?'冷却 '+cool+' 秒':op.cost+' 费用')
      btn.setAttribute('aria-label',label)
      btn.title=label+'（'+(id+1)+'）'
    }
    if(u)sp.style.width=(100*u.sp/(op.sp*HZ))+'%'
  }
}
export function makeHud() {
  const updates=CREW.map((_,id)=>buildCard(id))
  let toastTimer,details=-1
  function notify(message,ms=1950){
    clearTimeout(toastTimer)
    write('toast',message)
    show('toast',!!message)
    if(message)toastTimer=setTimeout(()=>show('toast',false),ms)
  }
  let clearCutin
  function cutin(id){
    clearTimeout(clearCutin)
    show('cutin',false)
    if(id==null)return
    const op=CREW[id]
    const frame=$('cutin')
    frame.style.setProperty('--tint',op.color)
    $('closeup').replaceChildren(portrait(id,360))
    write('callsign',op.name+'　/　'+op.call)
    write('ability',op.skill)
    // Reset the entrance when another skill is cast during the previous one.
    void frame.offsetWidth
    show('cutin',true)
    clearCutin=setTimeout(()=>show('cutin',false),1240)
  }

  const dirs=DIR.map((_,i)=>{
    const b=document.createElement('button')
    b.id='dir-'+i
    b.className='dir'
    b.dataset.dir=i
    b.innerHTML=icon('arrow')
    $('rose').append(b)
    return b
  })
  function placeRose(g,sel) {
    show('rose',!!sel?.cell)
    if(!sel?.cell)return
    const {x,y}=sel.cell
    const xy=g.world(x,y,g.height(x,y))
    const rose=$('rose')
    const btn=dirs[0].offsetWidth
    const radius=clamp(xy.scale*.8,btn*1.19,btn*1.94)
    const up=Math.min(Math.max(radius,xy.scale*1.13+btn*.49),Math.max(radius,xy.y-g.top+btn*.35))
    const edge=radius+btn*.5+4
    rose.style.left=clamp(xy.x,edge,g.w-edge)+'px'
    rose.style.top=clamp(xy.y,edge,g.bottom-edge+12)+'px'
    dirs.forEach((b,dir)=>{
      const k=g.dirView(dir)
      b.setAttribute('aria-pressed',String(dir===sel.dir))
      b.setAttribute('aria-label','向'+FACING[k]+'部署')
      b.style.left=DIR[k][0]*radius+'px'
      b.style.top=DIR[k][1]*(k===3?up:radius)+'px'
      b.firstChild.style.transform='rotate('+k*90+'deg)'
    })
  }
  function selection(s,sel,g) {
    const op=sel&&CREW[sel.id]
    show('detail',sel)
    show('crew',!sel)
    show('command',!sel)
    show('rose',sel?.cell)
    if(!op)return
    const detailKey=sel.id+'-'+s.config.power
    if(details!==detailKey) {
      details=detailKey
      $('profile').replaceChildren(portrait(sel.id))
      $('detail').style.setProperty('--tint',op.color)
      write('name',op.name)
      write('job',op.role)
      write('trait',op.trait)
      const damage=Math.round((op.skillPower||0)*s.config.power/100)
      html('skill-copy','<b>'+op.skill+'</b>'+op.detail.replace('{damage}',damage))
    }
    const u=s.crew.find(a=>a.id===sel.id)
    const order=!!u&&!sel.cell,prep=s.phase==='prep'
    const medic=sel.id===3
    const power=medic?op.power:Math.round(op.power*s.config.power/100)
    const available=medic?'治疗':'攻击'
    write('stats',u?'生命 '+u.hp+' / '+op.hp:'费用 '+op.cost+'　'+available+' '+power)
    show('prompt',!order)
    show('retreat',order)
    show('turn',order&&prep)
    show('cast',order&&!prep)
    if(order) {
      const wait=Math.ceil(op.sp-u.sp/HZ)
      $('retreat').lastElementChild.textContent='撤回 +'+(prep?op.cost:Math.floor(op.cost*.5))
      $('cast').disabled=wait>0
      $('cast').lastElementChild.textContent=u.active?'生效中 '+Math.ceil(u.active/HZ)+'s':wait?'充能 '+wait+'s':'释放技能'
      $('cast').setAttribute('aria-label',op.skill+' '+$('cast').lastElementChild.textContent)
    }else{
      const hint=suggestion(s)
      const coached=hint?.id===sel.id&&canDeploy(s,sel.id,hint.x,hint.y)
      const target=coached&&sel.cell?.x===hint.x&&sel.cell?.y===hint.y
      const prompt=target?'点'+FACING[g.dirView(hint.dir)]+'箭头面向来敌':sel.cell?'选择箭头确认朝向':
        coached?'试试菱形标记的'+(op.block?'地面':'高台'):op.block?'选择发亮的地面格':'选择发亮的木质高台'
      write('prompt',prompt)
    }
    placeRose(g,sel)
  }
  function mapButtons(g){
    const buttons=[]
    for(const cell of g.cells){
      const {x,y,center:p,ch}=cell
      if(!['#','+','T'].includes(ch))continue
      const b=document.createElement('button')
      b.className='cell'
      b.id='cell-'+x+'-'+y
      b.tabIndex=-1
      b.dataset.x=x
      b.dataset.y=y
      if(ch==='T')b.dataset.gate=''
      b.setAttribute('aria-label',(ch==='+'?'高台':'地面')+' 第'+(x+1)+'列 第'+(y+1)+'行')
      b.style.left=p.x+'px'
      b.style.top=p.y+'px'
      b.style.width=p.scale*.99+'px'
      b.style.height=p.scale*g.pitch*.98+'px'
      buttons.push(b)
    }
    $('squares').replaceChildren(...buttons)
  }
  function mark(s,sel,point){
    const hint=suggestion(s)
    for(const b of $('squares').children){
      const x=Number(b.dataset.x),y=Number(b.dataset.y)
      const u=s.crew.find(u=>u.x===x&&u.y===y)
      const gate=b.hasAttribute('data-gate')
      const able=sel ? !sel.cell&&canDeploy(s,sel.id,x,y) : !!u||gate
      b.dataset.able=able?'yes':'no'
      const recommended=!!hint&&hint.x===x&&hint.y===y&&(!sel||sel.id===hint.id&&!sel.cell)&&canDeploy(s,hint.id,x,y)
      b.toggleAttribute('data-recommended',recommended)
      const kind=gate?'回潮闸':STAGES[s.stage].grid[y][x]==='+'?'高台':'地面'
      if(gate){
        b.setAttribute('aria-pressed',String(s.gate?.x===x&&s.gate.y===y))
        b.title=s.gateLocked?'本波已锁定，下一波可换闸':'开启回潮闸，令普通地面海兽退回两格（G）'
      }
      b.setAttribute('aria-label',(u?CREW[u.id].name+'，':recommended?'推荐位置，':'')+kind+' 第'+(x+1)+'列 第'+(y+1)+'行')
      b.tabIndex=able?0:-1
      b.toggleAttribute('data-point',point?.x===x&&point.y===y)
    }
  }

  function refresh(s,sel,preview,speed,g) {
    const level=STAGES[s.stage], prep=s.phase==='prep'
    const remaining=level.cap-s.crew.length
    write('code','海图 '+level.code)
    write('title',level.name)
    write('wave-no',s.wave+1)
    write('wave-count','/ '+level.waves.length)
    write('kills',s.kills)
    write('total','/ '+s.total)
    write('lives',s.life)
    $('intel').title='第 '+(s.wave+1)+' 波 · 已击退 '+s.kills+' · 信标耐久 '+s.life+' · 查看敌情'+(prep?'与战术演习':'')
    $('intel').setAttribute('aria-label',$('intel').title)
    toggle($('health'),'low',s.life===1)
    write('dp',s.dp)
    html('slots','还可部署<b>'+remaining+'</b>')
    $('income').style.transform='scaleX('+(prep||s.dp===99?1:(s.tick%HZ+1)/HZ)+')'
    if($('speed').lastElementChild.textContent!==speed+'×')$('speed').lastElementChild.textContent=speed+'×'
    toggle($('speed'),'fast',speed>1)
    show('start',prep)
    show('preview',!prep)
    $('preview').setAttribute('aria-pressed',String(!!preview))
    for(const update of updates)update(s)
    const boss=s.foes.find(a=>a.kind==='crown')
    show('boss',boss)
    show('forecast',!boss)
    const wave=level.waves[s.wave+(prep?0:1)]
    if(boss){
      const pulse=boss.rage&&boss.pulse<=PULSE.warning
      toggle($('boss'),'warning',pulse)
      toggle($('boss'),'frozen',boss.stun>0)
      writeBoss(boss.stun?'停滞 '+(boss.stun/HZ).toFixed(1)+'s':
        pulse?'冲击 '+(boss.pulse/HZ).toFixed(1)+'s':boss.rage?'渊冠 · 狂潮':'渊冠')
      $('boss').querySelector('i').style.width=boss.hp*100/boss.max+'%'
    }else{
      const names=wave&&[...new Set(wave[1].map(([kind])=>FOES[kind].name))].join('　')
      const when=prep?'敌情':wave?Math.ceil(wave[0]-s.tick/HZ)+'s 后':'末波'
      const label=names&&g.tall&&names.length>7?names.split('　').slice(0,2).join('　')+'等':names
      html('forecast','<em>'+when+'</em> '+(label||'剩余 '+(s.total-s.kills-s.escaped)+' 只'))
    }
    show('tip',!sel&&$('coach').hidden&&(prep||s.phase==='run'))
    if(!sel){
      const hint=suggestion(s)
      const id=hint&&canDeploy(s,hint.id,hint.x,hint.y)?hint.id:-1
      html('tip',id===2?
        '选择<b>砾岸</b>守住'+(g.tall?'左路':'下路')+(s.gate?'，已开闸':'，点铜轮可开闸'):
        id===4?'选择<b>夜珀</b>站上高台，覆盖两条栈桥':
        s.gateLocked?'闸门已锁定 · 累计回推 <b>'+s.swept+'</b> 只':
        s.gate?'回潮闸已开 · 首次回推前可换闸':
        prep&&s.stage===1&&s.crew.length===1?'两塔共用耐久，点铜轮可开一处闸':
        prep&&s.stage===2&&s.crew.length===0?'守住汇流处 · 渊冠无视回潮闸':
        '点一处<b>铜轮</b>开闸，地面海兽退回两格')
    }
    selection(s,sel,g)
  }
  function writeBoss(text){
    const label=$('boss').querySelector('strong')
    if(label.textContent!==text)label.textContent=text
  }
  return { refresh,mark,mapButtons,notify,placeRose,cutin }
}
