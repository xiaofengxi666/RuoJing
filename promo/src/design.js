export const canvas = document.querySelector('canvas')
export const ctx = canvas.getContext('2d', {alpha:false, willReadFrequently:true})
export const ink = '#0a090f', paper = '#fffdf7', acid = '#b4fa18', lilac = '#a89aff', red = '#ff485b', cream = '#ffe5cf', ice = '#78ebed'
export const tau = Math.PI*2
export const clamp = value => Math.max(0, Math.min(1, value))
export const mix = (from, to, amt) => from + (to-from)*amt
export const at = (time, start, end) => clamp((time-start)/(end-start))
export const ease = value => value*value*(3-2*value)
export const out = amount => 1-(1-amount)**4
export const back = amount => 1 + 2.45*(amount-1)**3 + 1.45*(amount-1)**2
export const step = (time, start, end) => ease(at(time,start,end))
export const go = (time, start, end) => out(at(time,start,end))
export const pop = (time, start, end) => back(at(time,start,end))
export const pulse = (time, start, length=.44) => Math.sin(at(time,start,start+length)*Math.PI)
export const jitter = seed => (Math.sin(seed*1732.34+11.3)*89127.5%1+1)%1
export const images = {}
const movies = new Map()
const file = (name, frame) => '/shots/'+name+'-'+frame+(name==='spirit'?'.png':'.jpg')
async function image(url) {
  const response = await fetch(url)
  if (!response.ok) throw Error(url)
  return createImageBitmap(await response.blob())
}
export async function stock() {
  await Promise.all([document.fonts.load('900 96px Ruojing','若境'),document.fonts.load('400 96px Poster'),document.fonts.load('500 48px Ruojing','试玩')])
  const list = {logo:'/art/logo.png',mascot:'/art/mascot.webp',village:'/meadow/assets/opening.webp',
    meadow:file('fly',53),aerial:file('fly',0),before:file('look',89),after:file('red',0),game:file('play',44),
    rush:file('rush',120),courier:file('courier',92),drop:file('drop',110),tiles:'/art/example-covers/tile-stack.png',
    sprint:file('field',70),thunder:file('thunder',76),spirit:file('spirit',60)}
  const objects = ['gem','heart','star','coin','pad','tree','chest','lamp','wizard']
  for (const name of objects) list[name] = '/shots/'+name+'.png'
  await Promise.all(Object.entries(list).map(async ([name,url]) => {
    let texture = await image(url)
    if (objects.includes(name) && name!=='wizard') {
      const buffer = new OffscreenCanvas(texture.width, texture.height)
      const paint = buffer.getContext('2d')
      paint.filter = 'saturate(1.68) contrast(1.15)'
      paint.drawImage(texture,0,0)
      texture = buffer.transferToImageBitmap()
    }
    images[name] = texture
  }))
}

