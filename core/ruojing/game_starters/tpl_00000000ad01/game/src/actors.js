// Jointed field puppets. Local origin is the contact point under the feet.
import { pen } from './paint.js'
import { headLayer } from './faces.js'
import { CREW, PULSE } from './rules.js'

const ink = '#101628', white = '#fff9e9', gold = '#ffc547'
const bodies = ['#b8373c','#c4e7ff','#576276','#f2fff8','#573e8d','#ffc04e']
const trims = ['#741f39','#4967b2','#262e46','#138573','#311d59','#b95324']

function leg(c,id,near) {
  const {p,line}=pen(c)
  const lit=CREW[id].color, heavy=id===2
  if (heavy) c.scale(1.28,1)
  p('M-6 -2 L6 -2 L6 11 L4 20 L-5 19 L-7 8Z',
    id===0||id===5 ? '#f6bda8' : line(-5,0,6,0,'#5b6177','#202438'),ink,1.8)
  p('M-7 11 L7 10 L6 23 L8 30 L5 32 L-11 32 Q-15 30 -12 26 L-6 22Z',
    line(-9,14,7,29,'#5e6580','#262d45',ink),ink,2)
  p('M-6 12 L6 11 L5 15 L-6 16Z M-11 27 L-4 24 L-7 27Z',lit)
  p('M-6 19 L1 16 L-4 22Z M-11 29 L5 28 L6 30 L-10 31Z',near?white:'#788391')
  if(heavy)p('M-8 14 L-2 12 L5 15 L3 23 L-6 24Z','#8096ad',ink,1.8)
}

function coat(c,id) {
  const {p,line,oval,star}=pen(c)
  const main=bodies[id], shadow=trims[id], color=CREW[id].color
  const steel=line(-15,0,13,31,'#f3fcff','#97a9c4','#424d74')
  c.save()
  if(id===2)c.scale(1.2,1.02)
  p('M-13 -7 Q-4 -11 12 -6 L17 -1 L14 21 L22 35 L6 39 L-9 34 L-21 33 L-14 16 L-19 5Z',
    line(-13,0,12,20,white,main,shadow),ink,2.8)
  p('M-10 -4 L-8 16 L-17 33 L-6 34 L-2 27 L2 35 L12 38 L3 16 L7 1Z','#202238',ink,1)
  p('M-15 13 L13 15 L15 21 L-16 20Z',ink)
  p('M-7 15 L2 15 L1 19 L-7 19Z',gold)
  p('M-10 24 L-14 30 L-3 31 L-3 33 L-20 32 L-14 21Z M3 21 L12 35 L19 32 L20 35 L8 37Z',steel)
  p('M-17 0 L-20 -12 L-7 -5 L-4 0 L9 -6 L16 -13 L14 0 L-2 11Z',line(-13,-3,9,2,color,shadow,main),ink,2.4)
  p('M-15 -3 L-2 5 L11 -5 L-2 8Z',white)
  star(-2,7,5,gold)
  if(id===2||id===5){
    p('M6 -7 L18 -9 L23 -1 L20 9 L5 8 L4 2Z',steel,ink,2.4)
    p('M9 -5 L15 -6 L20 1 L10 0Z',color)
    p('M7 17 L19 17 L19 27 L6 27Z',ink,'#61697a',1.5)
    p('M8 18 L17 19 L12 22Z',gold)
  } else if(id===3){
    oval(10,23,6,6,white,ink,1.8)
    p('M10 20 V26 M7 23 H13',null,'#fd4869',2.3)
  }
  c.restore()
}

function sleeve(c, id, reach) {
  const {p,line,oval}=pen(c)
  c.save()
  c.rotate(-.18)
  p('M0 -5 Q-9 -8 -13 -2 L-18 6 L-12 11 L-2 7 Q6 4 0 -5Z',
    line(-2,-6,-8,9,white,bodies[id],trims[id]),ink,2.3)
  c.translate(-12,5)
  c.rotate(reach)
  p('M1 -4 L-11 -6 L-14 4 L-1 6Z','#343d54',ink,2)
  p('M-6 -4 L-9 -4 L-10 4 L-7 4Z',CREW[id].color)
  oval(-15,-1,5.5,5,'#292541',ink,1.9)
  c.restore()
}

