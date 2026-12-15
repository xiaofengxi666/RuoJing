import { pen, randomStream } from './paint.js'

const tau=Math.PI*2

function crane(c,sign){
  const {p,poly,rect,line,oval}=pen(c)
  const dark='#372b35',steel='#614038',paint='#ed893e',edge='#ffda88'
  c.save()
  c.scale(sign,1)
  oval(-12,3,77,29,'#23344055')
  p('M-39 -12 L18 -18 L47 -2 V7 L-17 16 L-39 5Z',dark)
  p('M-39 -12 L18 -18 L47 -2 L-17 8Z',line(-39,-17,45,5,'#ffe0a1','#b1714b'),steel,2)
  for(const x of [-24,12]) {
    poly([[x-6,0],[x-4,-78],[x+3,-78],[x+7,0]],steel,dark,2)
    rect(x-4,-72,2,66,paint)
  }
  p('M-27 -3 L11 -67 M12 -3 L-25 -66',null,dark,4)
  p('M-27 -3 L11 -67 M12 -3 L-25 -66',null,paint,2)
  p('M-41 -85 H30 V-68 H-41Z',paint,dark,3)
  rect(-41,-83,70,3,edge)
  for(let x=-35;x<28;x+=8)rect(x,-76,4,6,dark)
  p('M-20 -87 L-4 -127 H6 L18 -85 H9 L1 -113 L-11 -87Z',paint,dark,2)
  p('M-64 -79 L0 -125 L112 -112 M-49 -78 L0 -122 L75 -104 M100 -99 V-49 L108 -55 V-101',null,dark,1.5)
  p('M100 -54 L104 -47 L108 -55 L105 -39 L101 -34 L98 -40',null,dark,3)
  p('M-66 -90 L115 -116 V-102 L-66 -74Z',paint,dark,2)
  for(let i=0;i<12;i++){
    const x=-60+i*14,y=-89-i*2.1
    poly([[x,y],[x+12,y-2],[x+5,y+9]],dark)
  }
  p('M-65 -89 L113 -115',null,edge,2)
  rect(-69,-93,24,32,dark)
  rect(-66,-90,19,8,steel)
  p('M4 -91 L32 -96 L41 -77 L37 -66 H5Z',paint,dark,2)
  p('M11 -89 L29 -92 L34 -79 L11 -78Z',line(12,-91,35,-74,'#fff6b9','#668baa','#273348'),dark,2)
  rect(19,-90,2,12,dark)
  oval(2,-129,3,3,'#ff4930',dark,1)
  c.restore()
}

function ferry(c) {
  const {p,line,oval,rect}=pen(c)
  c.save()
  c.rotate(.46)
  oval(5,5,38,76,'#03324955')
  p('M-26 56 Q-40 -36 0 -81 Q40 -36 26 56Z','#273241','#cfecec',1.5)
  p('M-25 49 Q-38 -45 0 -85 Q38 -45 25 49Z',line(-26,-41,35,-37,'#ffe8be','#fffdf1','#b1bfc2'),'#485660',1.6)
  p('M-19 43 Q-31 -36 0 -75 Q31 -36 19 43Z','#b68255','#895a40',1.2)
  for(let x=-15;x<=15;x+=6)rect(x,-35,1.5,75,'#ffd591')
  p('M-18 24 V-23 L-10 -34 H10 L19 -21 V24Z','#214865','#fff6ea',3)
  p('M-16 20 L-14 -10 L-8 -16 H11 L16 -8 V20Z','#fafbda','#512d34',1.6)
  rect(-15,3,30,7,'#de552e')
  p('M-6 -15 L6 -45 L4 -13',null,'#333647',2)
  oval(-8,32,7,8,'#ff733e','#fff8df',2)
  oval(-8,32,4,4,'#76584c')
  c.restore()
}

export function landmarks(c,g) {
  const {w,h,cy,cx,tile:s,stage,tall}=g
  const {rect,line,oval,radial,poly}=pen(c)
  if(stage===1){
    const rng=randomStream(301)
    // Fine salt streaks following the reflection of the setting sun.
    c.save()
    c.globalCompositeOperation='screen'
    rect(0,0,w,h,radial(w*.18,0,h*.78,'#ffcc83c3','#ffc25d14','#ffae8e00'))
    for(let j=0;j<230;j++){
      const px=w*.18+(rng()-.5)*s*(1+2*rng()),py=rng()*h
      const length=(.05+rng()*.32)*s
      oval(px,py,length,s*(.004+rng()*.014),line(px-length,0,px+length,0,'#feb47b00','#fff8bfba','#feb47b00'))
    }
    c.restore()
    c.save()
    c.translate(cx-s*(tall?2.58:5.2),cy-s*(tall?2.1:.11))
    c.scale(s*.014,s*.014)
    crane(c,1)
    c.restore()
  }
  if(!tall && w/s>12.6){
    c.save()
    c.translate(cx-s*5.68,cy+s*.84)
    c.scale(s*.008,s*.008)
    ferry(c)
    c.restore()
  }
  if(stage===2) {
    // Deep-water cable, with paired navigation lights.
    const pts=[]
    for(let j=0;j<7;j++){
      const a=g.project((tall?1:3)+.37*j,-g.depth*.5-.19+Math.sin(j*.5)*.2)
      pts.push([a.x,a.y])
    }
    poly(pts,null,'#12304c',s*.04,false)
    for(const [x,y] of pts) {
      oval(x,y,.065*s,.049*s,'#65efff','#11466e',s*.017)
      oval(x,y,.025*s,.02*s,'#e2ffff')
    }
  }
}

