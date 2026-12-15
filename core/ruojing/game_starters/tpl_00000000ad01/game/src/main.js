import { HZ, DIR, STAGES, CREW, clamp, canDeploy, createState, step } from './rules.js'
import { icon, mountIcons } from './icons.js'
import { preload } from './paint.js'
import { createView } from './view.js'
import { $, makeHud, show } from './hud.js'
import { displayMenu, battleRecord } from './menus.js'
import { soundtrack } from './audio.js'
import { exercise, suggestion } from './drills.js'
import { describe, groups } from './recon.js'

const prefKey='tideline.v1:'+location.pathname
function preferences(){
  const defaults={best:STAGES.map(()=>0),music:true,sound:true,muted:false,
    less:matchMedia('(prefers-reduced-motion: reduce)').matches}
  try{
    const saved=JSON.parse(localStorage.getItem(prefKey))
    if(saved) {
      for(const key of ['music','sound','muted','less'])if(typeof saved[key]==='boolean')defaults[key]=saved[key]
      defaults.best=defaults.best.map((_,i)=>[1,2,3].includes(saved.best?.[i])?saved.best[i]:0)
    }
  }catch{ /* A sandboxed preview can still play without persistent storage. */ }
  return defaults
}
const settings=preferences(),audio=soundtrack(settings)
function save(){
  try{localStorage.setItem(prefKey,JSON.stringify(settings))}catch{}
}
function applySettings(){
  const silent=settings.muted||(!settings.music&&!settings.sound)
  $('mute').innerHTML=icon(silent?'muted':'sound')
  $('mute').setAttribute('aria-pressed',String(silent))
  $('mute').title=silent?'恢复声音':'静音'
  document.body.classList.toggle('still',settings.less)
  audio.mix()
}
mountIcons()
applySettings()

async function load(){
  const [sea,pier,tuning]=await Promise.all([
    preload(new URL('../assets/lagoon.webp',import.meta.url).href),
    preload(new URL('../assets/pier.webp',import.meta.url).href),
    fetch(new URL('../tuning.json',import.meta.url)).then(r=>r.json()),
  ])
  return {sea,pier,tuning}
}