function relic(c,id,t,k,active) {
  const {p,line,oval,radial,star}=pen(c)
  const color=CREW[id].color
  const steel=line(-10,-15,10,12,white,'#badbff','#6880a8')
  const rim=(d,f=steel,w=2.5)=>p(d,f,ink,w)
  if(id===0){
    c.rotate(.33-k*1.31)
    rim('M8 -2 L12 5 L-9 2 L-12 9 L-18 6 L-16 0 Q-50 -9 -59 -37 L-45 -25 L-13 -12 L-9 -7Z')
    p('M-16 -2 Q-44 -10 -56 -33 L-47 -22 L-14 -9Z',color)
    p('M-18 -5 L-46 -22 L-24 -13 L-14 -11Z M-13 0 L-10 -7 L-3 -5Z',white)
    rim('M-14 -12 L-4 -11 L-11 7 L-16 5Z',gold,1.7)
    p('M-9 -3 L8 1',null,ink,3.4)
  } else if(id===1){
    c.rotate(.18+k*.28)
    p('M-13 -38 L6 -2 L-11 36',null,'#ddfaff',1.3)
    for(const side of [-1,1]){
      c.save()
      c.scale(1,side)
      rim('M1 4 L-8 -6 L-8 -13 L-21 -23 L-14 -41 L-11 -28 L-3 -21 L4 -22 L0 -10 L7 -3Z')
      p('M1 0 L-6 -7 L-5 -15 L-18 -24 L-14 -35 L-13 -24 L-3 -17Z','#318fff')
      p('M-1 -15 L10 -31 L10 -18 L0 -8Z',white,ink,1.7)
      c.restore()
    }
    p('M-28 -2 L21 -2',null,ink,4)
    p('M-35 -2 L-23 -8 L-22 -4 L17 -3 L-22 -1 L-27 3Z',color)
    star(-5,-4,8,white)
  } else if(id===2){
    c.translate(-3+k*5,-3)
    c.rotate(.12-k*.3)
    rim('M-18 -24 L11 -29 L22 -21 L19 17 L5 30 L-15 25 L-22 15Z',steel,3)
    rim('M-13 -20 L8 -24 L16 -18 L13 15 L2 24 L-12 19 L-17 11Z','#242c43',1.8)
    p('M-11 -17 L-2 -12 L7 -20 L11 -15 L1 -4 L-13 -11Z M-10 12 L3 17 L9 10 L8 15 L3 21 L-9 17Z',gold)
    p('M-1 -9 L8 1 L1 13 L-9 2Z',steel,ink,1.8)
    p('M-1 -6 L4 1 L0 7 L-4 2Z',ink)
    for(const x of [-16,16])oval(x,-20,2,2,white,ink,1)
  } else if(id===3 || id===4) {
    c.rotate(.1-k*.45)
    rim('M-3 -24 L2 -24 L3 31 L0 36 L-3 31Z',steel)
    if (id===3){
      rim('M-6 -13 C-31 -25 -17 -45 -9 -43 Q-16 -28 -3 -29 Q4 -36 11 -43 Q18 -22 6 -17 L2 -10Z',white)
      oval(0,-31,10,12,'#127e77',ink,2.4)
      oval(0,-32,8,9,color)
      p('M-1 -37 V-27 M-6 -32 H4',null,white,3.2)
      p('M0 -23 L10 -21 L5 -5 L1 -13 L-10 -9 L-9 -18Z','#fa7369',ink,1.5)
    } else {
      const y=-40+Math.sin(t*2.7)*3
      rim('M0 -12 L-19 -25 L-21 -42 L-11 -30 L0 -28 L16 -38 L10 -20Z',gold)
      c.translate(0,y)
      rim('M-2 -18 L10 -2 L0 14 L-10 1Z','#7547cf')
      p('M-2 -15 L-1 11 L-9 1Z',color)
      star(-2,-2,9,white)
      c.translate(0,-y)
    }
  } else {
    c.rotate(-.18-k*.9)
    rim('M-19 -22 L-5 -18 L7 -11 L5 5 L-22 13 L-33 8 L-37 -10Z',steel)
    rim('M-20 -16 L-8 -7 L-10 4 L-23 11 L-31 5 L-35 -9Z',gold,1.8)
    oval(-23,-2,8,10,ink)
    p('M-19 -12 L-28 -1 L-23 0 L-25 8 L-17 -4 L-23 -4Z',color)
    rim('M-35 -6 L-45 -9 L-46 -18 L-30 -14Z',gold,1.6)
    p('M-4 -7 L1 -6 L-3 3 L-8 3Z',ink)
  }
  if(active || k>.28){
    c.globalCompositeOperation='lighter'
    oval(-9,-9,28,28,radial(-9,-9,28,color+'a8',color+'00'))
    star(-12,-8,6+k*7,white,t*.3)
  }
}

