import {ctx,canvas,stock,footage,crop,grid,color,ink,paper,acid,lilac,red,cream,local,headline,step,go,pop,at,sticker,glint,wipe,text,box,clip,shade} from './design.js'
import {logo,opening,idea,experts,rules,closing} from './creation.js'
import {magicTitle,workshop,editTitle,annotation,playTitle,playScreens,outdoor} from './magic.js'
import {deck,highway,animals,post,village,wrap,signoff} from './showcase.js'

const clipShot = (take, start, end, first, last) => async time => crop(await footage(take,first + at(time,start,end)*(last-first)))
const cuts = [
  [8,opening],[28,idea],[44,experts],[56,rules],[64,clipShot('fly',56,64,0,236)],
  [68,magicTitle],[80,workshop],[88,clipShot('light',80,88,0,191)],[92,editTitle],[108,annotation],
  [114,clipShot('red',108,114,0,178)],[118,playTitle],[126,playScreens],[132,outdoor],
  [136,deck],[144,highway],[152,animals],[160,post],[168,village],[176,wrap],[182,signoff],[193,closing],
]
const swipes=[[8,acid],[28,lilac,true],[44,acid],[64,lilac,true],[68,acid],[88,acid],[92,lilac,true],[114,lilac],[126,acid,true],[132,lilac],[144,acid],[152,lilac,true],[160,acid],[168,lilac,true],[176,lilac]]
function poster() {
  grid(0)
  for(let index=0;index<3;index++) {
    const left=[1110,1450,1582][index],top=[289,409,739][index]
    local(left,top,1,[-.16,.135,.22][index],()=>{
      shade(()=>box(-242,-171,484,342,42,[acid,red,lilac][index],ink,6))
      clip(-217,-145,434,290,26,()=>crop(['rush','meadow','courier'][index],-217,-145,434,290))
    })
  }
  sticker('spirit',1344,559,883,.019)
  sticker('coin',846,896,174,-.23);sticker('pad',1651,197,327,.2)
  glint(1775,743,74,acid,.19);glint(952,214,54,cream,.24)
  logo(421,202,.49)
  headline('从一个念头',499,467,172,paper,1,.895)
  headline('到一个世界',499,684,172,acid,1,.895)
  text('AI 游戏创作工作室',145,895,52,lilac,700,'left','Ruojing',3)
}
async function draw(frame) {
  ctx.save()
  ctx.imageSmoothingEnabled=true
  ctx.imageSmoothingQuality='high'
  color(ink)
  if(frame===-1) poster()
  else {
    const time=frame/60*128/60
    const scene=cuts.find(([end])=>time<end)[1]
    await scene(time)
    for (const [cut,shade,flip] of swipes) wipe(time,cut,shade,flip)
  }
  ctx.restore()
}
async function postFrame(frame) {
  const blob = await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.985))
  const response = await fetch('/take/'+frame,{method:'POST',body:blob})
  if(!response.ok)throw Error('Frame '+frame)
}
window.batch = async list => {
  let sent
  for(const frame of list) {
    await draw(frame)
    await sent
    sent=postFrame(frame)
  }
  await sent
}
await stock()
window.ready=true
