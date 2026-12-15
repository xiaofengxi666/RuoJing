import { canvas, pen, randomStream } from './paint.js'
import { STAGES } from './rules.js'
import { landmarks } from './harbor.js'

// The HUD supplies the free vertical space. Rotate *coordinates*, never the UI
// or the puppets. Input hit regions and the direction rose use this same camera.
export function camera(w, h, top, bottom, stage) {
  const tall = h > w * 1.12
  // A hidden preview can be smaller than the HUD while the pane is resizing.
  const space = Math.max(1, bottom - top)
  const depth = tall ? 10 : 6, across = tall ? 6 : 10
  const pitch = tall ? Math.min(.87, Math.max(.68, space / w * .61)) : .715
  const perspective = .175 / depth
  const tile = Math.max(1, Math.min(w / (across + (tall ? 1.03 : 1.92)), space / (depth*pitch+.70)))
  const cx = w*.5, cy = (top + bottom) / 2 + tile * (.22 - pitch * depth * .043)
  const grid = STAGES[stage].grid
  function project(u,v,z=0) {
    const scale = tile/(1 - v*perspective)
    return { x:cx+u*scale, y:cy+(v*pitch-z)*scale, scale }
  }
  function height(x,y) {
    const ch=grid[y]?.[x]
    return ch==='+'?.228:ch==='X'?.17:0
  }
  const world = (x,y,z=0) => tall ? project(2.5-y,x-4.5,z) : project(x-4.5,y-2.5,z)
  const cells = []
  for(let y=0;y<6;y++)for(let x=0;x<10;x++){
    if(grid[y][x]==='.')continue
    const u=tall?2.5-y:x-4.5, v=tall?x-4.5:y-2.5, z=height(x,y)
    const center=project(u,v,z)
    const corners=(alt=z,inset=0)=>[[-1,-1],[1,-1],[1,1],[-1,1]].map(([a,b])=>{
      const p=project(u+a*(.5-inset),v+b*(.5-inset),alt)
      return [p.x,p.y]
    })
    cells.push({x,y,u,v,z,ch:grid[y][x],center,corners})
  }
  cells.sort((a,b)=>a.v-b.v || Math.abs(b.u)-Math.abs(a.u))
  const dirView = dir => (dir+(tall?1:0))%4
  const dirLogic = dir => (dir+(tall?3:0))%4
  return {w,h,cx,cy,top,bottom,tall,tile,depth,across,pitch,project,world,cells,height,dirView,dirLogic,stage}
}

function surface(c,g,cell,atlas,index) {
  const {u,v,z,corners}=cell
  const {poly}=pen(c)
  poly(corners(),'#616675','#3c434d',1.2)
  // Horizontal slices preserve the converging vertical seams of the pier.
  const n=8, size=atlas.width/4
  for(let j=0;j<n;j++){
    const a=g.project(u-.5,v-.5+j/n,z), b=g.project(u+.5,v-.5+j/n,z)
    const d=g.project(u-.5,v-.5+(j+1)/n,z)
    c.drawImage(atlas,size*(index%4),size*Math.floor(index/4)+j*size/n,size,size/n,
      a.x-.3,a.y-.25,b.x-a.x+.6,d.y-a.y+.6)
  }
  poly(corners(),null,'#423f4775',.85)
}

