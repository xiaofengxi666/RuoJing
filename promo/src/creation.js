import {ctx,ink,paper,acid,lilac,red,cream,ice,tau,mix,at,ease,out,step,go,pop,pulse,jitter,images,footage,local,color,box,clip,shade,dot,line,path,text,headline,sticker,crop,grid,glint,icon,cursor} from './design.js'

const trinkets = [
  ['pad',338,249,348,-.27],['star',828,160,183,.18],['gem',1225,221,248,.35],['wizard',1606,218,254,.1],
  ['tree',212,677,320,-.18],['heart',468,867,229,.22],['coin',1363,865,213,-.2],['chest',1680,749,301,.19],
]
export function logo(left,top,scale) {
  local(left,top,scale,0,()=>{
    sticker('logo',-487,-4,205,-.06)
    text('若境',-369,0,167,paper,900,'left','Ruojing',-9)
    text('RuoJing',-2,8,166,paper,600,'left','Segoe UI',-8)
  })
}
function burst(time,ending=false) {
  for (const [index,prop] of trinkets.entries()) {
    const [object,left,top,width,rotation] = prop
    const arrive = pop(time,.085*index,.085*index+1.47)
    const leave = ending?step(time,4.54,7.5+index*.15):step(time,4.91,6.17)
    const ratio = (.33+.67*arrive)*(1+leave*.65)
    const drift = 18*Math.sin(time*.85+index*1.29)
    const posX=960+(left-960)*ratio+drift, posY=540+(top-540)*ratio+18*Math.cos(index*.73+time)
    const size=width*arrive*(ending?1:.99)*(1-leave*.7)
    sticker(object,posX,posY,size,rotation+.11*Math.sin(time*.95+index*.54)+(1-arrive)*1.36+leave*.89,1-leave)
  }
  for(let index=0;index<19;index++) {
    const amount=pop(time,.23+jitter(index)*1.1,2.22)* (1-step(time,4.8,ending?7.6:6))
    const theta = index/19*tau +time*.054
    glint(960+Math.cos(theta)*(808+75*jitter(index+8)),540+Math.sin(theta)*(395+105*jitter(index+28)),amount*(10+jitter(index+6)*17)*(.87+.27*Math.sin(time*2.37+index)),[acid,lilac,cream][index%3],theta*.45)
  }
}
export async function opening(time) {
  grid(time)
  if(time<2.33) {
    const enter=pop(time,-.16,.87),exit=step(time,1.65,2.33)
    const scale=enter*(1-exit*.98)
    const frame=await footage('spirit',mix(7,75,go(time,0,2.25)))
    const grad=ctx.createRadialGradient(960,540,1,960,540,506)
    grad.addColorStop(0,'#5b45ce7f');grad.addColorStop(1,'#3a287500');color(grad)
    local(960,540,Math.max(.001,scale),-.12+.055*time,()=>{
      ctx.beginPath();ctx.ellipse(0,5,575,155,-.25,0,tau);ctx.strokeStyle='#c7b9ff66';ctx.lineWidth=2.6;ctx.stroke()
      glint(Math.cos(time*2.6)*561,Math.sin(time*2.6)*150-Math.cos(time*2.6)*140,38,acid,time*.62)
      sticker(frame,0,-12,797+time*34)
      glint(-338,142,34,lilac,-time*.4);glint(349,-189,46,paper,time*.54)
    })
  }
  if(time>=1.89) {
    burst(time-2)
    const exit=step(time,7.47,8)
    local(960,544,1-.47*exit,0,()=>{
      logo(0,-30,.98*pop(time,1.9,3.05))
      local(0,153,go(time,2.55,3.42),0,()=>{
        box(-240,-37,480,74,42,null,'#9b97ac',2)
        text('AI 游戏创作工作室',0,-1,38,paper,600,'center','Ruojing',3)
      })
    },1-exit)
  }
}
export function closing(time) {
  grid(time)
  burst(time-182,true)
  local(960,540,pop(time,181.93,183.35),0,()=>{
    logo(0,-44,1.02)
    const fade=go(time,183,184.25)
    local(0,132+32*(1-fade),1,0,()=>{
      text('AI 游戏创作工作室',0,0,45,lilac,700,'center','Ruojing',3)
      text('atomgit.com/xiaofengxi/RuoJing',0,159,39,'#e3dff4',500,'center','Segoe UI',.8)
    },fade)
  })
  for(let index=0;index<30;index++) {
    const progress=at(time,184.1+jitter(index)*1.75,189.3+jitter(42+index))
    const angle=tau*(index/30 +.08*progress)
    const scale=.4+1.13*progress
    const left=960+Math.cos(angle)*1370*scale, top=540+Math.sin(angle)*827*scale
    const clear=step(Math.max(Math.abs(left-960)/741,Math.abs(top-540)/417),.87,1.06)
    if (progress>0 && progress<1) sticker(['star','gem','heart','coin','pad'][index%5],left,top,(48+104*jitter(index+42))*Math.sin(progress*Math.PI),index+progress*4,.97*clear)
  }
  local(0,0,1,0,()=>color(ink),step(time,191.25,192))
}

