import { pen, randomStream } from './paint.js'
import { operator, creature } from './actors.js'
import { camera, renderScene } from './scene.js'
import { aura, dangerZone, signature } from './signatures.js'
import { atmosphere } from './harbor.js'
import { trace } from './recon.js'
import { CREW, FOES, STAGES, CURRENT, HZ, clamp, canDeploy, onPath, inRange } from './rules.js'

const gold='#ffd653', white='#fffef6', ink='#121d2c'
const lerp=(a,b,t)=>a+(b-a)*t
const unit=n=>clamp(n,0,1)
const arc=Math.PI*2

// Round landmarks stay upright when the long axis of the pier rotates.
function landmark(c,cell,t,s) {
  const {p,oval,rect,line,radial,star}=pen(c)
  const {x,y,scale}=cell.center
  c.save()
  c.translate(x,y)
  c.scale(scale/100,scale/100)
  oval(3,5,47,31,'#0c314980')
  if(cell.ch==='>'){
    // Coral shoal with an open spiral and a dark eye.
    oval(0,0,46,31,'#993953','#ffb085',3)
    for(let j=0;j<7;j++){
      c.save()
      c.translate(Math.cos(j*.9)*39,Math.sin(j*.9)*25)
      c.scale(.6+j%3*.15,.7+j%2*.3)
      c.rotate(Math.sin(j*9)*.63)
      p('M-7 2 Q-10 -6 -16 -10 L-14 -15 L-6 -11 L-8 -25 L-2 -29 L1 -14 L7 -19 L9 -14 L4 -4 L7 4Z',
        line(-7,-19,6,2,'#ffe5b7','#ff7859','#9b2d49'),'#8d3741',1.4)
      c.restore()
    }
    c.scale(1,.65)
    oval(0,0,39,39,radial(0,0,39,'#260f31','#761831','#e74743','#ff8356'),'#fff1be',2)
    c.rotate(-t*1.72)
    for(let i=0;i<3;i++){
      c.rotate(arc/3)
      p('M-36 0 Q-25 -42 12 -28 Q-25 -30 -30 -2 C-34 25 10 25 4 4 C13 25 -41 32 -36 0Z','#fff4d4')
      oval(-18,-21,2.5,2.5,'#ffe3b9')
    }
    oval(0,0,10,10,'#311029')
  }else if(cell.ch==='B'){
    // Glass lantern on a banded stone tower, with a sweeping fan of light.
    oval(0,0,41,27,'#155569','#ffe3a0',3)
    oval(0,-3,34,20,'#1ca0a2','#91fff1',2)
    c.save()
    c.translate(0,-53)
    c.scale(1,.47)
    c.rotate(t*.9)
    p('M0 0 L117 -37 Q126 0 117 37Z',line(0,0,121,0,'#fffbeadd','#ffdfa45e','#ffdc8900'))
    c.restore()
    p('M-14 -46 H14 L22 2 Q0 18 -22 2Z',line(-21,0,22,0,'#ffeeaf','#fffdea','#76a4a8'),'#173643',2.5)
    p('M-17 -29 Q0 -19 17 -29 L19 -17 Q0 -6 -19 -17Z','#0b8191')
    p('M-5 8 V-2 A5 5 0 0 1 5 -2 V8Z','#165165')
    oval(0,-41,23,8,'#154558','#edb055',3)
    rect(-13,-62,26,21,'#ffea89')
    for(const x of [-16,12])rect(x,-65,4,23,'#234955')
    p('M-23 -62 Q-7 -69 0 -84 Q5 -71 23 -62 Q2 -53 -23 -62Z',line(-22,0,23,0,'#71fce1','#198896','#133959'),'#152f41',2.4)
    oval(0,-83,4,4,'#ffd070')
    oval(0,-51,41,41,radial(0,-51,41,'#ffffff','#fff889a8','#ffe68000'))
    star(0,-51,14+Math.cos(t*3)*2,white)
  }else{
    const active=s?.gate?.x===cell.x&&s.gate.y===cell.y
    const rim=active?'#7affeb':'#ffcb74'
    c.scale(1,.73)
    if(active){
      const r=47+6*Math.sin(t*4)
      oval(0,0,r,r,'#33eec644',white,2.5)
      oval(0,0,57,57,null,'#a9ffef',1.5)
    }
    oval(0,0,42,42,'#784939','#372e35',3)
    oval(0,-3,40,40,line(0,-40,0,37,'#fffada','#c68740','#ffe7a4'),rim,2)
    oval(0,-3,32,32,active?'#0aa598':'#103a51','#613b32',2)
    c.save()
    c.translate(0,-3)
    c.rotate(t*(active?-3.5:-.32))
    for(let i=0;i<8;i++){
      c.rotate(arc/8)
      oval(36,0,2,2,'#674431')
      p('M7 -2 Q24 -7 21 -18 Q31 -11 28 -3 Q19 -7 7 3Z',active?white:'#55c9d0')
    }
    c.restore()
    oval(0,-3,15,15,'#0b3c4c',rim,2)
    if(active&&s.gateLocked){
      rect(-8,-5,16,12,white)
      p('M-5 -5 V-10 A5 5 0 0 1 5 -10 V-5',null,white,3)
    }else{
      p('M-10 1 Q-2 -14 10 1 M-10 7 Q0 -4 10 7',null,rim,3)
    }
  }
  c.restore()
}