function sides(c,cell,base) {
  const {poly,line}=pen(c)
  const top=cell.corners(),foot=cell.corners(base)
  const bottom=cell.corners(cell.z-.045)
  const wood=cell.ch==='+'
  const a=top[3], b=top[2]
  const front=[a,b,foot[2],foot[3]]
  const edge=wood?'#6d402e':'#314255'
  const skin=wood?['#9a5c39','#79462d','#493533']:['#89979f','#566779','#233a51']
  if (cell.u!==0) {
    const i=cell.u>0?0:1,j=cell.u>0?3:2
    poly([top[i],top[j],foot[j],foot[i]],cell.u>0?skin[0]:skin[2],edge)
  }
  poly(front,line(...a,...foot[3],...skin),edge,1.2)
  poly([a,b,bottom[2],bottom[3]],wood?'#bc8151':'#acb2b2',edge)
  const h=foot[3][1]-a[1]
  for(let i=0;i<(wood?4:3);i++){
    const n=wood?4:3,l=(b[0]-a[0])/n,x=a[0]+l*i
    const d=.055*l
    poly([[x+d,a[1]+.21*h],[x+d+l*.87,a[1]+.21*h],[x+l*.84,a[1]+.88*h],[x+d*1.4,a[1]+.88*h]],
      wood?'#472c2d85':'#12273694','#1629337d',1)
    poly([[x+d,a[1]+.2*h],[x+d,a[1]+.93*h]],null,'#ffe7b359',1.4,false)
    if(wood){
      const y=a[1]+h*.26
      poly([[x+d,y],[x+l*.89,y],[x+l*.83,y+.56*h],[x+d,y+.56*h]],line(0,y,0,y+h*.63,'#38211d8a','#ac674229','#ebbc750b'))
      poly([[x+l*.18,y+h*.49],[x+l*.79,y+h*.07]],null,'#cd985249',l*.09,false)
    }
  }
}
function serviceUnit(c,variant){
  const {p,oval,rect,line}=pen(c)
  if(variant%2===0){
    // A mooring bitt and coils of rope have a different silhouette from the gates.
    oval(7,7,36,23,'#19273477')
    oval(0,1,33,21,'#253a46','#9ca9a5',2)
    rect(-22,-30,44,30,line(-22,0,22,0,'#588684','#274459','#152839'))
    for(let i=0;i<4;i++){
      const y=-i*6
      oval(0,y,29,15,null,'#5c3428',8)
      oval(0,y-1,29,15,null,'#bc824e',6)
      for(let a=0;a<3.14;a+=.25){
        const x=Math.cos(a)*29,h=y+Math.sin(a)*15
        p('M'+x+' '+h+'l2 -4',null,'#ffe4a8',2.3)
      }
    }
    oval(0,-28,32,16,'#16283b','#152436',2)
    oval(0,-34,32,15,line(0,-49,0,-18,'#7ba6aa','#354e5b'),'#173544',2)
    oval(-2,-37,23,9,null,'#a5bcba',1.6)
    p('M-5 -33 L2 -40 L10 -33 M2 -40 V-28',null,'#f3d193',3)
  }else{
    // Supply container with locking straps and stencilled safety labels.
    rect(-41,-26,82,65,'#483937')
    rect(-40,-15,80,49,line(-41,0,39,0,'#ad4525','#883725','#593734'))
    rect(-41,-47,82,57,line(-39,-46,35,1,'#ffb752','#e67730','#c95329'))
    for(let j=-27;j<=29;j+=9){
      rect(j,-44,5,49,'#9141228c')
      rect(j,-44,1.8,49,'#ffe098')
      rect(j,13,6,19,'#512936a0')
    }
    for(let j of [-34,28]){
      rect(j,-47,7,86,'#2e3845')
      rect(j+1,-46,4,56,'#66727a')
      rect(j,-47,6,4,'#fdf0b9')
      rect(j-1,12,8,6,'#917f78')
    }
    rect(-22,-35,14,7,'#fcebc0')
    rect(-21,-34,9,2,'#6c4439')
    p('M1 -10 L14 -27 L25 -10Z','#303136','#ffcc55',2)
    p('M14 -21 L14 -16 M14 -13 L14 -12',null,white,2)
  }
}
const white='#fffcef'

// Hand-cut facets, highlighted upper rims and a broken foam line at the base.
function rock(c,r) {
  const {oval,poly,line}=pen(c)
  oval(12,18,51,28,'#05536472')
  oval(0,10,46,27,'#9ce7d87a','#f9ffeac2',2)
  const pts=Array.from({length:9},(_,i)=>{
    const a=i*Math.PI*2/9, radius=37+r()*14
    return [Math.cos(a)*radius,Math.sin(a)*radius*.61+8]
  })
  const h=15+r()*21
  const top=pts.map(([x,y])=>[x*(.5+r()*.38)-2,y*.6-h+r()*5])
  const sides=['#817256','#ac956a','#c3a276','#edc98f','#fedfa4','#dec498','#978775','#746760','#726357']
  poly(pts,'#796961')
  for(let j=8;j>=0;j--){
    const i=(j+1)%9
    poly([pts[j],pts[i],top[i],top[j]],line(...top[j],...pts[i],sides[j],'#786c62'),sides[j],.85)
  }
  poly(top,line(-23,-h-20,37,-h+22,'#ffefbf','#f1d39a','#baa47e'))
  poly([top[3],top[4],top[5],[4,-h-5],[-12,-h+2]],'#ffebad')
  poly([top[1],top[2],top[3],[18,-h-6]],'#fff4c54d')
  poly([top[5],top[4],top[3],top[2]],null,'#ffebc6',2,false)
  poly([[13,-h-9],[2,-h-4],[5,-h-2],top[1],[4,-h+2],[-3,-h-4]],'#705d4e7a')
  for(let i=0;i<20;i++){
    const a=r()*3.14
    oval(Math.cos(a)*(46+r()*6),Math.sin(a)*26+8,r()*7+1,.3+r()*1.5,'#f1ffe9be')
  }
}