function attachment(kind,left,top,scale,angle) {
  local(left,top,scale,angle,()=>{
    shade(()=>box(-192,-136,384,272,32,paper),31,15,'#07041470')
    clip(-181,-125,362,250,23,()=>{
      if(kind==='wizard') {
        box(-181,-125,362,250,0,lilac)
        sticker('wizard',4,87,313)
        glint(-120,-47,23);glint(115,54,17,acid)
      } else crop('village',-181,-125,362,250)
    })
  })
}
function chip(copy,left,top,type) {
  box(left,top-30,214,60,30,'#2b2838','#565267',1.5)
  icon(type,left+35,top,32,lilac)
  text(copy,left+66,top,30,'#edeaf7',500,'left')
  icon('down',left+183,top,29,'#c3bdd9')
}
export function idea(time) {
  const flip=time>=18
  if(flip) grid(time); else color(acid)
  const tone=flip?acid:ink
  const move=step(time,10.62,11.8), end=step(time,27.34,28)
  headline('一个点子',mix(960,524,move)-end*1290,mix(534,186,move),mix(423,274,move),tone,at(time,8,9.35),.86)
  const art=go(time,11.15,12.47)
  headline('两张图',1473+end*940,900+265*(1-art),276,tone,art,.86)
  if(time<11.22) {
    const offset = 1-step(time,10.44,11.22)
    sticker('star',1644,261,179*pop(time,9.15,10.21)*offset,.33+time*.21)
  }
  const bar=pop(time,11.54,12.83)
  const zoom=step(time,17.55,19.4)
  const cameraScale=(.86+.202*zoom)*bar*(1-.14*pulse(time,27.01,.39))
  const shotY=542+end*720
  local(960,shotY,cameraScale,-.022*(1-bar),()=>{
    const ready=at(time,17.24,17.61)
    const high=351 + zoom*52
    shade(()=>box(-806,-high/2,1612,high,48,'#1a1921',flip?'#746c91':'#211e26',3),48,21,'#00000038')
    if(time<15.76) text('描述你想玩的游戏…',-748,-75,48,'#96929f',500,'left')
    for (const [index,copy] of ['风车营地.webp','小法师.png'].entries()) {
      const show=index===0?15.62:17.52
      const edge=index===0?-750:-363
      local(edge,-119,pop(time,show,show+.47),0,()=>{
        box(0,-35,index?303:363,70,15,'#35323f')
        clip(9,-26,56,52,7,()=>{
          if(index){box(9,-26,56,52,0,lilac);sticker('wizard',37,13,54)}
          else crop('village',9,-26,56,52)
        })
        text(copy,82,0,31,paper,500,'left');icon('close',index?270:330,0,26,'#aba5bb')
      })
    }
    const copy='做个 3D 冒险游戏，让小法师用魔法点亮草甸上的石灯。'
    const typing=copy.slice(0,Math.floor(at(time,18.25,24.58)*copy.length))
    const measured=text(typing,-748,-3,53,paper,500,'left')
    if (ready && (time<24.64 || time%1<.62)) box(-745+measured,-36,4,66,1,lilac)
    icon('plus',-725,124,46);chip('专家团',-655,124,'user')
    text('HTML5 · 3D',-394,124,32,'#c1bcd0',500,'left')
    local(610,124,1-.1*pulse(time,26.87,.34),0,()=>{
      box(-140,-45,280,90,24,time>26.7?acid:(typing.length?lilac:'#3d3949'))
      icon('arrow',-88,0,43,typing.length?ink:'#a39daf')
      text('开始制作',28,0,38,typing.length?ink:'#a39daf',800)
    })
  },1-end)
  if(time>12.65 && time<18.38) {
    const shown=pop(time,12.71,13.79)
    const first=step(time,13.81,15.79),second=step(time,16.02,17.74)
    const left1=mix(1336,443,first),top1=mix(226,444,first)-120*Math.sin(first*Math.PI)
    const left2=mix(592,714,second),top2=mix(865,438,second)
    attachment('village',left1,top1,shown*(1-step(time,15.45,15.88)),.1-first*.25)
    attachment('wizard',left2,top2,pop(time,13.52,14.53)*(1-step(time,17.32,17.82)),-.105+second*.18)
    const handover=step(time,15.67,16.1)
    cursor(mix(left1,left2,handover)+20,mix(top1,top2,handover)-32,shown*1.42*(1-go(time,17.77,18.32)),'hand',pulse(time,13.75)+pulse(time,15.93))
  }
  if(time>24.5 && time<27.68) {
    const choose=step(time,24.58,26.82)
    cursor(1990-340*choose,984-311*choose-83*Math.sin(choose*Math.PI),1.52*(1-step(time,27.19,27.6)),'arrow',pulse(time,26.91,.39))
  }
}