function lighthouse(c,g,t) {
  const {oval,poly,line,radial}=pen(c)
  const {cx,cy,tile,stage,tall}=g
  const s=tile*(tall?.66:.83)
  const x=cx+tile*(tall?2.64:5.12),y=cy-tile*(tall?3.26:.92)-s*1.23
  const glow=stage===0?.12:stage===1?.59:1
  c.save()
  c.translate(x,y)
  c.globalCompositeOperation='screen'
  c.globalAlpha=glow
  oval(0,0,s*.68,s*.68,radial(0,0,s*.68,'#fff6bd','#ffc26445','#ffbe5000'))
  oval(0,0,s*.15,s*.09,'#ffffd6')
  c.save()
  c.scale(s,s*.61)
  c.rotate(t*.58+2.64)
  poly([[0,-.07],[6,-1.05],[6,1.05],[0,.07]],line(0,0,6,0,'#fff5b796','#ffe4a926','#ffe9a000'))
  poly([[0,0],[5,-.84]],null,'#fff3c719',.019,false)
  c.restore()
  c.restore()
}

function bird(c,x,y,size,t,shadow){
  const {p}=pen(c)
  c.save()
  c.translate(x,y)
  c.rotate(.14)
  c.scale(size,size)
  const flap=Math.sin(t*8)*Math.max(0,Math.sin(t*.79))
  for(const sign of [1,-1]){
    c.save()
    c.scale(1,sign)
    c.rotate(-flap*.22)
    c.scale(1,1-flap*.29)
    p('M-6 1 Q-7 -8 1 -14 L-7 -29 Q6 -23 9 -13 L5 -3 L0 3Z',shadow?'#12364c':'#fffbe6')
    if(!shadow)p('M-7 -29 Q4 -24 7 -17 L0 -21Z M-6 0 L0 -9 L6 -12 L1 -2Z','#70849b')
    c.restore()
  }
  p('M-14 -4 L-6 -2 L6 -3 Q12 0 6 3 L-6 2 L-14 4 L-10 0Z',shadow?'#12364c':'#fffbee')
  if(!shadow)p('M8 -2 L15 0 L8 2Z','#e69332')
  c.restore()
}

export function atmosphere(c,g,t,still) {
  const {w,h,tile,stage}=g
  const {p,poly,oval,radial,line}=pen(c)
  lighthouse(c,g,still?0:t)
  // Amber and cyan pilot lights mark equipment in low visibility.
  for(const cell of g.cells) {
    if(cell.ch!=='X')continue
    const {x,y,scale}=cell.center
    c.save()
    c.translate(x,y)
    c.scale(scale*.01,scale*.01)
    if(stage!==0) {
      const hue=stage===2?'#6ef8ff':'#ffca5a'
      const size=still?16:19+Math.sin(t*2+cell.y)*3
      oval(-29,-29,size,size,radial(-29,-29,size,hue+'df',hue+'00'))
      oval(-29,-29,3,3,'#f6fff2')
    }
    c.restore()
  }
  if(still)return
  if(stage===2){
    c.save()
    c.globalAlpha=.23
    c.strokeStyle='#a1d9ff'
    c.lineWidth=Math.max(.8,tile*.011)
    c.beginPath()
    for(let i=0;i<88;i++){
      const px=((i*.36434-t*.142)%1+1)%1*w,py=((i*.7376+t*1.24)%1)*h
      c.moveTo(px,py)
      c.lineTo(px-.05*tile,py+tile*.18)
    }
    c.stroke()
    c.restore()
  }else{
    const beat=t%23
    if(beat<8||beat>18)return
    c.save()
    for(let j=0;j<3;j++){
      const x=((beat-8)/10*1.38-.14)*w-j*tile*.41
      const y=h*.13+(x/w)*h*.15+Math.sin(beat*.6+j)*tile*.33
      const s=tile*(.008-j*.0012)
      c.globalAlpha=.17
      bird(c,x+tile*.88,y+tile*.56,s,t+j*.5,true)
      c.globalAlpha=.82
      bird(c,x,y,s,t+j*.5,false)
    }
    c.restore()
  }
}
