import {loadStarter, picture} from '../vendor/ruojing-starters/game.js';
import {playStory} from '../vendor/ruojing-starters/story.js';

const {tuning, production, image: letter} = await loadStarter({
  art: 'assets/sealed-letter.svg', notes: [147, 220, 174, 262, 131, 196, 165, 247],
  effect: (_, next, previous) => next.flags.length > previous.flags.length ? 523 : 294,
});

const entries = {
  office: {heading: 'table', line: 'stamp', scene: 'office', place: '邮务所 · 黄昏', choices: [
    {id: 'ledger', to: 'log', flag: 'route'}, {id: 'straight', to: 'pier'},
  ]},
  log: {heading: 'tide', line: 'found', scene: 'office', place: '邮务所 · 潮汐簿', choices: [{id: 'pier', to: 'pier'}]},
  pier: {heading: 'bell', line: 'quay', scene: 'pier', place: '旧码头', choices: [
    {id: 'follow', to: 'room', requires: 'route'}, {id: 'wait', to: 'return'},
  ]},
  room: {heading: 'window', line: 'name', scene: 'room', place: '灯室', choices: [
    {id: 'ask', to: 'proof', flag: 'recipient'}, {id: 'leave', to: 'sill'},
  ]},
  proof: {heading: 'arrival', line: 'reader', scene: 'room', place: '灯室', choices: [
    {id: 'hand', to: 'opened', requires: 'recipient'}, {id: 'seal', to: 'sill'},
  ]},
  opened: {heading: 'readerTitle', line: 'openedLine', scene: 'room', ending: 'delivered'},
  sill: {heading: 'sillTitle', line: 'sillLine', scene: 'room', ending: 'leftAtSill'},
  return: {heading: 'returnTitle', line: 'returnLine', scene: 'pier', ending: 'returned'},
};
const strings = {
  '邮务所 · 黄昏': '邮务所 · 黄昏', '邮务所 · 潮汐簿': '邮务所 · 潮汐簿', '旧码头': '旧码头', '灯室': '灯室',
  table: '退回的信',
  stamp: '关门前，邮戳机里滑出一封旧信。地址只写着「涨潮时的灯下」，回信人落款是一年前的自己。',
  tide: '潮汐簿',
  found: '值班簿夹着灯塔旧钥匙。背面有一行铅笔字：钟响两下，沿黄梯去，不走浮桥。',
  bell: '雾里的两声钟',
  quay: '雾盖住了浮桥。岸边一盏矮灯亮了又灭，远处传来短促的两声钟。',
  window: '灯室里的绿窗',
  name: '钥匙转动，窗外的海忽然安静。守灯人接过信，指着封缄上的字问，寄信人是不是也写过这个名字。',
  arrival: '收信人',
  reader: '你展开执勤簿。她在同一页上签过三十一个夜晚，字迹和信封一模一样。',
  readerTitle: '灯亮的时候',
  openedLine: '她读完，只把「明天见」放进灯罩。旧港的第二盏灯就在那时亮起。',
  sillTitle: '窗台',
  sillLine: '清晨巡灯的人发现封口完好的一封信。海水越过第一阶黄梯，然后退去。',
  returnTitle: '原路折返',
  returnLine: '末班铃没有再响。你在退信簿上留下一格空白，把信带回邮务所。',
  ledger: '翻值班簿', straight: '直接去码头', pier: '带钥匙去码头', follow: '穿过黄梯上灯室',
  wait: '留在岸边等船', ask: '核对收信人的名字', leave: '把信留在窗台', hand: '当面交信', seal: '请她稍后打开',
  delivered: '结局 · 当面送达', leftAtSill: '结局 · 窗台上的信', returned: '结局 · 原封退回',
  late: '潮水漫过黄梯，今晚已无法上灯室。你把信放回邮袋。',
};

function illustrate(scene) {
  return picture(635, 392, '雾港一隅', ctx => {
    const inside = scene !== 'pier';
    const lamp = scene === 'room';
    ctx.fillStyle = inside ? '#ded2ae' : '#709999'; ctx.fillRect(0, 0, 635, 392);
    ctx.fillStyle = inside ? '#594a48' : '#335a60'; ctx.fillRect(0, 270, 635, 122);
    if (inside) {
      ctx.fillStyle = '#374e51'; ctx.fillRect(lamp ? 241 : 37, 32, 288, 212);
      ctx.fillStyle = '#afccc0'; ctx.fillRect(lamp ? 252 : 48, 43, 266, 190);
      ctx.fillStyle = '#567879'; ctx.fillRect(lamp ? 378 : 174, 43, 5, 190);
      ctx.fillRect(lamp ? 252 : 48, 147, 266, 6);
      ctx.fillStyle = '#b67653'; ctx.fillRect(72, 283, 496, 66);
      ctx.drawImage(letter, 286, 237, 156, 103);
      ctx.fillStyle = '#355456'; ctx.fillRect(103, 225, 74, 43);
      ctx.fillStyle = '#c59252'; ctx.beginPath(); ctx.moveTo(95, 239); ctx.lineTo(180, 239); ctx.lineTo(164, 204); ctx.lineTo(111, 204); ctx.fill();
    } else {
      ctx.fillStyle = '#a7beb7'; ctx.fillRect(0, 155, 635, 85);
      ctx.fillStyle = '#56767a'; ctx.fillRect(0, 229, 635, 42);
      ctx.fillStyle = '#edefd8'; ctx.fillRect(410, 70, 54, 161);
      ctx.fillStyle = '#b36550'; ctx.fillRect(403, 59, 68, 35);
      ctx.fillStyle = '#efd080'; ctx.fillRect(417, 71, 15, 12); ctx.fillRect(440, 71, 15, 12);
      ctx.fillStyle = '#7a6552'; ctx.beginPath();
      ctx.moveTo(13, 392); ctx.lineTo(242, 392); ctx.lineTo(345, 262); ctx.lineTo(280, 262); ctx.closePath(); ctx.fill();
      ctx.strokeStyle = '#c2a16a'; ctx.lineWidth = 4;
      for (let y = 283; y < 381; y += 24) { ctx.beginPath(); ctx.moveTo(289 - (y - 266) * 2, y); ctx.lineTo(350 - (y - 266), y); ctx.stroke(); }
    }
  });
}

playStory({nodes: entries, first: 'office', strings, illustrate, tuning, production});
