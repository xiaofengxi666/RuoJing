// All world-space cues are drawn relative to a tile, with the battlefield's
// foreshortening. They never alter the fixed-step combat clock.
import { pen } from './paint.js'
import { CREW, HZ, PULSE, inRange } from './rules.js'

const gold='#ffd367', white='#fffef1', turn=Math.PI*2

// Charge is part of the enemy's state, so the warning waits during freezes.
export function dangerZone(c,g,boss,time,still){
  if(!boss.rage || boss.pulse>PULSE.warning)return
  const {poly,oval,line}=pen(c)
  const progress=1-boss.pulse/PULSE.warning
  const strength=still?.19:.14+.11*progress+.025*Math.sin(time*14)
  const {x,y,scale}=g.world(boss.x,boss.y)
  c.save()
  for(const cell of g.cells){
    if(!['+','#'].includes(cell.ch)||Math.max(Math.abs(cell.x-boss.x),Math.abs(cell.y-boss.y))>PULSE.radius)continue
    const points=cell.corners(cell.z+.015,.03)
    c.globalAlpha=strength
    poly(points,'#ff3c2d')
    c.globalAlpha=.84
    for(let j=0;j<4;j++){
      const [px,py]=points[j],a=points[(j+1)%4],b=points[(j+3)%4]
      const end=([u,v])=>[px+(u-px)*.15,py+(v-py)*.15]
      poly([end(a),[px,py],end(b)],null,'#ff694f',Math.max(1.5,scale*.027),false)
    }
  }
  c.translate(x,y)
  c.scale(scale,scale*g.pitch)
  c.globalAlpha=.75
  oval(0,0,.69,.69,'#b918323b','#ff5c46',.046)
  c.beginPath()
  c.arc(0,0,.69,-turn*.25,turn*(progress-.25))
  c.lineWidth=.065
  c.strokeStyle=line(-1,0,1,0,gold,white)
  c.stroke()
  c.restore()
}

// Timed skills retain their emblem even when the initial cast has dissipated.
export function aura(c,u,dir,t){
  if(!u.active)return
  const {p,oval,poly,line,radial,star}=pen(c)
  const color=CREW[u.id].color
  c.save()
  c.globalAlpha=Math.min(1,u.active/(HZ*.32))
  oval(0,-3,46,22,radial(0,-3,44,color+'8c',color+'00'))
  if(u.id===2) {
    // Four separate panes make a bulwark, with the crest facing outwards.
    const side=dir===0?1:-1
    c.scale(-side,1)
    for(let i=0;i<4;i++){
      c.save()
      c.translate(-43+i%2*19,-37-Math.floor(i/2)*25+(i%2)*12+Math.sin(t*4+i)*2.4)
      p('M-12 -7 L0 -14 L12 -7 V7 L0 14 L-12 7Z',line(0,-13,4,12,'#ffeeaac9','#ffa4274d'),gold,1.5)
      p('M-9 1 V6 L0 11 L9 6',null,white,1.2)
      c.restore()
    }
  }else if(u.id===1){
    for(const sign of [-1,1]){
      c.save()
      c.scale(sign,1)
      c.translate(27+Math.sin(t*3)*5,-36+Math.cos(t*4)*3)
      p('M0 14 L5 -8 L23 -28 L18 -7 L10 -4 L13 -1Z',line(0,12,18,-18,'#4ea5ff45','#b4f8ffef'),white,1.3)
      star(16,-18,7,white)
      c.restore()
    }
  }else if(u.id===3){
    for(let i=0;i<3;i++){
      const t0=t*2.5+i*turn/3
      c.save()
      c.translate(Math.sin(t0)*38,-34+Math.cos(t0)*16)
      p('M-6 0 H6 M0 -6 V6',null,'#0c9280',5)
      p('M-6 0 H6 M0 -6 V6',null,white,3)
      c.restore()
    }
  }else if(u.id===5){
    for(let i=0;i<2;i++){
      const x=(i===0?-1:1)*(32+6*Math.cos(t*12+i))
      const path=[[x*.57,-73],[x,-60],[x*.74,-47],[x*1.4,-31],[x*1.1,-30],[x*.82,-9]]
      poly(path,null,'#fa9a369f',5,false)
      poly(path,null,'#fffaa5',2,false)
    }
  }
  c.restore()
}

