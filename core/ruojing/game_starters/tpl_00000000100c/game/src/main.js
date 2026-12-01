import {loadStarter, picture} from '../vendor/ruojing-starters/game.js';
import {playStory} from '../vendor/ruojing-starters/story.js';

const {tuning, production, image: tape} = await loadStarter({
  art: 'assets/tape-reel.svg', notes: [131, 196, 247, 196, 147, 220, 262, 220],
  effect: id => id === 'broadcast' ? 587 : id === 'listen' ? 349 : 220,
});

const nodes = {
  booth: {heading: 'shift', line: 'carrier', scene: 'booth', place: 'boothPlace', choices: [
    {id: 'listen', flag: 'tone', to: 'reel'}, {id: 'intro', to: 'panel'},
  ]},
  reel: {heading: 'three', line: 'notch', scene: 'reel', place: 'boothPlace', choices: [
    {id: 'log', flag: 'index', to: 'panel'}, {id: 'skip', to: 'panel'},
  ]},
  panel: {heading: 'frequency', line: 'lights', scene: 'panel', place: 'switchPlace', choices: [
    {id: 'relay', to: 'station', requires: 'index'}, {id: 'weather', to: 'weather'},
  ]},
  station: {heading: 'west', line: 'exchange', scene: 'tower', place: 'towerPlace', choices: [
    {id: 'broadcast', to: 'answered'}, {id: 'mail', to: 'recorded'},
  ]},
  answered: {heading: 'answeredTitle', line: 'answeredLine', scene: 'tower', ending: 'reply'},
  recorded: {heading: 'recordedTitle', line: 'recordedLine', scene: 'reel', ending: 'archive'},
  weather: {heading: 'weatherTitle', line: 'weatherLine', scene: 'booth', ending: 'forecast'},
};
const strings = {
  boothPlace: '播音间 · 23:54', switchPlace: '信号柜 · 23:58', towerPlace: '西侧继电塔 · 23:59',
  shift: '关机前的磁带', carrier: '今晚之后，厂区电台将停止每天的广播。你在检修架下发现一盘未署名磁带，带头是一串三短一长的脉冲。',
  three: '留白里的信号', notch: '将磁带放慢，三短一长之后露出两秒空白。按值班表对照，这是西侧山谷的回呼信号。',
  frequency: '最后一条频段', lights: '雨声盖住了老信号柜的继电器。左灯接本地天气，右灯接山谷中继。',
  west: '山谷回呼', exchange: '中继接通后，有人答「收到」。她问，能否把厂区每天六点播放的铃声再播一次。',
  answeredTitle: '还有人在听', answeredLine: '铃声沿山谷传了三个来回。零点整，计时器停下，监听线里传来一声道别。',
  recordedTitle: '留给下一班', recordedLine: '你录下答话和铃声，把磁带日期写进值班簿。天亮后，有人带着修好的接收机来取。',
  weatherTitle: '一场小雨', weatherLine: '你完成了天气播报。调度室熄灯后，山谷那头的短脉冲在无人监听的频段又响了一次。',
  listen: '听磁带', intro: '查看信号柜', log: '对照值班表', skip: '先查看信号柜', relay: '拨到西侧中继',
  weather: '播报天气', broadcast: '播出晚班铃声', mail: '把回呼录入档案',
  reply: '结局 · 山谷回声', archive: '结局 · 交班录音', forecast: '结局 · 晚间天气',
  late: '机柜的零点保护断开线路。磁带留在卡座里，山谷回呼没有播出。',
};

function illustrate(scene) {
  return picture(618, 388, '电台设备与山谷信号塔', ctx => {
    ctx.fillStyle = '#302f39'; ctx.fillRect(0, 0, 618, 388);
    if (scene === 'tower') {
      ctx.fillStyle = '#e2a088'; ctx.fillRect(0, 0, 618, 161);
      ctx.fillStyle = '#a96970'; ctx.fillRect(0, 151, 618, 80);
      ctx.fillStyle = '#55717b'; ctx.beginPath(); ctx.moveTo(0, 325); ctx.lineTo(108, 232); ctx.lineTo(164, 275);
      ctx.lineTo(286, 203); ctx.lineTo(358, 240); ctx.lineTo(465, 160); ctx.lineTo(618, 297); ctx.lineTo(618, 388); ctx.lineTo(0, 388); ctx.fill();
      ctx.strokeStyle = '#2c3439'; ctx.lineWidth = 5; ctx.beginPath(); ctx.moveTo(283, 323); ctx.lineTo(329, 60); ctx.lineTo(378, 323); ctx.stroke();
      for (let y = 90; y < 319; y += 29) {
        ctx.beginPath(); ctx.moveTo(329 - (y - 60) * .177, y); ctx.lineTo(329 + (y - 60) * .186, y); ctx.stroke();
      }
      ctx.fillStyle = '#ffdc8a'; ctx.fillRect(322, 51, 14, 9);
      return;
    }
    ctx.fillStyle = '#686454'; ctx.fillRect(28, 31, 561, 324);
    ctx.fillStyle = '#cfb688'; ctx.fillRect(53, 55, 510, 276);
    ctx.fillStyle = '#786a52'; ctx.fillRect(74, 80, 470, 61);
    ctx.fillStyle = '#292b29'; ctx.fillRect(89, 92, 440, 38);
    for (let i = 0; i < 27; i++) {
      ctx.fillStyle = i % 4 ? '#98ad6e' : '#e3c881';
      ctx.fillRect(101 + i * 16, 99 + i % 4 * 5, 10, 5 + i % 4 * 5);
    }
    if (scene === 'panel') {
      for (const [i, color] of ['#dd9a5f', '#a2b77e', '#878e96'].entries()) {
        ctx.fillStyle = color; ctx.fillRect(118 + i * 142, 170, 97, 85);
        ctx.fillStyle = '#353b3d'; ctx.fillRect(145 + i * 142, 194, 44, 34);
      }
    } else {
      ctx.drawImage(tape, 112, 147, 394, 165);
    }
  });
}

playStory({nodes, first: 'booth', strings, illustrate, tuning, production});