function palm(c,seed,shadow=false) {
  const r=randomStream(seed)
  const {p,line}=pen(c)
  for(let j=0;j<10;j++) {
    c.save()
    const size=.72+r()*.56
    c.rotate(j*.628+r()*.45)
    c.scale(size,size)
    for(let i=15;i>=0;i--) for(const side of [-1,1]){
      const t=i/16,x=8+102*t,y=-Math.sin(t*Math.PI)*10+15*t*t
      const len=(Math.sin(t*Math.PI)*23+4)*(r()*.42+.7)
      const hue=j%3
      c.save()
      c.translate(x,y)
      c.rotate(-.36+.87*t+r()*.07)
      c.scale((8+18*t+len*.48)/36,side*len/23)
      const tint=side===1?['#82a958','#578f53','#59a67a'][hue]:['#b2c860','#8abd55','#8ad285'][hue]
      p('M0 0 Q11 6 36 23 Q14 16 -6 0Z',shadow?'#183645':line(0,0,23,22,'#144f44',tint,tint))
      if(!shadow)p('M1 1 Q10 7 31 19',null,'#ffe48467',.9)
      c.restore()
    }
    p('M0 0 Q47 -23 122 19 Q56 -16 0 3Z',shadow?'#183645':'#adbd59')
    c.restore()
  }
}

function rope(c,from,to,droop,flags=false) {
  const {p,poly}=pen(c)
  const [x0,y0]=from,[x1,y1]=to
  const mid=[(x1+x0)/2,(y1+y0)/2+droop*2]
  const d='M'+from+' Q'+mid+' '+to
  p(d,null,'#13293695',2.8)
  p(d,null,'#d5b585',1.28)
  if(flags) for(let j=1;j<9;j++){
    const t=j/9
    const x=x0+(x1-x0)*t,y=y0+(y1-y0)*t+4*t*(1-t)*droop
    poly([[x-5,y-2],[x+7,y+1],[x+3,y+20]],['#ff7148','#ffedae','#4ca9a7'][j%3],'#69483757',.7)
  }
}

function pole(c,x,y,t,buoy=false) {
  const {rect,oval,line}=pen(c)
  c.save()
  c.translate(x,y)
  c.scale(t,t)
  oval(6,6,10,6,'#145366ae')
  oval(0,0,8,4,'#b4ebe2')
  rect(-6,-33,12,33,line(-6,0,6,0,'#a56845','#694531','#353445'))
  rect(-6,-8,12,6,'#20505e70')
  rect(-7,-28,14,9,buoy?'#eb5335':'#433e37')
  rect(-7,-26,14,3,buoy?'#fdc261':'#ddba84')
  oval(0,-33,7,5,'#edc489','#624432',1)
  oval(-1,-33,3,2,'#977960')
  c.restore()
}
function dock(c, x,y,scale,angle,length,flags) {
  const {rect,line,oval}=pen(c)
  c.save()
  c.translate(x,y)
  c.scale(scale,scale*.77)
  c.rotate(angle)
  rect(-40,-length+10,95,length,'#16344670')
  rect(-46,-length,92,length,'#463631')
  for(let i=0;i<length-12;i+=15){
    rect(-45,-i-14,90,13,line(-45,0,40,15,'#a1653f',i%2?'#dfa35e':'#ce9159','#aa6a3b'))
    rect(-44,-i-14,87,1.4,'#ffdd9b')
    for(const u of [-38,38])oval(u,-i-8,1.7,1.7,'#765542')
  }
  for(const side of [-45,45]) {
    for(let j=0;j<3;j++){
      const a=-j*length/2
      pole(c,side,a,1,true)
      if(j>0)rope(c,[side,a-25],[side,a+length/2-25],12,false)
    }
  }
  if(flags)rope(c,[-46,-26],[46,-26],9,true)
  c.restore()
}

