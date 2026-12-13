import {ctx,ink,paper,acid,lilac,red,cream,ice,tau,clamp,mix,at,ease,out,step,go,pop,pulse,images,footage,local,color,box,clip,shade,dot,line,path,text,headline,sticker,crop,grid,glint,icon,cursor} from './design.js'
import star from '/fx/star-bloom.ts'
import crystal from '/fx/moon-crystal.ts'
import aura from '/fx/spirit-aura.ts'
import sky from '/fx/constellation-seal.ts'

const gold=['#281723','#58314a','#895155','#c58b5b','#e9bd78','#ffe3a8','#fffae5']
function effect(module, time, left, top, scale, palette=module.meta.palette) {
  if(time<0 || time>=module.meta.duration) return
  local(left,top,scale,0,()=>module.draw(ctx,time,{palette,seed:622}))
}
export function magicTitle(time) {
  color(lilac)
  const intro = pop(time,64.62,65.76)
  const first = step(time,64.82,65.85)
  headline('让魔法',960-148*first,540-154*first,346,ink,at(time,64,64.82),.92)
  headline('亮起来',1056,720,346,ink,at(time,64.97,65.93),.92)
  local(1494,311,Math.max(.01,intro),.28+.12*Math.sin(time*2),()=>{
    glint(0,0,199,acid)
    glint(0,0,115,ink)
    glint(157,-106,50,paper)
    glint(-121,144,38,paper)
  })
  glint(402,755,99*intro,paper,time*.35)
  effect(star,(time-66.47)*.5,1480,312,4.2)
}
export function workshop(time) {
  grid(time)
  const enter=go(time,68,69.09)
  const exit=step(time,78.76,80)
  const switchFx=time>=69.97
  const swap=time>=73.98
  const panelScale=1+.022*Math.sin((time-68)*.6)+exit*.84
  local(960+exit*51,540+490*(1-enter),panelScale,0,()=>{
    ctx.translate(-960,-540)
    box(123,92,1674,891,51,'#171620','#423c56',3)
    sticker('logo',210,174,79)
    text('特效工作台',277,174,49,paper,800,'left')
    text('2D 特效',559,177,34,lilac,600,'left')
    dot(1513,175,10,acid)
    text('实时预览',1619,174,34,paper,600)
    line([[174,240],[1745,240]],'#3b3749',2)
    const choices=[[crystal,'月晶拾取',.35],[star,'星芒绽放',.4],[aura,'灵焰斗气',.8],[sky,'星图回响',1.18]]
    for (const [index,[module,copy,phase]] of choices.entries()) {
      const top=346+158*index
      const active=index===Number(switchFx)
      box(176,top-66,399,132,26,active?'#373148':'#1e1d29',active?lilac:'#2d2b39',active?3:1)
      effect(module,phase+.055*Math.sin(time*1.78),256,top+(index===2?46:0),index===2?.57:.8)
      text(copy,352,top,35,active?paper:'#b9b6c9',700,'left')
    }
    box(605,279,651,646,28,'#0b0a14','#393547',2)
    for (let index=0;index<7;index++) {
      const radius=47*index+5
      dot(931,569,radius,null,'#9980cc16',1.8)
    }
    text(switchFx?'星芒绽放':'月晶拾取',658,337,32,'#aba7c8',600,'left')
    const localTime = switchFx ? (time-69.97)%2.02 : (time-68)%2.02
    if (!switchFx) effect(crystal,.15+.43*localTime,931,571,3.15)
    else {
      effect(star,Math.min(.96,localTime*.48),931,567,3.8,swap?gold:undefined)
      glint(931,567,18+7*Math.cos(time*4),swap?'#fff3ce':'#ccb4ff',time*.55)
    }
    line([[687,856],[1193,856]],'#423952',9)
    line([[687,856],[1193,856]],lilac,9,localTime/2.02)
    dot(687+506*localTime/2.02,856,10,paper)
    box(1288,279,452,646,28,'#211f2d')
    text('配色方案',1333,351,37,paper,700,'left')
    for (const [index,tint] of [lilac,ice,'#f7be68'].entries()){
      const left=1382+132*index, selected=index===(swap?2:0)
      dot(left,465,42,tint)
      if (selected) {dot(left,465,52,null,paper,3);icon('tick',left,465,39,ink)}
      text(['月紫','冰蓝','暖金'][index],left,557,29,selected?paper:'#b9b4ca',600)
    }
    text('播放速度',1333,662,32,'#cdc8de',600,'left')
    box(1567,628,130,70,16,'#14131b');text('1×',1617,664,34,paper,600);icon('down',1663,665,24)
    const done=time>=78.52
    local(1514,816,1-.085*pulse(time,78.39,.42),0,()=>{
      box(-191,-53,382,106,24,done?acid:lilac)
      icon(done?'tick':'plus',-144,1,39,ink);text(done?'已加入项目':'加入项目资产',21,0,38,ink,800)
    })
    const enterPointer=go(time,68.56,69.9),pick=step(time,71.27,73.91),save=step(time,75.79,78.28)
    cursor(441+1205*pick-107*save,505+635*(1-enterPointer)-181*Math.sin(pick*Math.PI)-33*pick+351*save,1.34*(1-exit),'arrow',pulse(time,69.87)+pulse(time,73.84)+pulse(time,78.34))
  })
  effect(star,(time-79.31)*.43,960,534,8.2,gold)
}