export async function footage(name, frame) {
  const url = file(name,Math.round(frame))
  if (!movies.has(url)) movies.set(url,await image(url))
  if (movies.size>9) {
    const oldest = movies.keys().next().value
    movies.get(oldest).close()
    movies.delete(oldest)
  }
  return movies.get(url)
}
export function local(left, top, scale, angle, draw, alpha=1, stretch=scale) {
  if (scale<=.0005 || alpha<=0) return
  ctx.save()
  ctx.translate(left,top)
  ctx.rotate(angle)
  ctx.scale(scale,stretch)
  ctx.globalAlpha *= clamp(alpha)
  draw()
  ctx.restore()
}
export function color(tone) {
  ctx.fillStyle = tone
  ctx.fillRect(0,0,1920,1080)
}
export function box(left,top,width,height,radius,fill,stroke,weight=2) {
  ctx.beginPath()
  ctx.roundRect(left,top,width,height,radius)
  if (fill) { ctx.fillStyle=fill;ctx.fill() }
  if (stroke) { ctx.strokeStyle=stroke;ctx.lineWidth=weight;ctx.stroke() }
}
export function clip(left,top,width,height,radius,draw) {
  ctx.save();box(left,top,width,height,radius);ctx.clip();draw();ctx.restore()
}
export function shade(draw,blur=50,distance=20,tint='#0000005c') {
  ctx.save();ctx.shadowBlur=blur;ctx.shadowColor=tint;ctx.shadowOffsetY=distance;draw();ctx.restore()
}
export function dot(left,top,radius,fill,stroke,weight=2) {
  ctx.beginPath();ctx.arc(left,top,radius,0,tau)
  if(fill){ctx.fillStyle=fill;ctx.fill()}
  if(stroke){ctx.lineWidth=weight;ctx.strokeStyle=stroke;ctx.stroke()}
}
export function line(points, tone, weight=5, percent=1) {
  if (points.length<2 || percent<=0) return
  ctx.beginPath();ctx.moveTo(...points[0])
  const end = (points.length-1)*clamp(percent)
  for (let index=1;index<=end;index++) ctx.lineTo(...points[index])
  if (end%1) {
    const prev=points[Math.floor(end)], next=points[Math.ceil(end)]
    ctx.lineTo(mix(prev[0],next[0],end%1),mix(prev[1],next[1],end%1))
  }
  ctx.lineCap='round';ctx.lineJoin='round';ctx.lineWidth=weight;ctx.strokeStyle=tone;ctx.stroke()
}
export function path(shape,fill,stroke,weight=4) {
  const vector = new Path2D(shape)
  if (fill) {ctx.fillStyle=fill;ctx.fill(vector)}
  if (stroke) {ctx.lineWidth=weight;ctx.strokeStyle=stroke;ctx.lineJoin='round';ctx.lineCap='round';ctx.stroke(vector)}
}
export function text(copy,left,top,size,tone=paper,weight=800,align='center',face='Ruojing',spacing=0) {
  ctx.font = `${weight} ${size}px ${face},sans-serif`
  ctx.textAlign=align;ctx.textBaseline='alphabetic';ctx.letterSpacing=spacing+'px'
  const metrics=ctx.measureText(copy)
  ctx.fillStyle=tone
  ctx.fillText(copy,left,top+(metrics.actualBoundingBoxAscent-metrics.actualBoundingBoxDescent)/2)
  ctx.letterSpacing='0px'
  return metrics.width
}
export function headline(copy,left,top,size,tone,progress=1,width=.89,tilt=0) {
  const chars = Array.from(copy)
  const advance = size*.976
  local(left,top,width,tilt,()=>{
    for(const [index,char] of chars.entries()) {
      const pct = at(progress, .34*index/chars.length, .62+.34*index/chars.length)
      const shift = (index-(chars.length-1)/2)*advance
      local(shift, (1-out(pct))*size*.52, .77+.23*back(pct), (1-out(pct))*.12,()=>{
        text(char,0,0,size,Array.isArray(tone)?tone[index]:tone,900)
      },at(pct,0,.35))
    }
  },1,1)
}
export function sticker(item,left,top,width,angle=0,alpha=1) {
  const picture=typeof item==='string'?images[item]:item
  const height=width*picture.height/picture.width
  local(left,top,1,angle,()=>ctx.drawImage(picture,-width/2,-height/2,width,height),alpha)
}
export function crop(source,left=0,top=0,width=1920,height=1080,zoom=1,focusX=.5,focusY=.5) {
  const picture=typeof source==='string'?images[source]:source
  const ratio=Math.max(width/picture.width,height/picture.height)*zoom
  const wide=width/ratio,tall=height/ratio
  const startX=Math.min(picture.width-wide,Math.max(0,focusX*picture.width-wide/2))
  const startY=Math.min(picture.height-tall,Math.max(0,focusY*picture.height-tall/2))
  ctx.drawImage(picture,startX,startY,wide,tall,left,top,width,height)
}
const grids=new Map()
export function grid(time=0,base=ink,bright=false) {
  const key=base+bright
  if(!grids.has(key)) {
    const buffer=new OffscreenCanvas(2080,1240)
    const paint=buffer.getContext('2d')
    paint.fillStyle=base;paint.fillRect(0,0,2080,1240)
    paint.fillStyle=bright?'#10082717':'#b5a0fa0c'
    for(let col=0;col<2080;col+=40) paint.fillRect(col,0,1,1240)
    for(let row=0;row<1240;row+=40) paint.fillRect(0,row,2080,1)
    grids.set(key,buffer.transferToImageBitmap())
  }
  ctx.drawImage(grids.get(key),-(time*2.2%40),-(time*1.2%40))
}
export function glint(left,top,size,tone=paper,angle=0) {
  local(left,top,size/50,angle,()=>path('M0 -50 Q4 -5 43 0 Q4 4 0 50 Q-4 5 -43 0 Q-4 -5 0 -50Z',tone))
}
export function icon(which,left,top,size,tone=paper) {
  const shapes={
    plus:'M0 -15V15 M-15 0H15', arrow:'M0 16V-15 M-15 -1L0 -16L15 -1', down:'M-9 -4L0 5L9 -4',
    picture:'M-17 -14H17V14H-17Z M-17 9L-7 -1L0 6L9 -4L17 5 M-8 -7H-7',
    download:'M0 -19V5 M-11 -5L0 6L11 -5 M-17 7V15H17V7',
    tick:'M-16 1L-6 11L17 -12', folder:'M-18 13V-14H-4L1 -8H18V13Z M-17 -4H16',
    code:'M-11 -10L-21 0L-11 10M11 -10L21 0L11 10M4 -17L-4 17',
    monitor:'M-19 -14H19V10H-19Z M0 11V17M-9 17H9', phone:'M-10 -18H10V18H-10Z M-3 13H3',
    rule:'M-18 -15H-6V-3H-18ZM6 4H18V16H6Z M-5 -9H11V3M-12 -2V10H5',
    pen:'M-15 15L-12 4L9 -17L17 -9L-4 12Z M4 -12L12 -4 M-12 4L-4 12',
    user:'M-15 15Q-15 3 0 3Q15 3 15 15M-7 -8A7 7 0 1 0 7 -8A7 7 0 1 0 -7 -8',
    close:'M-10 -10L10 10M-10 10L10 -10', play:'M-10 -15L15 0L-10 15Z',
    flag:'M-13 18V-16Q-5 -22 2 -16Q9 -11 17 -16V3Q11 8 2 3Q-5 -2 -13 3',
    undo:'M-15 -3H4Q16 -3 16 8Q16 16 7 16H-6M-6 -13L-16 -3L-6 7',
    mouse:'M-13 -6Q-13 -19 0 -19Q13 -19 13 -6V6Q13 19 0 19Q-13 19 -13 6Z M0 -11V-4',
  }
  local(left,top,size/40,0,()=>path(shapes[which],which==='play'?tone:null,tone,3.55))
}
export function cursor(left,top,size=1,style='arrow',click=0,angle=0) {
  const shapes = {
    arrow:'M1 4Q0 -2 6 1L65 33Q73 38 64 41L43 46L59 69Q62 74 56 78L49 82Q44 85 40 80L25 56L11 73Q6 78 6 69Z',
    hand:'M-2 44L-2 5C-2 -8 15 -9 15 5V29C16 17 33 18 33 29V34C35 23 51 24 51 36V42C55 32 70 34 70 47V64C70 89 56 100 34 100H23Q12 100 4 91L-27 56Q-34 46 -26 41Q-19 36 -11 46L-2 55Z',
    pencil:'M0 0L7 -32L71 -96Q76 -101 82 -95L95 -82Q100 -77 96 -72L32 -8Z',
  }
  local(left,top,size*(1-.16*click),angle,()=>{
    ctx.save();ctx.translate(0,5);path(shapes[style],ink,ink,13);ctx.restore()
    path(shapes[style],paper,paper,13);path(shapes[style],paper,ink,5.5)
    if(style==='pencil'){
      path('M3 -3L6 -18L18 -6Z',ink);path('M10 -32L64 -86L86 -64L32 -10Z',lilac,ink,5)
      line([[54,-75],[76,-53]],ink,4)
    }
    if(click>.01) for (let index=0;index<4;index++) {
      const theta=2.7+index*.85
      const pos=dist=>[Math.cos(theta)*dist,Math.sin(theta)*dist]
      line([pos(26),pos(27+click*29)],paper,6)
    }
  })
}
export function wipe(time,cut,tone=acid,flip=false) {
  if(time<cut-.5||time>cut+.5) return
  const progress=step(time,cut-.5,cut+.5)
  const start=mix(-2360,2110,progress)
  ctx.save()
  if(flip){ctx.translate(1920,0);ctx.scale(-1,1)}
  ctx.transform(1,0,-.145,1,0,0)
  ctx.fillStyle=tone===acid?lilac:acid;ctx.fillRect(start,-10,2350,1100)
  ctx.fillStyle=tone;ctx.fillRect(start+230,-10,2120,1100)
  ctx.restore()
}
