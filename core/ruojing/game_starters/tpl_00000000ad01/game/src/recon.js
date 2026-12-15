// Group by wave and species. Several formations can share the same gate.
import { HZ, SCHEDULES, STAGES, FOES, enemyHealth, onPath, routeLength, clamp } from './rules.js'
import { creature } from './actors.js'
import { pen } from './paint.js'

const catalog=SCHEDULES.map((schedule,stage)=>{
  const rows=[]
  for(const entry of schedule){
    const {wave,kind,lane}=entry
    let group=rows.find(a=>a.wave===wave&&a.kind===kind)
    if(!group){
      const color=FOES[kind].air?'#62edff':kind==='crown'?'#ff836d':'#ffdb5b'
      group={index:rows.length,wave,kind,color,entries:[],lanes:new Set(),gates:new Map()}
      rows.push(group)
    }
    group.entries.push(entry)
    group.lanes.add(lane)
    const gate=STAGES[stage].paths[lane][0].join(',')
    group.gates.set(gate,(group.gates.get(gate)||0)+1)
  }
  return rows
})
export const groups=stage=>catalog[stage]

export function describe(s,group,$){
  const {kind,entries,wave,color}=group, mob=FOES[kind]
  const first=entries[0].tick/HZ, last=entries[entries.length-1].tick/HZ
  const timing=(first===last?first:first+'–'+last)+' 秒'
  const role=mob.air?'空中':kind==='crown'?'首领':'地面'
  $('recon').style.setProperty('--signal',color)
  $('recon-heading').textContent='第 '+(wave+1)+' 波　/　路线预览'
  $('scan-data').innerHTML='<h2 id="target-name">'+mob.name+' ×'+entries.length+
    '<em>'+role+'</em><small>开战后 '+timing+'进场</small></h2>'+
    '<div class="parameters"><span>生命 <b>'+enemyHealth(s,kind)+'</b></span><span>攻击 <b>'+mob.power+
    '</b></span><span>护甲 <b>'+mob.armor+'</b></span><span>移速 <b>'+mob.speed+'</b> 格/秒</span></div>'+
    '<p>'+mob.note+'</p>'
  const c=$('specimen').getContext('2d')
  c.clearRect(0,0,320,280)
  c.save()
  c.translate(145,kind==='crown'?250:kind==='ray'?244:kind==='shell'?226:200)
  const zoom=kind==='crown'?1.92:kind==='shell'||kind==='ray'?2.65:3.32
  c.scale(zoom,zoom)
  creature(c,{kind,id:0,dx:1},.2)
  c.restore()
}

// This is a diagram. Animate the route independently of combat, which stays
// paused. Pin counts are per gate, including lanes that split farther on.
export function trace(c,g,group,t,still) {
  const {color,kind}=group
  const {poly,rect,oval,radial,p}=pen(c)
  const paths=STAGES[g.stage].paths
  const runners=[]
  for(const lane of group.lanes){
    const path=paths[lane], length=routeLength(path)
    const pts=path.map(([x,y])=>{
      const projected=g.world(x,y,.015)
      return [projected.x,projected.y]
    })
    const weight=g.tile
    poly(pts,null,'#0a1c2cbf',weight*.29,false)
    poly(pts,null,color+'6b',weight*.205,false)
    poly(pts,null,color,Math.max(1,weight*.027),false)
    for(let step=0;step<length;step++){
      const a=onPath(path,step+.5)
      const pos=g.world(a.x,a.y,.018)
      c.save()
      c.translate(pos.x,pos.y)
      c.scale(pos.scale,pos.scale*g.pitch)
      c.rotate(Math.atan2(a.dy,a.dx)+(g.tall?Math.PI/2:0))
      p('M-.11 -.14 L.12 0 L-.11 .14 L-.05 0Z',color,'#172a3d',.024)
      c.restore()
    }
    const fraction=still?.36:.09+((t*.16+.16)%1)*.82
    runners.push(onPath(path,fraction*length))
  }
  for(const a of runners){
    const {x,y,scale}=g.world(a.x,a.y,.022)
    c.save()
    c.translate(x,y)
    c.scale(scale*.01,scale*.01)
    oval(0,0,47,22,radial(0,0,45,color+'cc',color+'15'),color,2.5)
    oval(0,0,33,14,'#102235b3')
    const size=kind==='crown'?.8:1
    c.scale(size,size)
    creature(c,{kind,id:0,dx:g.tall?-a.dy:a.dx,blocked:-1},still?0:t)
    c.restore()
  }
  for(const cell of g.cells){
    const n=group.gates.get(cell.x+','+cell.y)
    if(!n)continue
    const {x,y,scale}=cell.center
    const size=clamp(scale*.2,13,28)
    const mid=y+.09*scale
    c.save()
    rect(x-size*1.09,mid-size*.72,size*2.18,size*1.44,'#091a2e')
    rect(x-size,mid-size*.61,size*2,size*1.22,color)
    c.font='bold '+size+'px Arial'
    c.textAlign='center'
    c.textBaseline='middle'
    c.fillStyle='#091a2e'
    c.fillText('×'+n,x,mid+size*.05)
    c.restore()
  }
}
