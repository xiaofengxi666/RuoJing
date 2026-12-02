export const SITES = {
  vane: { name: '溪边风标', x: -3.9, z: 10.6, color: '#76dfd0', area: '西南浅溪', clue: '沿水岸找挂着白布的风标。',
    hint: '用「疾风」吹动风标上的布叶。', done: '风标转动了，第一缕风往营地去了。' },
  reeds: { name: '芦滩叶桥', x: -7.0, z: 6.6, color: '#bce47b', area: '南侧芦滩', clue: '湿岸上还有几颗浅绿的种芽。',
    hint: '用「生长」催醒岸边种芽。', done: '取回了铃舌。叶桥下的水声传得更远了。' },
  relay: { name: '北坡引雷柱', x: 3.1, z: -10.8, color: '#b4b8ff', area: '北侧工坊', clue: '顺着工坊外的铜线找两根柱子。',
    hint: '用「落雷」分别给两根引雷柱充能。', done: '两根引雷柱已接通，铜线亮到了风车脚下。' },
};

const SPEAKERS = { traveler: '旅人', keeper: '守风人 · 阿榆' };
const NODES = {
  arrival: { scene: '风吟草甸', speaker: 'traveler', line: '风把这封信吹到了石径上。信封上写着……「寄给对岸每晚还亮着的灯」。', next: 'keeper' },
  keeper: { scene: '风车脚下', speaker: 'keeper', line: '那是我父亲寄出的最后一封信。收信人每天都来点灯，可这架风车停了半个月，信一直过不了河。', next: 'search' },
  search: { scene: '风车脚下', speaker: 'keeper', line: '溪边的风标卡住了，铃舌落在了浅滩，工坊的铜线也暗了。你看从哪儿顺路，就从哪儿开始。', label: '去找风停的地方' },
  dispatch: { scene: '风重新吹了起来', speaker: 'keeper', line: '纸已经折好了。父亲只写了六个字，「灯亮着，我就回」。那边的人还不知道他回不来了。',
    choices: [{ id: 'reply', text: '添一句「今晚我来点灯」' }, { id: 'seal', text: '把信原样寄出' }] },
  reply: { scene: '寄往对岸', speaker: 'traveler', line: '我把回话写在了自己的纸上，夹进信封。对岸亮起了第二盏灯，像是给我的回答。', label: '继续漫步' },
  seal: { scene: '寄往对岸', speaker: 'keeper', line: '我想让那封信先到。等天亮，我自己过河，把后来那些事慢慢讲给她听。', label: '继续漫步' },
};

export function dialogueNode(id) {
  const node = NODES[id];
  return { ...node, name: SPEAKERS[node.speaker] };
}