function routes(c,g,t,loud) {
  const {poly}=pen(c)
  c.save()
  for(const path of STAGES[g.stage].paths) {
    const points=path.map(([x,y])=>{const p=g.world(x,y,.024); return [p.x,p.y]})
    poly(points,null,loud?'#0a7179c9':'#15577491',g.tile*.068,false)
    c.save()
    c.setLineDash([g.tile*.135,g.tile*.18])
    c.lineDashOffset=-t*g.tile*.48
    poly(points,null,loud?'#fefff5d9':'#fff0dad1',Math.max(1.5,g.tile*.017),false)
    c.restore()
    for(let j=1;j<path.length;j++){
      const [x,y]=path[j-1],[a,b]=path[j]
      const len=Math.abs(a-x)+Math.abs(b-y)
      for(let k=0;k<len;k++){
        const f=(k+.59)/len
        const q=g.world(lerp(x,a,f),lerp(y,b,f),.024)
        const size=q.scale*(loud?.102:.077)
        c.save()
        c.translate(q.x,q.y)
        c.scale(size,size*g.pitch)
        c.rotate(Math.atan2(b-y,a-x)+(g.tall?Math.PI/2:0))
        poly([[-.92,-1.16],[1,0],[-.92,1.16],[-.25,0]],loud?'#07525a':'#0a686c','#fbffdc',.21)
        c.restore()
      }
    }
  }
  c.restore()
}