function scribble(progress) {
  const points=Array.from({length:155},(_,index)=>{
    const phase=index/154
    const theta=phase*Math.PI*2.21-1.88
    return [784+Math.cos(theta)*294-21*Math.sin(theta)+6*Math.cos(theta*4)+phase*13,553+Math.sin(theta)*449+17*Math.sin(theta*3)+phase*7]
  })
  line(points,'#65062181',22,progress)
  line(points,'#ff2949',15,progress)
  return points[Math.floor(progress*154)]
}
export function editTitle(time) {
  color(acid)
  headline('还想改？',1063,525,470,ink,at(time,88,88.81),.95)
  const swipe=step(time,89.29,91.02)
  const edges=Array.from({length:162},(_,index)=>{
    const amount=index/161
    return [202+1510*amount,768-37*Math.sin(amount*3)-41*amount+6*Math.cos(13*amount)]
  })
  line(edges,lilac,35,swipe)
  const tip=edges[Math.floor(swipe*161)]
  cursor(tip[0],tip[1],2.12*pop(time,88.81,89.62)*(1-go(time,91.4,92)),'pencil')
}
function editTools(time) {
  local(1452,932+268*(1-go(time,94.6,95.49)),1,0,()=>{
    shade(()=>box(-324,-52,648,104,26,'#181621f5','#605972',2),38,14)
    box(-303,-37,81,74,15,lilac)
    icon('pen',-263,0,41,ink)
    dot(-156,0,19,null,paper,4)
    box(-73,-18,42,36,5,null,paper,4)
    line([[6,-29],[6,29]],'#504c60',2)
    dot(69,0,26,'#ff2949',paper,3)
    dot(157,0,24,ice)
    icon('undo',257,0,42)
  })
}
export async function annotation(time) {
  if(time<95.16) {
    crop(await footage('look',Math.min(89,(time-92)*28.125)))
  } else crop('before')
  if(time<104.2) {
    const amount=step(time,95.38,97.87)
    const leaving=step(time,103.67,104.2)
    local(0,0,1,0,()=>{
      editTools(time)
      const tip=scribble(amount)
      if (time>94.85 && time<98.59) cursor(tip[0],tip[1],1.51*pop(time,94.84,95.57)*(1-go(time,98.03,98.59)),'pencil')
      const opened=pop(time,97.91,98.84)
      local(1075,531,opened,0,()=>{
        shade(()=>box(0,-70,737,140,33,'#1c1929fa','#968fa6',2),46,18)
        dot(60,0,31,'#ff2849');text('1',60,0,34,paper,900)
        const copy='给她换一套红色装扮。'
        const count=Math.floor(at(time,98.71,101.93)*copy.length)
        const width=text(copy.slice(0,count),118,0,47,paper,600,'left')
        if(time<102.56)box(124+width,-29,4,58,1,lilac)
        local(666,0,1-.18*pulse(time,103.35,.48),0,()=>{box(-45,-45,90,90,23,lilac);icon('arrow',0,0,51,ink)})
      })
      const travel=step(time,101.89,103.29)
      if(time>101.89) cursor(1983-234*travel,854-313*travel,1.46,'arrow',pulse(time,103.35,.44))
    },1-leaving)
  }
  if (time>=104) {
    const progress=step(time,104.09,105.75)*.52 + step(time,106.66,107.79)*.48
    const split=1920*progress
    clip(0,0,split,1080,0,()=>crop('after'))
    if(progress>0 && progress<1){
      line([[split,0],[split,1080]],paper,7)
      dot(split,780,45,paper)
      line([[split-9,766],[split-23,780],[split-9,794]],ink,5)
      line([[split+9,766],[split+23,780],[split+9,794]],ink,5)
      cursor(split,794,1.07,'hand')
    }
    effect(star,(time-104)*.52,795,562,3.9)
  }
}

export function playTitle(time) {
  color(lilac)
  const later=step(time,114.76,115.68)
  headline('现在',960-303*later,519-133*later,341,ink,at(time,114,114.95),.91)
  headline('就能玩',1150,721,337,ink,at(time,115,115.97),.91)
  const appear=pop(time,115.31,116.78)
  sticker('pad',1277,342+15*Math.cos(4*time),553*appear,-.25+.14*Math.sin(time*2))
  glint(1573,192,63*appear,paper,.1);glint(498,765,85*appear,acid,.15)
}
export async function playScreens(time) {
  const frameIndex=at(time,118,126)*124
  const [wide,phone]=await Promise.all([footage('play',frameIndex),footage('phone',frameIndex)])
  grid(time)
  const reveal=step(time,120.27,121.92)
  const leave=step(time,125.29,126.15)
  const left=960-261*reveal
  const width=1920-738*reveal
  local(left-1460*leave,540+33*reveal,1,-.034*reveal,()=>{
    if(reveal) {
      box(-width/2-15,-width*.28125-15,width+30,width*.5625+30,32,lilac)
      local(0,-width*.28125-109,1,0,()=>{
        icon('monitor',-137,0,62,lilac);text('桌面试玩',47,0,58,paper,900)
      },reveal)
    }
    clip(-width/2,-width*.28125,width,width*.5625,23*reveal,()=>crop(wide,-width/2,-width*.28125,width,width*.5625))
  })
  local(2190-629*reveal+729*leave,548,.94+.06*reveal,.072*(1-leave),()=>{
    box(-218,-439,436,878,65,acid)
    clip(-199,-417,398,834,48,()=>crop(phone,-199,-417,398,834))
    box(-67,-415,134,22,20,ink)
    box(-66,388,132,8,4,paper)
  })
  local(1235+945*(1-reveal)+1070*leave,869,1,-.06,()=>{
    box(-145,-52,290,104,53,acid);icon('phone',-90,0,48,ink);text('手机试玩',29,0,42,ink,900)
  })
}
export async function outdoor(time) {
  const frame=await footage('field',50+at(time,126,132)*217)
  crop(frame)
}
