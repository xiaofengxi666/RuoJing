// Field exercises are replays of legal commands, never snapshots or stat boosts.
// Each row starts at a simulation tick. Placement rows add x, y and direction.
// An optional caption explains the tactic from the player's perspective.
const drills = [
  [
    [0,2,6,4,2], [0,4,5,3,2], [0,'gate',3,4],
    [125,3,7,1,1], [170,'gate',3,2], [205,1], [267,4], [322,0],
    [360,'gate',3,2], [470,1], [511,4], [561,0],
  ],
  [
    [0,0,5,4,0], [0,4,3,3,0], [0,1,5,3,2], [0,'gate',2,1],
    [80,0], [99,5,4,4,0], [150,3,6,3,2], [160,'gate',7,4],
    [183,1], [183,4], [240,0], [272,5], [340,'gate',2,1], [400,0],
    [423,4], [443,1], [510,'gate',7,4], [560,0], [624,5], [663,4],
  ],
  [
    [0,0,6,3,3], [0,1,5,2,3], [0,2,6,2,3], [0,'gate',3,2],
    [70,4,7,2,3], [80,0], [110,1], [120,3,4,2,0], [170,'gate',8,3],
    [190,5,6,1,2], [240,0], [263,4], [300,5], [350,'gate',3,2], [370,1],
    [400,0], [503,4], [530,'gate',8,3], [560,0], [560,5], [630,1],
    [720,0], [743,4], [820,5], [871,3], [890,1],
  ],
]

const notes = [
  [
    [0,'砾岸守长桥，点铜轮让闪鳍退回弯道'],
    [125,'船医面向绯羽，保护两路守桥队员'],
    [170,'新一波可重新选闸，这次拦住岩甲'],
    [205,'白汀开启连射，优先处理浮翼'],
    [322,'趁波次间隙用绯羽的技能补充费用'],
    [360,'再开短桥的闸门，让海兽多走一次弯道'],
    [511,'夜珀的法术可以穿透岩甲'],
  ],
  [
    [0,'白汀和夜珀隔着中桥，面向彼此'],
    [80,'绯羽补充费用，灯柚守住中桥出口'],
    [150,'船医在两桥之间照看守桥人'],
    [160,'换闸拖住岩甲，先处理从中桥赶来的礁钳'],
    [340,'让回潮截住水母，白汀留意浮翼'],
    [510,'最后一波，换闸把闪鳍推向海湾'],
    [624,'灯柚开启雷光，拦住两股海兽'],
  ],
  [
    [0,'守住内港弯桥，先开两路共用的闸门'],
    [70,'夜珀对准汇流口，协助白汀拦截浮翼'],
    [120,'船医从侧面照看桥头和内港'],
    [170,'切换到侧翼的闸门，推回闪鳍'],
    [190,'灯柚站在交汇口，一次拦住两只'],
    [350,'回潮拖慢礁钳，让队员先应付岩甲'],
    [530,'渊冠无视回潮，用侧翼闸门拖住援兵'],
    [743,'等海兽汇合后施放凝星'],
    [871,'全队恢复，扛过渊冠的冲击'],
  ],
]

export function exercise(stage){
  return drills[stage].map(([tick,id,x,y,dir])=>({
    tick,
    command: id==='gate'?{type:'gate',x,y}:x==null?{type:'skill',id}:{type:'deploy',id,x,y,dir},
    note:notes[stage].find(([n])=>n===tick)?.[1]||'',
  }))
}

// The introductory cue follows the actual rehearsal order and disappears
// when the player recalls a starter or the suggested cell becomes occupied.
export function suggestion(s){
  if(s.stage!==0||s.phase!=='prep'||![0,1].every(id=>s.crew.some(u=>u.id===id)))return
  for(const [at,id,x,y,dir] of drills[0]){
    if(at>0)break
    if(id==='gate')continue
    if(!s.crew.some(u=>u.id===id))return {id,x,y,dir}
  }
}