function highlight(c,cell,color,hatched,alpha=.39) {
  const {poly}=pen(c)
  const pts=cell.corners(cell.z+.008,.019)
  const {x,y,scale}=cell.center
  c.save()
  c.globalAlpha=alpha
  poly(pts,color)
  c.globalAlpha=.94
  poly(pts,null,color,Math.max(1.5,scale*.026))
  if (hatched){
    c.beginPath()
    pts.forEach(([x,y],i)=>i===0?c.moveTo(x,y):c.lineTo(x,y))
    c.closePath()
    c.clip()
    for(let i=-8;i<9;i++){
      const off=x+scale*.17*i
      poly([[off+scale*.41,y-scale*.6],[off-scale*.41,y+scale*.6]],null,'#fff7dc91',scale*.04,false)
    }
  }
  c.restore()
}
function placement(c,g,s,selection) {
  const u=s.crew.find(a=>a.id===selection.id)
  const aim=selection.cell || u
  const id=selection.id
  const {rect,poly}=pen(c)
  rect(0,0,g.w,g.h,'#0c202d71')
  for(const cell of g.cells) {
    const {x,y,center:{x:px,y:py,scale}}=cell
    if(aim && inRange({id,...aim,dir:selection.dir},cell)){
      highlight(c,cell,id===3?'#26f7b5':'#ff9f2a',true,.62)
    }else if(!aim && canDeploy(s,id,x,y)){
      highlight(c,cell,'#71ffda',false,.49)
      const r=scale*.064
      poly([[px-r,py],[px+r,py]],null,'#f7fff5dd',r*.44,false)
      poly([[px,py-r],[px,py+r]],null,'#f7fff5dd',r*.44,false)
    }
    if(aim && aim.x===x && aim.y===y) highlight(c,cell,'#ffffff',false,.46)
  }
}
function shadow(c,x,y,scale,air=false) {
  const {oval,radial}=pen(c)
  c.save()
  c.translate(x,y)
  c.scale(scale,scale*.44)
  oval(16,6,58,48,radial(16,6,54,'#101528a0','#1d26384f','#12263b00'))
  if(!air)oval(0,0,42,28,radial(0,0,37,'#15152fc4','#0e203700'))
  if(!air)oval(3,0,27,17,'#26192373')
  c.restore()
}
function status(c,u,scale,dir,time,select) {
  const {p,rect,oval,line}=pen(c)
  const op=CREW[u.id]
  c.save()
  c.scale(1, .7)
  c.rotate(dir*Math.PI*.5)
  p('M33 -9 L46 0 L33 9 L36 0Z',white,'#283c4c',2.5)
  c.restore()
  // HP and the shorter charging bar deliberately sit below the feet.
  const w=Math.max(55,Math.min(73,27/scale))
  const progress=u.active ? u.active/(op.time*HZ) : u.sp/(op.sp*HZ)
  rect(-w/2-1.2,4,w+2.4,10,'#172132eb')
  rect(-w/2,5,w*u.hp/op.hp,3.9,u.hp/op.hp<.25?'#ff7554':'#68eabc')
  rect(-w/2,10,w*progress,2.6,u.active?'#ff8a27':gold)
  if(progress===1&&!u.active&&!select){
    c.save()
    c.translate(27,-107+Math.sin(time*4)*2)
    p('M0 -17 L16 0 L0 16 L-16 0Z',gold,'#272131',2)
    p('M5 -12 L-7 1 L-1 1 L-3 11 L8 -3 L1 -3Z',ink)
    c.restore()
  }
  if(u.active){
    oval(0,-2,34,13,null,op.color,2.5)
    for(let i=0;i<4;i++) {
      const z=(i*.25+time*.76)%1
      const x=31*Math.sin(i*1.7+time*.7)
      rect(x,-z*52,1.6,11,line(x,-z*52,x,-z*52+11,op.color+'00',op.color))
    }
  }
}