const agents=[
  ['游戏策划','定下通关规则','DESIGN','coin',lilac,-.108],
  ['美术设计','搭起风车营地','ART','tree',red,.073],
  ['Web 工程师','写好施法逻辑','CODE','gem',cream,-.043],
  ['试玩 QA','检查石灯能否点亮','TEST','pad',acid,.102],
]
export function experts(time) {
  grid(time)
  const settle=step(time,30.72,32.1)
  const leave=step(time,42.97,44)
  local(960,537-371*settle-335*leave,mix(1,.42,settle),0,()=>{
    headline('召集',-552,2,296,paper,at(time,28,28.84),.83)
    text('AI',-148,3,318,lilac,400,'center','Poster')
    headline('专家团',370,2,296,acid,at(time,28.55,29.45),.83)
  })
  for (let index=0;index<4;index++) {
    const [role,brief,english,art,tint,rotation]=agents[index]
    const show=pop(time,30.95+index*.25,32.38+index*.25)
    const act=32.87+index*2
    const focused=step(time,act-.42,act+.36)-step(time,act+1.23,act+1.92)
    const join=step(time,41.5,42.79)
    const left=mix(316+index*430,960,join)
    const top=592+780*(1-show)-45*focused+Math.cos(time*1.34+index)*9+leave*902
    local(left,top,(.974+.083*focused)*(1-.28*join),rotation*(1-focused*.97)+join*(index-1.5)*.09,()=>{
      shade(()=>box(-195,-245,390,490,35,tint,ink,7),21,10)
      text(english,-154,-182,57,ink,400,'left','Poster')
      if (time<=act+.38) icon(['rule','pen','code','play'][index],139,-181,52,ink)
      sticker(art,0,-37,221+focused*45,-rotation+.12*Math.sin(time*1.2+index))
      text(role,0,101,50,ink,900)
      text(brief,0,178,32,ink,600)
      if(time>act+.38) {
        local(157,-219,pop(time,act+.38,act+.92),0,()=>{dot(0,0,38,paper,ink,5);icon('tick',0,0,39,ink)})
      }
    })
  }
  if(time>32 && time<41.55) {
    const amount=go(time,32,33.2)*(1-step(time,40.48,41.5))
    const position=[33.6,35.6,37.6].reduce((sum,start)=>sum+step(time,start+.45,start+1.69),0)
    cursor(455+430*position,483+49*Math.cos(time*Math.PI)-34*Math.sin(position*Math.PI),1.16*amount,'hand',pulse((time-33.3)%2,0,.48))
  }
}

