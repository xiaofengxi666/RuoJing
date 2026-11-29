// 开场、菜单与 HUD。界面只读写 DOM，不持有玩法状态；玩法通过 actions 回调接入。
import { SPELLS } from './config.js';

const STORE = 'ruojing.windsong-meadow.settings';
const CHOICES = {
  quality: [['auto', '自动'], ['high', '高'], ['medium', '中'], ['low', '低']],
  sensitivity: [[0.6, '低'], [1, '中'], [1.5, '高']],
};
export const DEFAULT_SETTINGS = { sound: true, music: true, quality: 'auto', sensitivity: 1, invertY: false, hints: true };

// 存储不可用或内容损坏时退回默认值，游戏照常运行。
export function loadSettings() {
  const settings = { ...DEFAULT_SETTINGS };
  try {
    const saved = JSON.parse(localStorage.getItem(STORE) || '{}');
    for (const key of ['sound', 'music', 'invertY', 'hints']) if (typeof saved[key] === 'boolean') settings[key] = saved[key];
    for (const key of ['quality', 'sensitivity']) if (CHOICES[key].some(([value]) => value === saved[key])) settings[key] = saved[key];
  } catch { /* 使用默认设置 */ }
  return settings;
}
export function saveSettings(settings) {
  try { localStorage.setItem(STORE, JSON.stringify(settings)); } catch { /* 无法保存时仅本次生效 */ }
}

const ICONS = {
  fire: '<path d="M12 2.5c.8 3.6 5 5.4 5 10.3a5 5 0 0 1-10 0c0-2 .9-3.2 2-4.2.1 1.9.9 3 2 3.2.2-3.6-1-5.6 1-9.3z"/>',
  gust: '<path d="M3 8.5h9.5a2.8 2.8 0 1 0-2.7-3.4M3 12.5h14.5a2.8 2.8 0 1 1-2.7 3.4M3 16.5h6.5"/>',
  bolt: '<path d="M13.5 2 5.5 13h5l-1.5 9 9-12.5h-5.2z"/>',
  grow: '<path d="M12 21.5v-9M12 13.5c0-4-2.8-6.2-7-6.2 0 4.2 2.8 6.2 7 6.2zM12 11c0-3.2 2.2-5 6.2-5 0 3.2-2.2 5-6.2 5z"/>',
};
const icon = id => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICONS[id]}</svg>`;
const KEY_HELP = [['W A S D / 方向键', '移动'], ['鼠标', '转动视角。点击画面锁定指针，也可按住右键拖动或用 Q / E'], ['左键 / F', '施法，火球可按住蓄力'],
  ['1 – 4 / 滚轮', '切换法术'], ['空格', '跳跃'], ['Shift', '奔跑'], ['R', '复原草甸'], ['P / Esc', '暂停'], ['M', '静音'], ['H', '隐藏提示']];
const TOUCH_HELP = [['左半屏', '按住拖动来移动，推到底奔跑'], ['右半屏', '拖动转动视角'], ['施法', '点按施法，火球可按住蓄力'], ['换', '切换法术'], ['跳', '跳跃'], ['Ⅱ', '暂停']];

export function createUi({ settings, audio, actions }) {
  const $ = id => document.getElementById(id);
  const screen = $('screen'), list = $('menu-list'), body = $('menu-body'), heading = $('menu-title');
  const stack = [];
  let device = 'keyboard', resultData = null, toastTimer = 0;

  // ---- 开场加载 ----
  $('sigils').innerHTML = SPELLS.map(spell => `<span data-spell="${spell.id}" style="--c:${spell.color}">${icon(spell.id)}</span>`).join('');
  const sigils = [...$('sigils').children];
  function setProgress(value, label) {
    $('bar').style.setProperty('--p', value);
    $('loading-label').textContent = label;
    if (value >= 0.9) $('title').classList.add('live');   // 首帧已渲染，露出身后的草甸
    sigils.forEach((item, i) => item.classList.toggle('lit', value >= (i + 1) / sigils.length - 0.001));
  }
  function loadingFailed(message) {
    $('loading-label').textContent = message;
    $('loading').classList.add('failed');
  }
  function ready(begin) {
    $('loading').hidden = true;
    const button = $('begin');
    button.hidden = false;
    button.focus();
    button.addEventListener('click', () => { $('title').classList.add('gone'); begin(); }, { once: true });
  }

  // ---- 菜单 ----
  const choiceLabel = key => CHOICES[key].find(([value]) => value === settings[key])?.[1] ?? '';
  const cycle = key => {
    const index = CHOICES[key].findIndex(([value]) => value === settings[key]);
    return CHOICES[key][(index + 1) % CHOICES[key].length][0];
  };
  const back = { text: '返回', run: () => api.back() };
  const menus = {
    main: () => ({ items: [
      { text: '开始试炼', hint: '限时点亮全部石灯', run: () => actions.start('trial') },
      { text: '自由漫步', hint: '不计时，随意施法', run: () => actions.start('free') },
      { text: '操作说明', run: () => open('controls') }, { text: '设置', run: () => open('settings') }, { text: '制作名单', run: () => open('credits') }] }),
    pause: () => ({ title: '暂停', items: [
      { text: '继续', run: actions.resume }, { text: '重新开始', run: actions.restart },
      { text: '操作说明', run: () => open('controls') }, { text: '设置', run: () => open('settings') }, { text: '回到标题', run: actions.title }] }),
    controls: () => ({ title: '操作说明', items: [back],
      html: `<dl class="keys">${(device === 'touch' ? TOUCH_HELP : KEY_HELP).map(([key, text]) => `<dt>${key}</dt><dd>${text}</dd>`).join('')}</dl>