const heads = new Map()
function head(c,id,behind,t,k) {
  const blink=!behind&&k===0&&(t+id*1.7)%(3.7+id*.28)>3.56+id*.28
  const key=id+(behind?10:blink?20:0)
  if (!heads.has(key)) heads.set(key,headLayer(id,behind,blink))
  c.save()
  c.translate(-3-k*3,-26+Math.sin(t*2.5))
  c.rotate((behind ? Math.sin(t*2.5-.8)*.042 : Math.sin(t*1.7)*.019)+.08*k)
  c.scale(.209,.209)
  c.imageSmoothingQuality='high'
  c.drawImage(heads.get(key),-222,-198)
  c.restore()
}

// k is an eased attack phase, recoil accounts for incoming hits.
export function operator(c,id,dir,t,k=0,recoil=0,active=false) {
  const {p,star,line}=pen(c)
  const heavy=id===2, tilt=dir===3?-.1:dir===1?.08:0
  const breathe=Math.sin(t*2.9)*1.45
  c.save()
  c.scale(dir===0?-1:1,1)
  const lunge=heavy?3:7
  for(const near of [false,true]){
    c.save()
    c.translate((near?7:-6)-k*2,-32+(near?0:-2))
    c.rotate((near?-.19:.14)-k*.08)
    leg(c,id,near)
    c.restore()
  }
  c.translate(-k*lunge+recoil*5,-54+breathe*.66+k*2)
  c.rotate(tilt-k*.11+recoil*.16)
  head(c,id,true,t,k)
  if(id!==2){
    c.save()
    c.translate(9,-4)
    c.rotate(.1*Math.sin(t*3)-k*.19)
    p('M-3 0 Q17 -3 30 17 Q41 27 54 20 L43 31 L49 37 Q32 40 18 29 L3 32Z',
      line(10,4,38,32,trims[id],bodies[id],trims[id]),ink,2.2)
    p('M19 20 Q34 35 48 27 Q34 44 19 20Z',CREW[id].color)
    c.restore()
  }
  coat(c,id)
  c.save()
  c.translate(-7,3)
  c.rotate(.02+k*.25)
  sleeve(c,id,.11+.24*k)
  c.restore()
  head(c,id,false,t,k)
  c.save()
  c.translate(12,5)
  c.rotate(.04+Math.sin(t*3)*.045+k*.18)
  sleeve(c,id,.21)
  c.restore()
  c.save()
  c.translate((heavy?-26:id===3||id===4?-39:-32)-k*2,(heavy?22:14)+breathe*.48-k*8)
  relic(c,id,t,k,active)
  c.restore()
  if(active)star(14,1,6,white,t)
  c.restore()
}

// The reef colony uses a dark shell with a common hot coral core.
const red='#ff524b', coal='#18162b', lava='#ff9e45'
function crystal(c,x,y,w,h,rotation,lit=red,deep='#81263e') {
  const {p,line}=pen(c)
  c.save()
  c.translate(x,y)
  c.rotate(rotation)
  c.scale(w/10,h/25)
  p('M-9 0 L-10 -8 L1 -25 L10 -8 L7 0Z',line(-10,-16,10,0,lit,deep),coal,1.9)
  p('M-8 -8 L0 -23 L2 -10 L-3 -2Z',lit)
  p('M0 -23 L7 -9 L1 -11Z',white)
  p('M-8 -7 L2 -10 L-3 -1Z','#ffcc90')
  c.restore()
}