// A striped light on the edge of the bay anchors the shoreline.
function beacon(c) {
  const {oval,rect,p,line,radial}=pen(c)
  oval(26,8,49,19,'#4939446b',null,0,.4)
  for(let j=0;j<4;j++){
    const y=-j*25,w=31-j*3,color=j%2?['#ffad72','#f06437','#902d34']:['#ffffe9','#d9decf','#738496']
    oval(0,y,w,w*.41,line(-w,0,w,2,...color))
    p('M'+(-w)+' '+y+'l3 -25 h'+(2*w-6)+' l3 25 Q0 '+(y+24)+' '+(-w)+' '+y,line(-w,0,w,2,...color))
  }
  p('M-14 3 L-14 -19 Q-7 -29 0 -18 V9Z','#49444b','#d8be8a',2)
  for(let y of [-42,-77])oval(-4,y,4,7,'#293946','#fff0bd',2)
  rect(-26,-108,52,9,'#583c3b')
  oval(0,-101,27,10,'#374154')
  oval(0,-110,29,11,'#b84529','#792e32',2)
  rect(-17,-134,34,23,line(-16,0,15,0,'#f2ba5d','#fff9bf','#ff9656'))
  for(let x of [-18,-8,5,17])rect(x,-137,3,26,'#504042')
  oval(0,-134,23,9,'#783130')
  p('M-23 -134 L0 -156 L23 -134 Q5 -123 -23 -134Z',line(-20,0,13,0,'#ff9654','#ba362c','#702637'))
  p('M0 -148 V-167',null,'#332b30',3)
  oval(0,-167,4,4,'#f77037')
  oval(-3,-123,39,39,radial(-3,-123,39,'#ffe89bd6','#ff872500'))
}

// A single static render pass keeps the high density props off the animation path.
function harbour(c,g) {
  const {w,h,cx,cy,tile,stage,tall,project,depth,across}=g
  const r=randomStream(4482+stage)
  const {oval,p,poly,line,rect}=pen(c)
  function reef(x,y,k,n,leaves=false,light=false) {
    c.save()
    c.translate(x,y); c.scale(k,k)
    for(let j=0;j<n;j++){
      c.save()
      const sz=.4+r()*.72
      c.translate(r()*118-60,r()*72-47)
      c.scale(sz,sz)
      rock(c,r)
      c.restore()
    }
    rock(c,r)
    if(leaves){
      c.save()
      c.translate(0,-18)
      c.scale(.53,.44)
      palm(c,x+y)
      c.restore()
    }
    if(light)beacon(c)
    c.restore()
  }
  const s=tile/100
  // Sunken anchors. A discontinuous line of wooden posts outlines the water.
  const moor=(ends)=>{
    let last
    for(const [u,v] of ends) {
      const {x,y,scale}=project(u,v,-.37)
      const key=[x,y-scale*.27]
      if(last) {
        poly([[last[0],last[1]+scale*.35],[x,y+scale*.11]],null,'#1133464a',scale*.026,false)
        rope(c,last,key,scale*.083)
      }
      pole(c,x,y,scale*.012)
      last=key
    }
  }
  moor([[-across*.5-.16,depth*.5+.24],[-across*.4,depth*.5+.26],[-across*.3,depth*.5+.25],[-across*.21,depth*.5+.25]])
  if(!tall)moor([[3.1,-3.22],[4.15,-3.22],[5.12,-3.22],[5.13,-2.1],[5.13,-1]])
  dock(c,w*.04,h+tile*.08,s*1.23,-.22,Math.max(160,(h-cy)/s*.56),true)
  dock(c,w*.035,-tile*.12,s*1.34,Math.PI*.75,180,false)
  if(!tall)dock(c,w+tile*.82,h*.77,s*1.12,-1.15,264,true)
  reef(cx+tile*(tall?2.64:5.12),cy-tile*(tall?3.26:.92),s*(tall?.66:.83),5,false,true)
  reef(cx-tile*(tall?2.87:4.53),cy+tile*(tall?2.16:2.38),s*.82,6,true)
  reef(cx-tile*(tall?2.97:5.9),cy-tile*(tall?3.5:2.82),s*1.34,9,true)
  for(let j=0;j<8;j++){
    const x=j%2?w-r()*tile*.25:r()*tile*.3, y=j<3?h*.98+r()*tile:h*.02
    reef(x,y,s*(.9+r()*.8),5,true)
  }
  landmarks(c,g)
  // Multilevel piles and the hard shadow cast on the water by the board.
  c.save()
  c.translate(tile*.28,tile*.22)
  c.beginPath()
  for(const cell of g.cells) {
    const verts=cell.corners(-.32,-.005)
    c.moveTo(...verts[0])
    for(const v of verts.slice(1))c.lineTo(...v)
    c.closePath()
  }
  c.fillStyle='#08394866'; c.fill()
  c.restore()
  for(const cell of g.cells) {
    const a=cell.corners(-.32)
    poly(a,'#1c5465','#ebfbdb8f',tile*.038)
    for(const d of [0,1,2]) {
      const x=a[3][0]+cell.center.scale*(.1+d*.4),y=a[3][1]
      rect(x-5*s,y-15*s,10*s,22*s,line(x-5*s,0,x+5*s,0,'#b98356','#312d35'))
      oval(x,y+7*s,9*s,3*s,'#0a5166a6','#dcffeaa6',.8*s)
    }
  }
}