function ring(c,x,y,scale,f,col,bold=false) {
  const {oval,radial,star}=pen(c)
  c.save()
  c.translate(x,y)
  c.scale(scale,scale*.66)
  c.globalAlpha=(1-f)**1.25
  const r=.09+.91*(1-(1-f)**2)
  oval(0,0,r,r,radial(0,0,r,col+'05',col+'28',col+'ad'),col,.045)
  oval(0,0,r*.82,r*.82,null,white,.014)
  if(bold){
    c.rotate(f*2)
    for(let j=0;j<12;j++){
      c.rotate(arc/12)
      star(r,0,.12,col)
    }
  }
  c.restore()
}
function fx(c,g,e,age,less) {
  const {poly,p,oval,rect,radial,line,star}=pen(c)
  const f=unit(age/e.duration),fade=unit((1-f)*2.4)
  const a=g.world(e.x,e.y,e.z)
  const tile=a.scale
  const color=CREW[e.src??e.id]?.color || '#ff6857'
  const air=e.air?.33:0
  if(e.type==='gate'||e.type==='tide'){
    ring(c,a.x,a.y,tile*(e.type==='gate'?.64:.9),f,'#70ffe4',true)
    return
  }
  if(['skill','pulse','deploy','recall','fallen','leak','rage'].includes(e.type)) {
    const big=['skill','pulse','rage'].includes(e.type)
    const tint=e.type==='skill'||e.type==='deploy'?color:e.type==='recall'?'#a6dbf6':'#ff5c46'
    const size=big?(e.type==='pulse'?2.3:1.55):.71
    ring(c,a.x,a.y,tile*size,f,tint,big)
    c.save()
    c.translate(a.x,a.y)
    c.scale(tile/100,tile/100)
    if(!less){
      c.globalCompositeOperation='screen'
      c.globalAlpha=fade*.59
      rect(-38,-133,76,135,line(0,0,0,-133,tint+'a6',tint+'17',tint+'00'))
    }
    c.globalAlpha=1-f
    for(let j=0;j<(big?16:8);j++){
      const x=Math.sin(3.9*j)*46*size*(.4+f)
      const y=(.3+f)*((j*7507)%117)*-1
      star(x,y,2+Math.sin(j)*1.6+f*5,j%2?tint:white,f)
    }
    c.restore()
    return
  }
  if(e.type==='kill') {
    c.save()
    c.translate(a.x,a.y-tile*(.23+air))
    c.scale(tile/100,tile/100)
    c.globalAlpha=1-f
    for(let j=0;j<13;j++){
      const d=15+((j*127)%55)*Math.sqrt(f)
      c.save()
      c.translate(d*Math.cos(j*1.6),d*Math.sin(j*1.6)-f*22)
      c.rotate(j+f*6)
      rect(0,0,7*(1-f),9*(1-f),[ink,'#ff9568',white,'#425570'][j%4])
      c.restore()
    }
    c.restore()
    return
  }
  const hit=e.type==='hit', enemy=e.type==='strike',heal=e.type==='heal'
  if(!hit&&!enemy&&!heal)return
  const tint=enemy?'#ff5845':color
  const b=g.world(e.tx,e.ty,e.tz)
  const x0=b.x,y0=b.y-b.scale*(enemy?.26:.52)
  const x=a.x,y=a.y-tile*(.39+air)
  const travel=unit(f*4.6), burst=unit((f-.14)*1.7)
  c.save()
  // Leave the character silhouette visible through overlapping hits at 3×.
  c.globalAlpha=fade*(less?.48:.84)
  if(f<.41) {
    const tail=unit((f-.09)*3.9)
    const bx=lerp(x0,x,travel),by=lerp(y0,y,travel)
    const ax=lerp(x0,x,tail),ay=lerp(y0,y,tail)
    if(Math.hypot(x0-x,y0-y)>tile*.9||heal||e.src===1||e.src===4) {
      const path=[[ax,ay],[bx,by]]
      poly(path,null,tint+'49',tile*.105,false)
      poly(path,null,tint,tile*.047,false)
      poly(path,null,white,tile*.015,false)
      const size=tile*(e.src===4?.26:.15)
      oval(bx,by,size,size,radial(bx,by,size,white,tint+'ab',tint+'00'))
      star(bx,by,size*.51,white,age*3)
    }else{
      c.save()
      c.translate(x,y)
      c.scale(tile/100,tile/100)
      c.rotate(-.9+travel*1.16+(enemy?1.7:0))
      p('M-40 -35 Q-53 15 37 33 Q-37 36 -40 -35Z',tint,white,1.6)
      c.restore()
    }
  }
  if(burst>0&&burst<1) {
    c.save()
    c.globalAlpha=(1-burst)*(less?.28:heal?.47:.67)
    c.translate(x,y)
    c.scale(tile/100,tile/100)
    if(e.src===4 && !e.fromSkill) {
      oval(0,0,55,52,radial(0,0,55,'#ffc4fddd',tint+'76',tint+'00'))
      for(let j=0;j<3;j++){
        const xx=(j-1)*16,yy=Math.cos(j*8)*13
        const high=21+29*Math.sin(burst*2.9+j*.3)
        poly([[xx-7,yy+17],[xx-3,yy-high],[xx+7,yy+5]],tint+'bd',white,1.1)
      }
    }
    const r=11+Math.sin(burst*3)*13
    oval(0,0,r,r,radial(0,0,r,white,tint+'c7',tint+'00'))
    for(let j=0;j<7;j++){
      const angle=2.4*j+e.x, length=11+burst*(22+(j*7)%29)
      const dx=Math.cos(angle)*length,dy=Math.sin(angle)*length
      if(heal) {
        rect(dx-4,dy-1.5,8,3,tint)
        rect(dx-1.5,dy-4,3,8,tint)
      }else poly([[dx*.56,dy*.56],[dx,dy]],null,j%2?white:tint,2.6,false)
    }
    if(!heal)star(0,0,r*1.2,white,.43+f,.34)
    c.restore()
  }
  if((heal||e.amount>=230||enemy&&e.amount>125) && !less && f>.15){
    c.textAlign='center'
    c.font='italic 800 '+clamp(tile*.181,12,26)+'px Arial'
    c.lineWidth=3
    c.strokeStyle='#2b1b28ad'
    c.fillStyle=heal?'#9effc5':enemy?'#ff8d7e':'#fff6ca'
    const num=(heal?'+':enemy?'−':'')+e.amount
    const yy=y-tile*(.39+.42*f)
    c.strokeText(num,x,yy)
    c.fillText(num,x,yy)
  }
  c.restore()
}