<p>目标：用火球或落雷击中石灯旁的地面，点亮全部石灯。火会顺风蔓延，「生长」让焦土复原。</p>` }),
    settings: () => ({ title: '设置', items: [
      { text: '音效', value: settings.sound ? '开' : '关', run: () => actions.setting('sound', !settings.sound) },
      { text: '音乐', value: settings.music ? '开' : '关', run: () => actions.setting('music', !settings.music) },
      { text: '画质', value: choiceLabel('quality'), run: () => actions.setting('quality', cycle('quality')) },
      { text: '视角灵敏度', value: choiceLabel('sensitivity'), run: () => actions.setting('sensitivity', cycle('sensitivity')) },
      { text: '垂直视角', value: settings.invertY ? '反转' : '正常', run: () => actions.setting('invertY', !settings.invertY) },
      { text: '操作提示', value: settings.hints ? '显示' : '隐藏', run: () => actions.setting('hints', !settings.hints) }, back] }),
    credits: () => ({ title: '制作名单', items: [back], html: `
<p><b>风吟草甸</b>是若境内置的 3D 模板。</p>
<p>草甸、天空、巫师、法术和全部声音都由代码生成：程序化模型与着色器，WebAudio 合成，没有外部素材文件。</p>
<p>渲染使用 three.js，MIT 许可，许可文本见 vendor/three/LICENSE。</p>
<p>随风的草地和会被法术改变的世界，受 blendi 的《Small Magic》启发。本模板为独立实现，未使用它的代码与素材。</p>` }),
    result: () => ({ title: resultData.won ? '石灯全部点亮' : '时间到', items: [
      { text: '再来一次', run: actions.restart }, { text: '回到标题', run: actions.title }],
      html: `<p>${resultData.won ? `用时 <b>${resultData.time}</b>，还剩 ${resultData.left}。` : `点亮了 <b>${resultData.lit} / ${resultData.total}</b> 座石灯。`}</p>
<p>烧过的草地 ${resultData.scorched} 块，施法 ${resultData.casts} 次。</p>` }),
  };
  function render(focusIndex = 0) {
    const name = stack[stack.length - 1], menu = menus[name]();
    screen.dataset.menu = name;
    screen.classList.toggle('sheet', stack[0] !== 'main');
    heading.textContent = menu.title ?? '';
    heading.hidden = !menu.title;
    body.innerHTML = menu.html ?? '';
    body.hidden = !menu.html;
    list.replaceChildren(...menu.items.map(item => {
      const button = document.createElement('button');
      button.type = 'button';
      button.innerHTML = `<span>${item.text}</span>${item.value ? `<b>${item.value}</b>` : ''}${item.hint ? `<small>${item.hint}</small>` : ''}`;
      button.addEventListener('click', () => { audio.unlock(); audio.ui('pick'); item.run(); });
      button.addEventListener('pointerenter', () => { if (document.activeElement !== button) { button.focus(); audio.ui('move'); } });
      return button;
    }));
    list.children[Math.min(focusIndex, list.children.length - 1)]?.focus();
  }
  function open(name, data) {
    if (name === 'result') resultData = data;
    stack.push(name);
    screen.hidden = false;
    document.body.classList.toggle('menu-open', true);
    document.body.classList.toggle('titled', stack[0] === 'main');
    render();
  }
  function closeAll() {
    stack.length = 0;
    screen.hidden = true;
    document.body.classList.remove('menu-open', 'titled');
  }
  addEventListener('keydown', event => {
    if (!stack.length || !['ArrowDown', 'ArrowUp'].includes(event.key)) return;
    const buttons = [...list.children], at = buttons.indexOf(document.activeElement);
    buttons[(at + (event.key === 'ArrowDown' ? 1 : buttons.length - 1)) % buttons.length]?.focus();
    audio.ui('move');
    event.preventDefault();
  });

  // ---- HUD ----
  const spells = $('spells');
  spells.innerHTML = SPELLS.map((spell, i) => `<div class="spell" style="--c:${spell.color}" data-spell="${spell.id}">