function grade(c,w,h,stage){
  const {line,rect}=pen(c)
  if(stage===1) {
    c.globalCompositeOperation='multiply'
    rect(0,0,w,h,line(0,0,w,h,'#fff1d4','#ffc09d','#b090bc'))
    c.globalCompositeOperation='screen'
    rect(0,0,w,h,line(0,0,w,h,'#ff993e86','#ff651e29','#60203811'))
    c.globalCompositeOperation='color'
    rect(0,0,w,h,line(0,h,w,0,'#9b516528','#ff9a4327'))
  } else if(stage===2){
    c.globalCompositeOperation='multiply'
    rect(0,0,w,h,line(0,0,0,h,'#8298e4','#698fc1','#3c5eac'))
    c.globalCompositeOperation='screen'
    rect(0,0,w,h,line(0,0,w,h,'#0e30658a','#34235a49'))
  }
  c.globalCompositeOperation='source-over'
}

export function renderScene(g, assets, dpr) {
  const {w,h,tile,stage}=g
  const layer=canvas(Math.round(w*dpr),Math.round(h*dpr)),c=layer.getContext('2d')
  c.scale(dpr,dpr)
  const {p,rect,poly,oval,line,radial}=pen(c)
  const sea=assets.sea
  const scale=Math.max(w/sea.width,h/sea.height)
  c.drawImage(sea,(w-sea.width*scale)*.5,(h-sea.height*scale)*.5,sea.width*scale,sea.height*scale)
  harbour(c,g)
  for(const cell of g.cells) {
    const {x,y,center:{x:px,y:py,scale:step},ch}=cell
    const variant=(x*7+3*y+x*y)%4
    const plate=ch==='+'?4+variant:ch==='X'?8+variant%2:ch==='>'?10:ch==='B'?11:
      ((x*4+y*7+stage)%11===8?3:variant%3)
    sides(c,cell,-.26)
    surface(c,g,cell,assets.pier,plate)
    if(ch==='X'){
      c.save()
      c.translate(px,py)
      c.scale(step/100,step/100)
      serviceUnit(c,(x*3+y+stage)%2)
      c.restore()
    }
  }
  // Corner occlusion on low tiles next to an elevated block.
  const elevated=new Set(g.cells.filter(a=>a.z).map(a=>a.u+','+a.v))
  for(const cell of g.cells)if(!cell.z){
    const pts=cell.corners()
    const s=cell.center.scale
    for(const [j,dx,dy] of [[0,0,-1],[1,1,0],[2,0,1],[3,-1,0]]) {
      if(!elevated.has((cell.u+dx)+','+(cell.v+dy)))continue
      const a=pts[j],b=pts[(j+1)%4]
      const shift=([x,y])=>[x-dx*s*.34,y-dy*s*.23]
      poly([a,b,shift(b),shift(a)],line(...a,...shift(a),dx+dy<0?'#1321385b':'#1727412f','#17253500'))
    }
  }
  // Raking light and cast palm shadows extend across the corners of the board.
  const leaves=[
    [-.05,.03,1.55],[1.02,.05,1.26],[-.025,.79,1.18],[1.023,.96,1.9],[.097,-.066,1.2],[.88,1.05,1.7],
  ]
  for(const [u,v,k] of leaves) {
    const s=tile*k/100
    c.save()
    c.translate(u*w+tile*.67,v*h+tile*.52)
    c.scale(s*1.24,s*1.21)
    c.globalAlpha=.125
    palm(c,313+u*120,true)
    c.restore()
  }
  rect(0,0,w,h,line(0,-h*.1,w,h,'#ffeb9b40','#ffe6a00c','#19376526'))
  for(const [u,v,k] of leaves) {
    c.save()
    c.translate(u*w,v*h)
    c.scale(tile*k/100,tile*k/100)
    palm(c,313+u*120)
    c.restore()
  }
  grade(c,w,h,stage)
  if(stage===0){
    c.globalCompositeOperation='screen'
    oval(w*.21,0,tile*4,tile*4,radial(w*.21,0,tile*4,'#fff2b395','#fff1af00'))
    c.globalCompositeOperation='source-over'
  }
  rect(0,0,w,h,radial(w*.5,h*.43,Math.max(h*.69,w*.61),'#19304300','#13253a00','#09192d5e'))
  return layer
}