function visor(c,x,y,size) {
  const {p,oval,star}=pen(c)
  c.save()
  c.translate(x,y)
  c.scale(size,size)
  p('M-16 -7 Q-9 -12 13 -6 L14 2 L8 9 L-7 8 L-14 3Z',ink,coal,2)
  p('M-13 -5 L-1 0 L-5 5 L-11 3Z M6 1 L12 -5 L11 4 L7 5Z',red)
  oval(-6,1,2.6,2.4,'#fffbb0')
  oval(9,2,1.4,2,white)
  star(-7,1,5,'#ffb855')
  c.restore()
}
// The two halves lift away from the shell in phase two. The central pearl
// grows as the pulse approaches and turns ice blue while the boss is stunned.
function tideCrown(c,t,rage,charge,frozen){
  const {p,line,oval,radial,star}=pen(c)
  const cold='#99f7ff', core=frozen?cold:rage?'#fff28c':'#ff486d'
  const tint=frozen?'#22afff':rage?'#ff532e':'#ef315a'
  const pearl=line(0,-48,0,17,'#fff7cb',gold,'#bd6443','#5d2a4d')
  c.save()
  c.translate(-2,-42)
  if(rage){
    const r=53+charge*14
    oval(0,-5,r,r,radial(0,-5,r,tint+'cf',tint+'70',tint+'00'))
    c.save()
    c.rotate(t*.68)
    for(let i=0;i<12;i++){
      c.rotate(Math.PI/6)
      star(r*.83,0,3+charge*3,core,Math.PI/2)
      p('M37 -10 Q40 -4 39 6',null,core,1.2)
    }
    c.restore()
  }
  for(const side of [-1,1]){
    c.save()
    c.scale(side,1)
    c.rotate(rage?.24+charge*.12+Math.sin(t*4)*.04:.02*Math.sin(t*2))
    c.translate(rage?3:0,rage?-7:0)
    crystal(c,20,-7,11,29,.38,core,tint)
    p('M1 4 Q20 -14 49 -31 L43 -12 L50 -13 Q37 5 21 11 L28 19 L1 12Z',pearl,coal,2.8)
    p('M12 1 L45 -26 L38 -8 L45 -10 L26 4Z',gold)
    p('M6 6 Q22 -1 41 -19 L32 -3 L37 -4 L18 9Z',ink)
    p('M14 4 L34 -11 L25 0Z',core)
    p('M28 -16 L46 -28 L39 -20Z M13 8 L23 14 L17 8Z',white)
    c.restore()
  }
  c.translate(0,Math.sin(t*3)*1.5-(rage?6:0))
  p('M0 -46 L8 -29 L20 -15 L13 -2 L0 11 L-15 -2 L-18 -17 L-7 -28Z',pearl,coal,3)
  p('M0 -42 L-1 -23 L-11 -16Z M-16 -15 L-8 -8 L0 7 L-12 -4Z',white)
  p('M0 -30 L13 -14 L0 5 L-12 -14Z',ink,'#8a343b',1.4)
  c.translate(0,-13)
  const glow=16+charge*14+Math.sin(t*3)
  oval(0,0,glow,glow,radial(0,0,glow,core,tint+'ac',tint+'00'))
  p('M0 -12 L7 -2 L0 12 L-7 -2Z',tint,core,1.7)
  star(0,0,8+charge*9,white)
  if(charge)star(0,0,28*charge,core,Math.PI/2,.19)
  c.restore()
}

function crab(c,e,t,k) {
  const {kind,rage,stun}=e
  const walking=e.blocked<0&&!stun
  const {p,line}=pen(c)
  const boss=kind==='crown', rock=boss||kind==='shell'
  const shell=line(-21,-51,11,-4,rock?'#aba9b5':'#ffb47c',rock?'#635778':'#d84240',rock?'#302c4a':'#782343',ink)
  const rim=(d,f=shell,w=2.5)=>p(d,f,coal,w)
  for(const side of [1,-1])for(let j=0;j<3;j++){
    const a=t*10+j*2.1+side
    c.save()
    c.translate(side*(j*5+5)+3,-12)
    c.scale(-side,1)
    c.rotate((j-1)*.19+(walking?.32:.05)*Math.sin(a))
    rim('M1 -4 L-11 -10 L-20 -6 L-23 12 L-18 8 L-13 -1 L-7 4 L0 3Z','#3e3246')
    p('M-18 -6 L-11 -8 L-5 -4 L-15 -4 L-20 3Z',rock?'#bc9eb3':red)
    c.restore()
  }
  c.translate(k*5,Math.sin(t*(walking?11:3))*1.9-1)
  c.rotate(.07*Math.sin(t*4)-k*.21)
  if(rock) {
    if(!boss)for(let i=0;i<5;i++)crystal(c,(i-2)*9-7,-50,11,24-Math.abs(i-2)*3,(i-2)*.34-.26)
    rim('M-38 -20 L-34 -43 L-21 -58 L4 -63 L24 -54 L33 -32 L25 -16 L-14 -11Z',shell,3.2)
    p('M-31 -44 L-19 -56 L4 -60 L17 -52 L-4 -50 L-11 -40Z','#c1b6bf')
    p('M-29 -40 L-14 -40 L-19 -22 L-35 -22Z M-8 -39 L-1 -49 L19 -50 L26 -31 L6 -36 L1 -28 L-14 -26Z','#786a89')
    p('M-34 -23 L-19 -23 L-11 -42 L-15 -19 L-28 -16Z M-7 -38 L20 -34 L-1 -33Z',red)
    if(boss) {
      tideCrown(c,t,rage,rage?Math.max(0,1-e.pulse/PULSE.warning):0,stun)
    }
  } else {
    crystal(c,-12,-26,9,17,-.62)
    crystal(c,1,-29,10,19,.04)
  }
  rim('M-30 -19 L-20 -34 L-5 -37 Q18 -39 26 -22 L23 -9 L3 -5 L-23 -8Z')
  p('M-27 -20 L-19 -32 L-6 -34 L2 -31 L-9 -21Z',rock?'#c5c4d2':'#fd7756')
  p('M-23 -20 L-8 -22 L-2 -28 L10 -30 L4 -22 L-7 -17Z M12 -31 L21 -26 L17 -25Z',rock?'#837490':'#ffb872')
  p('M-21 -30 L-15 -32 L-18 -27 L-25 -23Z',white)
  for(const side of [1,-1]){
    c.save()
    const near=side<0
    c.translate(near?-24:27,near?-14:-24)
    c.rotate((near?.28:-.56)+.14*Math.sin(t*3.8)-k*(near?.76:-.54))
    if(!near)c.scale(.75,.75)
    rim('M-4 0 L4 -6 L20 -7 L21 2 L4 6Z',ink)
    c.translate(14+k*7,0)
    rim('M-5 -6 Q-1 -21 17 -19 L27 -13 L13 -7 L24 -5 Q21 8 10 8 Q-3 8 -5 -6Z',rock?'#57495c':'#cd3539')
    p('M-3 -10 L5 -17 L15 -17 L20 -14 L5 -7Z',rock?'#bcb8d0':lava)
    p('M1 -5 L12 0 L19 -3 L15 5 L6 5Z',rock?red:'#872645')
    c.restore()
  }
  visor(c,14,-14,rock?1.11:.97)
}