<svg class="ring" viewBox="0 0 48 48" aria-hidden="true"><circle class="disc" cx="24" cy="24" r="21"/><circle class="rim" cx="24" cy="24" r="21"/>
<circle class="gathered" cx="24" cy="24" r="21" pathLength="1"/></svg>${icon(spell.id)}<i>${i + 1}</i></div>`).join('') + '<p id="spell-name"></p>';
  const spellNodes = [...spells.querySelectorAll('.spell')], spellName = $('spell-name'), pips = $('pips'), timer = $('timer'), toast = $('toast'), hint = $('hint');
  spellNodes.forEach((node, i) => node.addEventListener('pointerdown', event => { event.preventDefault(); actions.spell(i); }));
  let shownTime = '', shownLit = -1;
  const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
  const hud = {
    show(visible) { $('hud').hidden = !visible; },
    setSpell(index) {
      spellNodes.forEach((node, i) => node.classList.toggle('on', i === index));
      spellName.textContent = `${SPELLS[index].name} · ${SPELLS[index].tip}`;
      spellName.style.setProperty('--c', SPELLS[index].color);
      spellName.classList.remove('in');
      void spellName.offsetWidth;
      spellName.classList.add('in');
    },
    // charge 0..1 为当前法术的蓄力；cooldowns 为各法术剩余冷却比例。
    setCasting(index, charge, cooldowns) {
      spellNodes.forEach((node, i) => {
        node.style.setProperty('--g', i === index ? charge.toFixed(3) : 0);
        node.style.setProperty('--cd', cooldowns[i].toFixed(3));
      });
    },
    setLanterns(lit, total) {
      if (pips.children.length !== total) pips.innerHTML = '<span></span>'.repeat(total);
      if (lit === shownLit) return;
      shownLit = lit;
      [...pips.children].forEach((pip, i) => pip.classList.toggle('lit', i < lit));
      pips.setAttribute('aria-label', `已点亮 ${lit} / ${total}`);
    },
    setTime(seconds) {
      const text = seconds === null ? '自由漫步' : clock(Math.max(0, Math.ceil(seconds)));
      if (text === shownTime) return;
      shownTime = text;
      timer.textContent = text;
      timer.classList.toggle('low', seconds !== null && seconds <= 20);
    },
    toast(text) {
      toast.textContent = text;
      toast.classList.add('on');
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => toast.classList.remove('on'), 2400);
    },
    setHint(visible) { hint.classList.toggle('faded', !visible); },
    setDevice(kind) {
      device = kind;
      document.body.classList.toggle('touch', kind === 'touch');
      $('touch').hidden = kind !== 'touch';
      hint.innerHTML = kind === 'touch' ? '左半屏移动 · 右半屏转视角 · 按住「施法」蓄力'
        : 'WASD 移动 · 鼠标转视角 · 左键施法，按住蓄力<br>1 – 4 或滚轮换法术 · 空格跳 · Shift 奔跑 · R 复原 · P 暂停';
    },
  };

  const api = {
    hud, setProgress, loadingFailed, ready, open, closeAll, clock,
    get isOpen() { return stack.length > 0; },
    refresh() { if (stack.length) render([...list.children].indexOf(document.activeElement)); },
    // 返回上一级；已在最上层时返回 false，由调用方决定是否继续游戏。
    back() {
      if (stack.length <= 1) return false;
      stack.pop();
      render();
      return true;
    },
  };
  return api;
}