export function createView(canvas, scenery, assets) {
  const c=canvas.getContext('2d')
  const {rect,oval,star,radial,line,poly}=pen(c)
  // Reuse the actual stage geometry and lighting for mission selection.
  const maps=[]
  function mapPreview(stage){
    if(!maps[stage]){
      const map=camera(360,180,12,168,stage)
      const layer=renderScene(map,assets,1),ctx=layer.getContext('2d')
      atmosphere(ctx,map,0,true)
      routes(ctx,map,0,true)
      for(const cell of map.cells)if('>BT'.includes(cell.ch))landmark(ctx,cell,0)
      layer.setAttribute('aria-hidden','true')
      maps[stage]=layer
    }
    return maps[stage]
  }
  let g, dpr, time=0, effects=[], motion=new Map(), glints=[], reduced=false
  let trauma=0, breach=0
  function resize(top,bottom,stage,width=innerWidth,height=innerHeight) {
    g=camera(Math.max(1,width),Math.max(1,height),top,bottom,stage)
    dpr=Math.min(devicePixelRatio||1,2, Math.sqrt(4800000/(g.w*g.h)))
    canvas.width=Math.round(g.w*dpr)
    canvas.height=Math.round(g.h*dpr)
    c.scale(dpr,dpr)
    c.lineJoin='round'
    c.lineCap='round'
    const background=renderScene(g,assets,dpr)
    scenery.width=background.width
    scenery.height=background.height
    scenery.getContext('2d').drawImage(background,0,0)
    const r=randomStream(561)
    glints=Array.from({length:124},()=>({
      x:r()*g.w,y:r()*g.h,offset:r()*10,speed:r()+.4,sz:r()*.034+.012,
    })).filter(({x,y})=>!g.cells.some(({center:p})=>Math.abs(p.x-x)<p.scale*.62&&Math.abs(p.y-y)<p.scale*.73))
    return g
  }
  function events(s,before) {
    const getCrew=id=>s.crew.find(u=>u.id===id)||before.crew.find(u=>u.id===id)
    const cast=new Set(s.events.filter(e=>e.type==='skill').map(e=>e.id))
    for(const e of s.events) {
      const out={...e,start:time,duration:.55}
      if(e.type==='hit'||e.type==='heal'){
        const src=getCrew(e.src)
        if(!src)continue
        Object.assign(out,{tx:src.x,ty:src.y,tz:g.height(src.x,src.y)})
        out.z=e.type==='heal'?g.height(e.x,e.y):0
        motion.set('fire'+src.id,time)
        if(e.type==='hit')motion.set('hit'+e.target,time)
        if(cast.has(e.src)){out.fromSkill=true;out.duration=.72;trauma=.11}
      }else if(e.type==='strike'){
        Object.assign(out,{x:e.tx,y:e.ty,z:g.height(e.tx,e.ty),tx:e.x,ty:e.y,tz:0})
        motion.set('attack'+e.id,time)
        motion.set('hurt'+e.target,time)
      }else if(['deploy','recall','skill','fallen','rage','pulse','leak','tide','gate'].includes(e.type)){
        if(e.type==='deploy')motion.set('land'+e.id,time)
        if(e.type==='skill')motion.set('fire'+e.id,time)
        if(e.type==='leak')breach=.44
        if(['skill','rage','leak','pulse'].includes(e.type))trauma=.19
        out.z=g.height(e.x,e.y)
        out.duration=e.type==='skill'?.92:.64
      }else if(e.type==='kill'){
        out.duration=.41
        motion.delete('hit'+e.id)
        motion.delete('attack'+e.id)
      }
      else continue
      effects.push(out)
    }
    if(effects.length>72)effects.splice(0,effects.length-72)
  }
  function phase(key,speed,delay=0) {
    const start=motion.get(key)
    if(start===undefined)return 0
    const f=(time-start-delay)*speed
    if(f>1){motion.delete(key);return 0}
    return f>0 ? Math.sin(Math.PI*Math.sqrt(f)) : 0
  }
  function sea() {
    atmosphere(c,g,time,reduced)
    if(reduced)return
    for(const a of glints){
      const light=Math.sin(a.speed*2.8*time+a.offset)
      if(light<.41)continue
      const t=a.speed*time+a.offset
      const x=a.x+Math.cos(t)*g.tile*.061,y=a.y+Math.sin(t)*g.tile*.017
      const size=light*a.sz*g.tile
      c.globalAlpha=(light-.41)*1.47
      oval(x,y,size*2.3,size*.26,white)
      if(light>.77)star(x,y,size*1.75,white,.1)
      if(g.stage===2&&light>.84)oval(x,y,size*5,size*1.6,radial(x,y,size*5,'#49eeff91','#6cfbff00'))
      if(light>.58&&a.sz>.031){
        const k=(t*.5)%1
        c.globalAlpha=.36*Math.sin(k*Math.PI)
        const r=g.tile*(.02+.22*k)
        oval(x,y,r,r*.39,null,'#e5ffff',Math.max(.8,g.tile*.012))
        if(k>.33)oval(x,y,r*.62,r*.23,null,'#afffff',Math.max(.8,g.tile*.009))
      }
    }
    c.globalAlpha=1
  }
  function field(s,sel,progress,preview) {
    const {tile,world}=g
    if((s.phase==='prep'&&!sel)||preview)routes(c,g,reduced?0:time,preview)
    for(const cell of g.cells)if('>BT'.includes(cell.ch))landmark(c,cell,reduced?0:time,s)
    for(const e of s.foes)if(e.rage)dangerZone(c,g,e,time,reduced)
    for(const e of effects)if(e.type==='skill')signature(c,g,e,unit((time-e.start)/e.duration),reduced)
    if(sel)placement(c,g,s,sel)
    const queue=[]
    // Blocked enemies fan out at the foot of the defending unit.
    const blocking=new Map()
    for(const e of s.foes){
      const kind=FOES[e.kind]
      const moving=s.phase==='run'&&!e.stun&&e.blocked===-1
      const velocity=e.current?-CURRENT.distance/CURRENT.ticks:kind.speed*(e.rage?1.6:1)/HZ
      const tail=moving?clamp(velocity*progress,-e.progress,e.left):0
      const pos=onPath(STAGES[s.stage].paths[e.lane],e.progress+tail)
      const n=blocking.get(e.blocked)||0
      const offset=n%2===0?n*.15:-Math.ceil(n/2)*.32
      if(e.blocked>=0)blocking.set(e.blocked,n+1)
      const side=e.blocked<0?0:offset
      const center=world(pos.x+side*pos.dy,pos.y-side*pos.dx)
      const dx=g.tall?-pos.dy:pos.dx
      const view={...e,dx}
      queue.push({e:view,...center,air:kind.air,foot:center.y+(kind.air?tile*.22:0)})
    }
    for(const u of s.crew) {
      const z=g.height(u.x,u.y)
      const center=world(u.x,u.y,z)
      queue.push({u,...center,foot:center.y+tile*(z+.06)})
    }
    if(sel?.cell&&!s.crew.some(a=>a.id===sel.id)){
      const {x,y}=sel.cell
      const u={x,y,id:sel.id,dir:sel.dir,active:0}
      queue.push({u,...world(x,y,g.height(x,y)),foot:Infinity,ghost:true})
    }
    queue.sort((a,b)=>a.foot-b.foot)
    for(const item of queue)shadow(c,item.x,item.y,item.scale*(item.u?.009:.0078),item.air)
    for(const {x,y,scale,e,u,ghost} of queue){
      c.save()
      c.translate(x,y)
      if(e){
        const t=e.stun||reduced?0:time+e.id*33
        const k=phase('attack'+e.id,3.1)
        const flash=phase('hit'+e.id,7.1,.076)
        const zoom=scale*.00895
        c.scale(zoom,zoom)
        if(!reduced)c.translate(-flash*3,0)
        if(e.current){
          oval(0,0,44,16,'#42e3d98c','#dbfffd',2)
          oval(-10,-18,49,35,radial(-10,-18,49,'#e1ffff','#3debdc00'))
        }
        creature(c,e,t,k)
        const z=e.air||FOES[e.kind].air?-48:-26
        if(flash&&!reduced) {
          c.globalCompositeOperation='screen'
          c.globalAlpha=flash*.52
          oval(0,z,46,44,radial(0,z,44,'#ffc38f','#ff674600'))
          c.globalCompositeOperation='source-over'
          c.globalAlpha=1
        }
        if(e.stun){
          oval(0,z,44,43,'#9ee7ff55','#c6f6ff',2.5)
          star(0,z-29,11,white)
        }
      }else{
        const zoom=scale*.00885
        const k=phase('fire'+u.id,2.65),hit=phase('hurt'+u.id,5,.06)
        const landing=motion.get('land'+u.id)
        const drop=landing===undefined||reduced?0:unit(1-(time-landing)*5)**2
        c.scale(zoom,zoom)
        if(ghost)c.globalAlpha=.81
        c.translate(0,-60*drop)
        if(hit>.2)oval(0,-42,53,57,radial(0,-42,52,'#ff5e46e6','#ff585100'))
        const dir=g.dirView(sel?.turn&&u.id===sel.id?sel.dir:u.dir)
        aura(c,u,dir,reduced?0:time)
        operator(c,u.id,dir,reduced?0:time+u.id,k,hit,u.active)
      }
      c.restore()
    }
    for(const e of effects)fx(c,g,e,time-e.start,reduced)
    // Keep pins and bars readable above overlapping heals, hits and spells.
    for(const {x,y,scale,e,u,ghost} of queue){
      if(ghost||e&&e.hp===e.max&&e.blocked<0)continue
      c.save()
      c.translate(x,y)
      const zoom=scale*.00885
      c.scale(zoom,zoom)
      if(e){
        const w=e.kind==='crown'?82:44
        rect(-w/2,1,w,6.3,ink)
        rect(-w/2+1,2,(w-2)*e.hp/e.max,4.1,'#ff6846')
      }else status(c,u,zoom,g.dirView(sel?.turn&&u.id===sel.id?sel.dir:u.dir),reduced?0:time,sel)
      c.restore()
    }
  }

  let diagram=null, diagramTime=0
  function draw(s,dt,sel,progress,preview,less,recon) {
    reduced=less
    if(diagram!==recon){ diagram=recon; diagramTime=0 }
    if(recon){
      diagramTime+=dt
      c.clearRect(0,0,g.w,g.h)
      atmosphere(c,g,time,true)
      rect(0,0,g.w,g.h,'#06152992')
      for(const cell of g.cells)if(cell.ch==='B'||cell.ch==='T'||recon.gates.has(cell.x+','+cell.y))
        landmark(c,cell,less?0:diagramTime,s)
      for(const u of s.crew){
        const pt=g.world(u.x,u.y,g.height(u.x,u.y))
        c.save()
        c.translate(pt.x,pt.y)
        c.globalAlpha=.53
        c.scale(pt.scale*.00885,pt.scale*.00885)
        operator(c,u.id,g.dirView(u.dir),0)
        c.restore()
      }
      trace(c,g,recon,diagramTime,less)
      return
    }
    time+=dt
    trauma=Math.max(0,trauma-dt)
    breach=Math.max(0,breach-dt)
    effects=effects.filter(e=>time-e.start<e.duration)
    c.clearRect(0,0,g.w,g.h)
    c.save()
    const shake=reduced?0:trauma*trauma*g.tile
    if(shake)c.translate(Math.cos(time*105)*shake,Math.sin(time*87)*shake*.63)
    sea()
    field(s,sel,progress,preview)
    if(breach>0){
      c.globalAlpha=breach*1.8
      rect(0,0,g.w,g.h,radial(g.w*.5,g.h*.5,Math.max(g.w,g.h)*.61,'#ff1d1400','#fa241500','#ff321e'))
    }
    c.restore()
  }
  return {
    draw,resize,events,mapPreview,
    get geometry(){return g},
    clear(){time=trauma=breach=0;effects=[];motion.clear()},
  }
}