function cord(from,to,progress,tint) {
  const points=Array.from({length:75},(_,index)=>{
    const pct=index/74
    return [mix(from[0],to[0],pct+.062*Math.sin(pct*tau)),mix(from[1],to[1],ease(pct))]
  })
  line(points,tint,8,progress)
  dot(...from,12,tint,ink,4)
  if (progress>0) dot(...points[Math.floor(progress*74)],12,paper,tint,5)
}
function node(left,top,title,symbol,tint,show,draw,width=412,height=248) {
  local(left,top,show,0,()=>{
    const edge=-width/2,head=-height/2
    shade(()=>box(edge,head,width,height,26,'#201f2a',tint,3),24,10)
    icon(symbol,edge+44,head+46,37,tint)
    text(title,edge+81,head+46,34,tint,700,'left')
    line([[edge+25,head+89],[-edge-25,head+89]],'#464253',2)
    draw()
  })
}
export function rules(time) {
  grid(time)
  const appear=step(time,45.94,47.14)
  const plunge=step(time,54.66,56.1)
  local(960,543-398*appear-354*plunge,1-.61*appear,0,()=>{
    headline(time<46.85?'规则由你定':'规则画布',0,0,378,acid,at(time,44,45.19),.875)
  })
  const scale=1+plunge*3.76
  local(960-536*plunge*scale,540-104*plunge*scale,scale,0,()=>{
    ctx.translate(-960,-540)
    const unit=go(time,46.2,47.47)
    for(let left=31;left<1920;left+=54) for(let top=260;top<1080;top+=54) dot(left,top,2.42*unit,'#85809c68')
    const count=3+Math.floor(at(time,48.05,51.05)*3.02)
    node(347,431,'角色','user',lilac,pop(time,46.18,47.43),()=>{
      sticker('wizard',-114,51,105,-.05);text('见习法师',53,46,45,paper,800)
    })
    node(347,778,'数值','rule',ice,pop(time,46.57,47.82),()=>{
      text('石灯数量',-169,43,35,paper,600,'left')
      text(String(count),45,42,69,ice,400,'center','Poster')
      local(132,42,1-.2*pulse((time-48.96)%1,0,.34),0,()=>{box(-33,-33,66,66,16,ice);icon('plus',0,0,39,ink)})
    })
    node(931,606,'通关条件','flag',acid,pop(time,47.18,48.54),()=>{
      text(`点亮 ${count} 盏石灯`,0,5,47,paper,800)
      for(let serial=0;serial<6;serial++){
        const left=-155+62*serial
        if(serial<count) glint(left,91,28,acid);else dot(left,91,7,'#686579')
      }
    },442,326)
    node(1496,606,'游戏','play',lilac,pop(time,47.46,48.78),()=>{
      clip(-207,-78,414,233,16,()=>crop('aerial',-207,-78,414,233))
      local(0,38,1-step(time,54.57,55.57),0,()=>{dot(0,0,54,acid);icon('play',4,0,53,ink)})
    },456,364)
    if(time>47.43){
      cord([553,431],[710,540],go(time,47.43,48.76),lilac)
      cord([553,778],[710,672],go(time,51.64,52.8),ice)
      cord([1152,606],[1268,606],go(time,52.55,53.76),acid)
    }
    if (time>47.73 && time<54.93) {
      const arrive=go(time,47.73,48.94),travel=step(time,51.26,54.29)
      cursor(mix(484,1494,travel),mix(827,642,travel)+363*(1-arrive)-195*Math.sin(travel*Math.PI),1.24*(1-step(time,54.42,54.92)),'arrow',pulse(time,48.94)+pulse(time,49.94)+pulse(time,50.94)+pulse(time,54.29))
    }
  })
}
