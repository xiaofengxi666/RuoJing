import {ctx,ink,paper,acid,lilac,red,cream,ice,tau,clamp,mix,at,ease,out,step,go,pop,pulse,jitter,images,footage,local,color,box,clip,shade,dot,line,path,text,headline,sticker,crop,grid,glint,icon,cursor} from './design.js'

const library=[
  ['tiles','叠叠消',cream],['courier','山间邮差',lilac],['rush','雾潮突围',acid],['drop','萌兽合成乐','#ff9a62'],['village','风吟草甸',red],
]
export function deck(time) {
  grid(time)
  const close=step(time,135.28,136.13)
  const expand=go(time,132,133.27)
  headline('下一局玩什么？',1019,173-430*close,155,paper,at(time,132,132.9),.945)
  for (const index of [0,4,1,3,2]) {
    const [image,copy,tint]=library[index]
    const spread=index-2
    const main=index===2
    const scale=(main?1:.835)*pop(time,132.05+Math.abs(spread)*.15,133.05+Math.abs(spread)*.12)
    const angle=spread*.123*(1-close)
    local(960+spread*322*expand,623+Math.abs(spread)*54+(1-expand)*321+(main?-18*close:close*742),scale*(1+(main?close*3.59:0)),angle,()=>{
      shade(()=>box(-265,-269,530,538,48,tint,ink,5),42,17)
      clip(-236,-240,472,372,26,()=>{
        crop(image,-236,-240,472,372,1,index===1?.32:.5,index===3?.78:.5)
      })
      if (spread>0) text(copy,222,195,48,ink,900,'right')
      else text(copy,-223,195,main?58:48,ink,900,'left')
      if (main) icon('play',195,197,51,ink)
    })
  }
  if(time>133.37) {
    const select=go(time,133.46,134.46)
    cursor(1587-429*select,1228-415*select,1.32*(1-close),'hand',pulse(time,134.43))
  }
}
function nameTag(time,copy,tone,code) {
  const show=go(time,.33,1.13)*(1-step(time,4.45,5.38))
  local(312-670*(1-show),129,1,-.062,()=>{
    ctx.font='900 56px Ruojing'
    const width=ctx.measureText(copy).width
    box(-248,-55,width+175,110,22,tone,ink,4)
    text(code,-184,-1,53,ink,400,'center','Poster')
    line([[-126,-32],[-126,32]],ink,3)
    text(copy,-101,0,56,ink,900,'left')
  })
}
export async function highway(time) {
  const amount=at(time,136,144)
  crop(await footage('rush',amount*280),0,0,1920,1080,1.09+amount*.17,.475,.558)
  nameTag(time-136,'雾潮突围',acid,'01')
}
export async function animals(time) {
  const amount=at(time,144,152)
  const pos=amount*264
  const samples=await Promise.all([footage('drop',(pos+93)%269),footage('drop',pos),footage('drop',(pos+174)%269)])
  color('#ffae48')
  for(let index=0;index<16;index++) {
    const angle=tau*(index/16+amount*.019)
    local(960,590,1,angle,()=>path('M0 0L1522 -127V127Z','#ffbd63'))
  }
  for(const index of [0,2,1]) {
    const isMain=index===1,side=index-1
    const scale=isMain?1.64:1.25
    const lift=go(time,144,145.3)
    const tilt=side*(.136+.028*Math.cos(time*1.67))
    local(960+side*635*lift,540+Math.abs(side)*(44+26*Math.cos(time*1.34)),scale,tilt,()=>{
      shade(()=>box(-194,-314,388,628,31,isMain?ink:paper,ink,3),37,16,'#70290060')
      clip(-180,-300,360,600,19,()=>ctx.drawImage(samples[index],-180,-300))
    })
  }
  nameTag(time-144,'萌兽合成乐',lilac,'02')
}
export async function post(time) {
  const amount=at(time,152,160)
  const picture=await footage('courier',amount*265)
  const pan=step(amount,.19,.97)
  const followX=.326+.16*pan
  const followY=.61-.22*step(amount,0,.46)+.11*step(amount,.56,.93)
  crop(picture,0,0,1920,1080,1.46-.37*step(amount,.67,1),followX,followY)
  nameTag(time-152,'山间邮差',cream,'03')
  for(let index=0;index<3;index++) {
    const appear=pop(time,158.06+index*.22,158.72+index*.22)
    sticker('star',1500+index*123,878-Math.sin(index*Math.PI/2)*28,157*appear,.15*(index-1))
  }
}
export async function village(time) {
  crop(await footage('thunder',at(time,160,168)*236))
  nameTag(time-160,'风吟草甸',red,'04')
}
export function wrap(time) {
  grid(time)
  const action=go(time,168,169.34)
  const fold=step(time,171.62,172.71)
  const exit=step(time,175.17,176)
  const pos=step(time,169.45,171.33)
  local(960,540+650*(1-action),1-exit*.44,0,()=>{
    headline('把作品带走',0,-312-exit*499,191,acid,at(time,168,169.1),.96)
    local(0,49,(1-fold)*.98,0,()=>{
      box(-730,-180,1460,360,45,'#201e29','#4c4961',3)
      clip(-694,-145,484,290,22,()=>crop('village',-694,-145,484,290))
      text('风吟草甸',-153,-41,64,paper,900,'left')
      text('HTML5 · 3D',-149,64,39,'#aaa6bd',500,'left')
      local(449,13,1-.1*pulse(time,171.39,.44),0,()=>{
        box(-199,-78,398,156,29,time>171.49?acid:lilac)
        icon('download',-126,0,57,ink);text('下载源码',39,0,55,ink,900)
      })
      cursor(905-443*pos,598-538*pos-65*Math.sin(pos*Math.PI),1.8,'arrow',pulse(time,171.4,.47))
    })
    const amount=pop(time,172.33,173.47)
    local(0,99,amount,.16*(1-amount),()=>{
      path('M-258 -159 Q-258 -194 -221 -194H-77 L-19 -145 H218 Q258 -145 258 -106 V153 H-258Z','#6750ca')
      for (let index=0;index<3;index++) {
        const appear=pop(time,172.15+.29*index,173.28+.29*index)
        local((index-1)*88,-29-(1-appear)*368,appear,(index-1)*.22,()=>{
          box(-103,-141,206,282,16,[paper,lilac,cream][index],ink,5)
          if(index===1) icon('code',0,-58,94,ink)
          if(index===0) icon('picture',0,-62,79,ink)
          if(index===2) icon('rule',0,-62,71,ink)
        })
      }
      path('M-268 -57Q-270 -77 -245 -77H245Q270 -77 268 -54L244 153Q242 182 212 182H-213Q-244 182 -246 152Z',lilac,'#21172c',4)
      text('风吟草甸.zip',0,48,58,ink,900)
      glint(-326,-131,52,acid,time*.2);glint(341,84,35,paper,time*.47)
      glint(302,-228,67,cream,time*.43)
    })
  },1-exit)
}
export function signoff(time) {
  color(lilac)
  const goNext=step(time,177.55,178.54)
  const aperture=step(time,181.29,182.17)
  headline('从一个念头',960-191*goNext,536-164*goNext,287,ink,at(time,176,177.01),.934)
  headline('到一个世界',1162,699,287,ink,at(time,177.91,179.17),.934)
  const enter=pop(time,178.84,180.11)
  glint(1579,307,155*enter,acid,.25+time*.023)
  glint(1579,307,81*enter,ink,.25+time*.023)
  glint(306,744,93*enter,paper,-.28)
  glint(422,611,38*enter,acid,.2)
  if(aperture>0){glint(1579-619*aperture,307+233*aperture,81+4800*aperture,ink,.25+time*.023)}
}