export function signature(c,g,e,f,still) {
  const {p,oval,poly,star,line,radial}=pen(c)
  const {x,y,scale}=g.world(e.x,e.y,e.z)
  const color=CREW[e.id].color
  const rise=1-(1-f)**4
  const opacity=Math.min(1,(1-f)*1.7)
  c.save()
  // Delineate the exact caster tiles before the frost crystals melt.
  if(e.id===4){
    for(const cell of g.cells)if(inRange(e,cell)){
      const {x:px,y:py,scale:s}=cell.center
      const pts=cell.corners(cell.z+.018,.04)
      c.globalAlpha=.5*opacity
      poly(pts,'#9dbeff6b','#bfdfff',s*.023)
      c.globalAlpha=.81*opacity
      const variant=(cell.x*13+cell.y*7)%5
      for(let j=0;j<2;j++){
        const xx=px+(.32-j*.16)*s*(variant%2?-1:1), yy=py+s*.18
        const high=(.22+.045*variant+.18*j)*s*rise
        const top=xx+s*(j-.45)*.21
        poly([[xx-s*.076,yy],[top,yy-high],[xx+s*.09,yy-s*.04]],
          line(xx,yy-high,xx,yy,'#eaffff','#94c5ffc8','#8772ff4d'),'#d2f4ff',1)
        poly([[top,yy-high],[xx,yy],[xx+s*.09,yy-s*.04]],'#734eed9c')
      }
    }
  }
  c.translate(x,y)
  c.scale(scale*.01,scale*.01)
  c.globalAlpha=opacity
  if(e.id===0){
    c.scale(1,g.pitch)
    c.rotate(rise*turn*.92)
    p('M-143 0 C-107 -187 130 -189 154 0 Q81 -162 -143 0Z',line(-130,0,170,0,'#ff4c1800','#fa682b','#ffffbb'),white,2)
    p('M-150 0 Q-113 -114 31 -124 M73 102 Q128 64 131 0',null,'#ffdc6a',3)
    for(let i=0;i<8;i++){
      c.rotate(-.24)
      star(140-i*2,0,11-i,white,f*3)
    }
  } else if(e.id===1){
    for(const side of [-1,1]){
      c.save()
      c.scale(side,1)
      c.translate(10,-64)
      c.rotate(.55-.83*rise)
      for(let i=0;i<5;i++){
        c.rotate(.16)
        const l=rise*(98-i*7)
        const feather=[[0,11],[l*.5,-15],[l,-43+i*4],[l*.7,-11],[l*.36,3]]
        poly(feather,line(0,0,l,-35,'#508fff10','#8cedffaa',white),'#d7faffd6',1)
        star(l,-43+i*4,7,white)
      }
      c.restore()
    }
  }else if(e.id===2){
    for(let i=0;i<6;i++){
      const a=turn/6*i, b=a+turn/6-.045
      const v=angle=>[Math.cos(angle)*82,Math.sin(angle)*46]
      const [u,j]=v(a),[q,k]=v(b)
      const h=66*rise
      poly([[u,j],[u,j-h],[q,k-h],[q,k]],line(u,j,u,j-h,'#d6984105','#ffca561c','#ffeaa459'),'#ffdb729c',1.6)
      poly([[u,j-h],[q,k-h]],null,white,1.4,false)
    }
  }else if(e.id===3){
    for(let i=0;i<7;i++){
      const a=i*turn/7+f*.8
      const u=Math.cos(a)*rise*86,v=Math.sin(a)*rise*48-74*f
      oval(u,v,20,20,radial(u,v,20,color+'78',color+'00'))
      poly([[u-6,v],[u+6,v]],null,'#eaffeb',3,false)
      poly([[u,v-6],[u,v+6]],null,'#eaffeb',3,false)
    }
  }else if(e.id===5){
    const drift=still?0:Math.sin(f*19)*7
    for(const a of [-1,1]){
      const bolt=[[a*52,-170],[a*78,-120],[a*40+drift,-97],[a*66+drift,-85],[a*14,-36],[a*48,-44],[a*27,3]]
      poly(bolt,null,'#ffa8245c',10,false)
      poly(bolt,null,'#fffca8',3,false)
      star(a*23,-2,24,white,f)
    }
  }
  c.restore()
}