function boot(assets){
  const config=Object.fromEntries(assets.tuning.parameters.map(p=>[p.id,p.value]))
  const seed=Number.isInteger(window.__ruojingSeed)?window.__ruojingSeed:1
  const hud=makeHud(),view=createView($('field'),$('scenery'),assets)
  let s=createState(seed,config),sel=null,point=null,preview=false,menu='',backTo=''
  let record=battleRecord(s)
  let speed=1,accumulator=0,last=performance.now(),prevFrame=0,drag=null,suppress=false
  let training=false,script=null
  let recon=null
  let pendingResize=0
  const ended=()=>s.phase==='won'||s.phase==='lost'
  const active=()=>s.phase==='run'&&!sel&&!menu&&!document.hidden
  const refresh=()=>hud.refresh(s,sel,preview,speed,view.geometry)
  function render(dt=0){
    view.draw(s,dt,sel,accumulator,preview,settings.less,recon)
  }
  function layout(){
    const top=$('top').getBoundingClientRect().bottom+Math.min(innerHeight*.045,37)
    const bottom=$('dock').getBoundingClientRect().top-7
    const g=view.resize(top,bottom,s.stage)
    hud.mapButtons(g)
    hud.mark(s,sel,point)
    refresh()
    render()
    last=performance.now()
  }
  function focusField(){
    $('game').focus({preventScroll:true})
  }
  function updateMix(){
    audio.level(active()?(s.wave===STAGES[s.stage].waves.length-1?2:1):0)
  }
  function command(value=null,cursor=null){
    if(!value)drag=null
    sel=value
    point=cursor
    hud.notify('')
    hud.mark(s,sel,point)
    refresh()
    updateMix()
    render()
    focusField()
    last=performance.now()
  }
  function dialog(next){
    if(recon)scan(null)
    drag=null
    menu=next
    hud.notify('')
    if(next)displayMenu(next,s,settings,training,record,view.mapPreview)
    else {
      if($('dialog').open)$('dialog').close()
      focusField()
    }
    updateMix()
    last=performance.now()
  }
  function scan(index){
    const was=recon
    recon=index==null?null:groups(s.stage)[index]
    $('game').classList.toggle('scanning',!!recon)
    $('dialog').dataset.page=recon?'recon':'intel'
    $('dialog').setAttribute('aria-labelledby',recon?'recon-heading target-name':'dialog-title')
    show('recon',recon)
    if(recon) {
      describe(s,recon,$)
      if(!was)$('back-intel').focus({preventScroll:true})
    }else if(was) {
      $('content').querySelector('[data-group="'+was.index+'"]')?.focus()
    }
    last=performance.now()
    render()
  }
  function cycleGroup(delta){
    const count=groups(s.stage).length
    scan((recon.index+delta+count)%count)
  }
  function close(){
    if(recon)return scan(null)
    if(menu==='mission'&&backTo){
      const dest=backTo
      backTo=''
      dialog(dest)
    }else if(ended())dialog(s.phase)
    else if(menu)dialog('')
    else if(sel)command()
    else dialog('pause')
  }
  function reset(stage=s.stage){
    script=null
    training=false
    hud.cutin()
    show('coach',false)
    const rebuild=stage!==s.stage
    s=createState(seed,{...config,stage})
    record=battleRecord(s)
    sel=point=null
    backTo=''
    preview=false
    speed=1
    accumulator=0
    view.clear()
    dialog('')
    if(rebuild)layout()
    else command()
  }
  function finish(){
    if(!training&&s.stars>settings.best[s.stage]){
      settings.best[s.stage]=s.stars
      save()
    }
    sel=point=null
    render()
    audio.play(s.phase)
    dialog(s.phase)
  }
  function takeover(){
    if(!script)return
    script=null
    show('coach',false)
    hud.notify('已接管演习 · 本局不计星级')
    refresh()
    focusField()
  }
  function demonstrate(){
    while(script?.length && script[0].tick===s.tick && !ended()){
      const {command:order,note}=script.shift()
      if(!action(order)) {
        // A creator may have tuned the budget, timing or map since recording.
        takeover()
        hud.notify('演习指令已不适用，请接管布防')
        break
      }
      if(note)$('lesson').textContent=note
    }
  }
  function beginExercise(){
    reset()
    script=exercise(s.stage)
    training=true
    show('coach',true)
    demonstrate()
    start()
  }
  function action(event){
    const before=s
    s=step(before,event)
    if(s===before)return false
    record.update(s.events)
    view.events(s,before)
    const mark=before.crew.length!==s.crew.length||before.gate!==s.gate||before.gateLocked!==s.gateLocked
    for(const e of s.events){
      audio.play(e.type,e.src??e.id)
      if(e.type==='skill')hud.cutin(e.id)
      if(e.type==='wave')hud.notify('第 '+(s.wave+1)+' 波 · 回潮闸恢复',1250)
      if(e.type==='leak')hud.notify('信标受损　−'+e.loss,1300)
      if(e.type==='ready'&&s.stage===0&&e.id===1&&!s.casts&&!training&&!settings.best[0])hud.notify('点击亮起的头像释放技能',1850)
      if(e.type==='fallen')hud.notify(CREW[e.id].name+' 撤离，等待再部署')
      if(e.type==='boss')hud.notify('首领出现 · 渊冠',2300)
      if(e.type==='rage')hud.notify('渊冠蓄力 · 即将冲击周围队员')
    }
    if(mark)hud.mark(s,sel,point)
    if(ended())finish()
    else if(s.wave!==before.wave)updateMix()
    return true
  }
  function start(){
    if(s.phase!=='prep'||menu||sel)return
    action('start')
    audio.play('start')
    updateMix()
    refresh()
    focusField()
    last=performance.now()
  }
  function reject(text){audio.play('notYet');hud.notify(text,1550)}
  function select(id,keyboard=false) {
    if(ended()||menu)return false
    if(sel?.id===id){command();return false}
    const u=s.crew.find(a=>a.id===id),op=CREW[id]
    if(!u){
      if(s.cool[id])return reject('还需 '+Math.ceil(s.cool[id]/HZ)+' 秒可再部署')
      if(s.crew.length===STAGES[s.stage].cap)return reject('已达到部署上限，可先撤回一名队员')
      if(op.cost>s.dp)return reject('费用不足 · 还需 '+(op.cost-s.dp)+' 点')
    }
    audio.play('select')
    const hint=suggestion(s)
    const first=()=>hint?.id===id&&canDeploy(s,id,hint.x,hint.y)?hint:
      view.geometry.cells.find(a=>canDeploy(s,id,a.x,a.y))
    const cursor=keyboard&&!u?first():null
    command({id,dir:u?.dir??2},cursor)
    takeover()
    return true
  }
  function openGate(x,y){
    if(s.gateLocked)return reject('本波已锁定，下一波可换闸')
    if(!action({type:'gate',x,y}))return
    takeover()
    hud.notify('回潮闸已开 · 普通地面海兽退回两格')
    refresh()
    render()
  }
  function choose(x,y){
    if(STAGES[s.stage].grid[y][x]==='T'){
      if(sel)return reject('回潮闸上不能驻守，取消选人后可开闸')
      return openGate(x,y)
    }
    const occupied=s.crew.find(u=>u.x===x&&u.y===y)
    if(!sel){
      if(occupied)select(occupied.id)
      else reject('先选择下方队员')
      return
    }
    if(s.crew.some(u=>u.id===sel.id)){
      if(occupied&&occupied.id!==sel.id)select(occupied.id)
      else command()
      return
    }
    if(!canDeploy(s,sel.id,x,y)){
      reject(occupied?'此处已有队员':CREW[sel.id].block?'请选浅色地面':'请选木质高台')
      return
    }
    audio.play('select')
    command({...sel,cell:{x,y}})
  }
  function confirm(dir){
    if(!sel?.cell)return
    const {x,y}=sel.cell
    const ok=action({type:sel.turn?'face':'deploy',id:sel.id,x,y,dir})
    if(ok)command()
    else reject('无法在这里部署')
  }
  function cast(){
    if(!sel||s.phase!=='run'||sel.cell)return
    const id=sel.id
    if(!action({type:'skill',id}))return reject('技能正在充能')
    if(!ended()){
      command()
    }
  }
  function faster(){
    speed=speed%3+1
    audio.play('select')
    refresh()
  }
  function mute(){
    if(!settings.music&&!settings.sound){
      settings.music=settings.sound=true
      settings.muted=false
    }else settings.muted=!settings.muted
    applySettings()
    save()
    audio.play('select')
  }

  // Click and drag share the same placement/confirmation functions. Put pointer
  // capture on the board so hiding the card tray cannot lose an active drag.
  function at(x,y){
    const b=document.elementFromPoint(x,y)?.closest('.cell')
    return b?{x:+b.dataset.x,y:+b.dataset.y}:null
  }
  function dirAt(dx,dy){
    return view.geometry.dirLogic(Math.abs(dx)>Math.abs(dy)?(dx>0?0:2):(dy>0?1:3))
  }
  function previewDir(dir) {
    if(!sel?.cell||sel.dir===dir)return
    sel.dir=dir
    hud.placeRose(view.geometry,sel)
    render()
  }
  const game=$('game')
  // The feet can be a full cell below the face. Resolve a body hit before
  // the ground below it, but leave every open cell usable during placement.
  function hitActor(x,y){
    let match,front=-Infinity
    const g=view.geometry
    for(const u of s.crew){
      const p=g.world(u.x,u.y,g.height(u.x,u.y))
      const dx=(x-p.x)/p.scale,dy=(y-p.y)/p.scale
      if(dy<-.99||dy>.14||Math.abs(dx)>.29)continue
      const foot=g.world(u.x,u.y).y
      if(foot>front){front=foot;match=u}
    }
    return match
  }
  game.addEventListener('pointerdown',e=>{
    if(e.button!==0||menu||!e.isPrimary)return
    suppress=false
    const card=e.target.closest('.card')
    const origin=e.target.closest('#squares,#rose')
    const mode=card?'card':sel?.cell&&origin?'aim':sel&&!sel.cell&&origin&&!s.crew.some(u=>u.id===sel.id)?'cell':''
    if(!mode)return
    drag={pid:e.pointerId,mode,id:card?+card.dataset.unit:-1,x:e.clientX,y:e.clientY,moved:false,from:at(e.clientX,e.clientY)}
  })
  game.addEventListener('pointermove',e=>{
    if(!drag||drag.pid!==e.pointerId)return
    const dx=e.clientX-drag.x,dy=e.clientY-drag.y
    if(!drag.moved){
      if(Math.hypot(dx,dy)<10)return
      game.setPointerCapture(e.pointerId)
      drag.moved=true
      suppress=true
      if(drag.mode==='card'&&!select(drag.id)){drag=null;return}
      if(drag.mode==='cell'&&drag.from&&canDeploy(s,sel.id,drag.from.x,drag.from.y)){
        choose(drag.from.x,drag.from.y)
        drag.mode='aim'
      }
    }
    if(drag.mode==='aim')previewDir(dirAt(dx,dy))
    else {
      const target=at(e.clientX,e.clientY)
      if(target?.x!==point?.x||target?.y!==point?.y){
        point=target
        hud.mark(s,sel,point)
      }
    }
  })
  game.addEventListener('pointerup',e=>{
    if(!drag||drag.pid!==e.pointerId)return
    const d=drag
    drag=null
    if(!d.moved)return
    if(d.mode==='aim'){
      if(Math.hypot(e.clientX-d.x,e.clientY-d.y)>21)confirm(dirAt(e.clientX-d.x,e.clientY-d.y))
    }else{
      const target=at(e.clientX,e.clientY)
      if(target&&sel&&!s.crew.some(u=>u.id===sel.id))choose(target.x,target.y)
      else if(!target)command()
    }
  })
  game.addEventListener('pointercancel',()=>{if(drag?.moved)command();drag=null})
  game.addEventListener('contextmenu',e=>{e.preventDefault();if(sel)command()})
  $('rose').addEventListener('pointerover',e=>{
    const b=e.target.closest('.dir')
    if(b)previewDir(+b.dataset.dir)
  })
  document.addEventListener('pointerdown',audio.unlock,{capture:true})
  game.addEventListener('click',e=>{
    if(suppress&&e.detail){suppress=false;return}
    const b=e.target.closest('button')
    if(menu||ended())return
    // Pointer actions return shortcuts to the field. Tab still focuses buttons.
    if(e.detail&&b)focusField()
    if(!sel&&e.detail&&e.target.closest('#squares')&&!b?.hasAttribute('data-gate')){
      const u=hitActor(e.clientX,e.clientY)
      if(u)return select(u.id)
    }
    if(!b){if(sel)command();return}
    if(b.classList.contains('card'))return select(+b.dataset.unit)
    if(b.classList.contains('cell'))return choose(+b.dataset.x,+b.dataset.y)
    if(b.classList.contains('dir'))return confirm(+b.dataset.dir)
    switch(b.id){
      case 'takeover':takeover();break
      case 'forecast':dialog('intel');break
      case 'help':case 'mission':case 'intel':case 'pause':dialog(b.id);break
      case 'start':start();break
      case 'mute':mute();break
      case 'speed':faster();break
      case 'cast':cast();break
      case 'preview':preview=!preview;refresh();render();break
      case 'cancel':command();break
      case 'back-cell':command({id:sel.id,dir:sel.dir});break
      case 'turn':{
        const u=s.crew.find(u=>u.id===sel.id)
        if(u)command({...sel,turn:true,cell:{x:u.x,y:u.y}})
        break
      }
      case 'retreat':
        if(action({type:'recall',id:sel.id}))command()
        break
    }
  })
  $('dialog').addEventListener('cancel',e=>{e.preventDefault();close()})
  $('dialog').addEventListener('click',e=>{
    const b=e.target.closest('button')
    if(!b){if(e.target===$('dialog')&&!ended())close();return}
    audio.play('select')
    if(b.dataset.group!=null)return scan(+b.dataset.group)
    if(b.dataset.level!=null)return reset(+b.dataset.level)
    if(b.dataset.setting){
      const key=b.dataset.setting
      settings[key]=!settings[key]
      if(key!=='less'&&settings[key])settings.muted=false
      applySettings()
      save()
      b.setAttribute('aria-pressed',String(settings[key]))
      b.lastElementChild.textContent=settings[key]?'开':'关'
      return
    }
    switch(b.id){
      case 'back-intel':scan(null);break
      case 'back-field':dialog('');break
      case 'prev-group':cycleGroup(-1);break
      case 'next-group':cycleGroup(1);break
      case 'exercise':beginExercise();break
      case 'retry':reset();break
      case 'levels':backTo=menu;dialog('mission');break
      case 'next-stage':reset(s.stage+1);break
      case 'dismiss':case 'close-menu':close();break
    }
  })

  function move(dir) {
    const g=view.geometry
    if(sel?.cell)return confirm(dir)
    if(!sel||s.crew.some(u=>u.id===sel.id))return
    const options=g.cells.filter(c=>canDeploy(s,sel.id,c.x,c.y))
    const [dx,dy]=DIR[dir]
    const weight=c=>{
      const x=c.x-point.x,y=c.y-point.y
      return x*dx+y*dy+Math.abs(x*dy-y*dx)*2.4
    }
    point=point?options.filter(c=>(c.x-point.x)*dx+(c.y-point.y)*dy>0)
      .sort((a,b)=>weight(a)-weight(b))[0]||point:options[0]
    hud.mark(s,sel,point)
  }
  document.addEventListener('keydown',e=>{
    if(e.ctrlKey||e.altKey||e.metaKey)return
    if(menu){
      if(recon&&['ArrowLeft','ArrowRight'].includes(e.key)){
        e.preventDefault()
        cycleGroup(e.key==='ArrowLeft'?-1:1)
      }
      if(menu==='pause'&&e.code==='Space'&&!e.repeat){e.preventDefault();close()}
      return
    }
    audio.unlock()
    if(e.repeat&&!e.key.startsWith('Arrow'))return
    const dir=['ArrowRight','ArrowDown','ArrowLeft','ArrowUp'].indexOf(e.key)
    if((e.code==='Space'||e.code==='Enter')&&e.target.closest('button'))return
    if(dir!==-1)move(view.geometry.dirLogic(dir))
    else if(/^[1-6]$/.test(e.key))select(Number(e.key)-1,true)
    else switch(e.code){
      case 'Escape':close();break
      case 'KeyE':cast();break
      case 'KeyG':{
        if(sel)break
        const gate=view.geometry.cells.find(a=>a.ch==='T'&&(a.x!==s.gate?.x||a.y!==s.gate?.y))
        if(gate)openGate(gate.x,gate.y)
        break
      }
      case 'KeyM':mute();break
      case 'KeyF':faster();break
      case 'Space':if(sel)command();else if(s.phase==='prep')start();else dialog('pause');break
      case 'Enter':if(sel?.cell)confirm(sel.dir);else if(point)choose(point.x,point.y);else if(!sel)start();break
      default:return
    }
    e.preventDefault()
  })

  function frame(now){
    requestAnimationFrame(frame)
    if(document.hidden||menu&&!recon)return
    if(now-prevFrame<(active()?13:30))return
    prevFrame=now
    const dt=clamp((now-last)/1000,0,.5)
    last=now
    if(active()){
      accumulator+=dt*speed*HZ
      const changed=accumulator>=1
      while(accumulator>=1&&active()){
        accumulator--
        action('tick')
        if(script)demonstrate()
      }
      if(changed)refresh()
    }
    render(sel&&!recon?0:dt)
  }
  addEventListener('resize',()=>{
    cancelAnimationFrame(pendingResize)
    pendingResize=requestAnimationFrame(layout)
  })
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden&&s.phase==='run'&&!menu)dialog('pause')
    last=performance.now()
  })

  // Ruojing's live tuning, observation and regression contracts. All commands
  // above go through the same pure step function exposed to the rule runner.
  window.__ruojingSetTuning=(id,value)=>{
    const p=assets.tuning.parameters.find(a=>a.id===id)
    if(!p||!Number.isFinite(value)||value<p.min||value>p.max||(value-p.min)%p.step!==0)return
    if(config[id]===value)return value
    config[id]=value
    if(s.phase==='prep')reset()
    else hud.notify('已更新参数 · 重新部署后生效')
    return value
  }
  window.__ruojingRules={createState,step}
  window.__ruojingInspect=()=>({
    phase:s.phase,screen:recon?'recon':menu||s.phase,stage:s.stage,tick:s.tick,wave:s.wave+1,kills:s.kills,total:s.total,
    recon:recon?{kind:recon.kind,wave:recon.wave+1,count:recon.entries.length,lanes:[...recon.lanes]}:null,
    dp:s.dp,life:s.life,escapes:s.escaped,stars:s.stars,casts:s.casts,fallen:s.fallen,spawned:s.spawned,
    gate:s.gate&&{...s.gate},gateLocked:s.gateLocked,swept:s.swept,
    count:s.crew.length,crew:s.crew.map(u=>({...u})),cool:[...s.cool],enemies:s.foes.length,
    selected:sel?.id??-1,aim:!!sel?.cell,paused:!!(menu||sel),speed,preview,portrait:view.geometry.tall,
    best:[...settings.best],training,auto:!!script,muted:settings.muted,music:settings.music,sound:settings.sound,motion:!settings.less,
    performance:record.rows().map(row=>({...row})),
  })
  window.__ruojingSelfTests=()=>[
    {name:'每个岗位只部署一次',passed:new Set(s.crew.map(a=>a.id)).size===s.crew.length},
    {name:'地形与职业匹配',passed:s.crew.every(a=>STAGES[s.stage].grid[a.y][a.x]===(CREW[a.id].block?'#':'+'))},
    {name:'未超过部署和费用上限',passed:s.crew.length<=STAGES[s.stage].cap&&s.dp>=0&&s.dp<=99},
    {name:'进场数量与去向一致',passed:s.spawned===s.kills+s.escaped+s.foes.length},
    {name:'回潮闸只作用于普通地面海兽',passed:s.foes.every(e=>!e.swept||!['ray','crown'].includes(e.kind))},
    {name:'失守后耐久归零',passed:(s.phase==='lost')===(s.life===0)},
  ]
  layout()
  show('loading',false)
  window.__ruojingReady=true
  requestAnimationFrame(frame)
}

load().then(boot).catch(error=>{
  $('loading').lastElementChild.textContent='资源未加载，请从若境试玩入口或本地 Web 服务打开。'
  console.error(error)
})