function swimmer(c,kind,t,k) {
  const {p,line,oval,star}=pen(c)
  const ray=kind==='ray'
  const wing=line(-15,-19,2,18,ray?'#d5c4ff':'#ffc991',ray?'#8c6ab5':'#e0525d','#452041',ink)
  const outline=(d,f=wing)=>p(d,f,coal,2.3)
  c.translate(0,Math.sin(t*4)*3-(ray?51:19))
  c.rotate(Math.sin(t*5)*.11-k*.33)
  if(kind==='bell') {
    for(let j=0;j<6;j++) {
      c.save()
      c.translate(j*7-17,-7)
      c.rotate(.29*Math.sin(t*3+j)+.19)
      const d='M0 0 Q6 7 -2 13 Q-10 23 -2 26'
      p(d,null,ink,5.2)
      p(d,null,j%2?red:'#ac76b2',2.7)
      oval(-2,26,2.5,3,lava,ink,1)
      c.restore()
    }
    outline('M-24 -7 Q-23 -44 -1 -47 Q21 -48 25 -15 L29 -8 Q13 2 -24 -7Z',line(0,-43,3,-3,'#ffd9e3','#c56495','#5f3579',ink))
    p('M-18 -20 Q-18 -40 -3 -43 Q-13 -31 -7 -14Z M-1 -43 Q16 -36 19 -19 L11 -22Z','#ffd5ce')
    p('M-22 -12 Q-10 -7 23 -11',null,'#ff8b68',3.2)
    crystal(c,4,-40,6,16,0)
    visor(c,8,-12,.94)
    star(-13,-30,6,white)
    return
  }
  const wag=Math.sin(t*7)
  p('M-14 -4 Q-33 '+(8*wag)+' -50 '+(-12*wag),null,coal,4.3)
  p('M-14 -4 Q-33 '+(8*wag)+' -50 '+(-12*wag),null,red,1.8)
  if(!ray) outline('M-24 -2 L-44 -16 L-37 0 L-45 10Z')
  for(const side of [-1,1]){
    c.save()
    c.scale(1,side*(ray?.83+wag*.36:.63))
    outline(ray?'M-27 4 Q-6 11 -19 40 L-3 32 L8 17 L9 26 L21 7Z':'M-23 2 L-31 25 L-4 15 L11 5Z')
    p('M-10 9 L-15 33 L-2 23 L0 18 L-7 24 L-3 8Z',red)
    c.restore()
  }
  outline('M-24 -4 L-7 -14 L12 -12 L32 -1 L19 8 L-8 11Z')
  p('M-18 -4 L-6 -12 L10 -10 L22 -4 L2 -6 L-4 0Z',ray?'#a9eaff':'#ffab68')
  p('M-19 -5 L-8 -10 L-13 -4Z',white)
  visor(c,16,1,.86)
  if(ray)crystal(c,0,-5,6,16,-.4)
}

export function creature(c,e,t,k=0) {
  const scale=e.kind==='crown'?1.39:e.kind==='shell'?1.07:1
  c.save()
  c.scale(e.dx<0?-scale:scale,scale)
  if(['crab','shell','crown'].includes(e.kind))crab(c,e,t,k)
  else swimmer(c,e.kind,t,k)
  c.restore()
}
