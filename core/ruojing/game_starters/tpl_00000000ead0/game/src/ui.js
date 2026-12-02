// 开场、菜单与 HUD。界面只读写 DOM，不持有玩法状态；玩法通过 actions 回调接入。
import { RULES, SPELLS } from './config.js';
import { createCampMap } from './camp-map.js';
import { icon } from './icons.js';
import { dialogueNode, SITES } from './story.js';

const STORE = 'ruojing.windsong-meadow.settings';
const CHOICES = {
  quality: [['auto', '自动'], ['ultra', '极高'], ['high', '高'], ['medium', '中'], ['low', '低']],
  sensitivity: [[0.6, '低'], [1, '中'], [1.5, '高']],
};
export const DEFAULT_SETTINGS = { sound: true, music: true, quality: 'ultra', sensitivity: 1, invertY: false, hints: true };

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

const KEY_HELP = [['W A S D / 方向键', '移动'], ['右键拖动 / Q、C', '转动镜头'], ['鼠标指向 / 左键、F', '瞄准、施法，火球可按住蓄力'],
  ['1 – 4 / 滚轮', '切换法术'], ['空格', '跳跃，习得踏风后可二段跳'], ['E', '交互'], ['Shift', '奔跑'], ['R', '复原草甸'], ['P / Esc', '暂停'], ['M', '静音'], ['H', '隐藏提示']];
const TOUCH_HELP = [['左半屏拖动', '移动，推到底奔跑'], ['右半屏拖动', '转动镜头'], ['轻触地面', '瞄准'], ['施法按钮', '施法，火球可按住蓄力'], ['切换按钮', '切换法术'], ['跳跃按钮', '跳跃，习得踏风后可二段跳'], ['交互按钮', '取物或操作装置']];

export function createUi({ settings, audio, actions }) {
  const $ = id => document.getElementById(id);
  const screen = $('screen'), list = $('menu-list'), body = $('menu-body'), heading = $('menu-title');
  const stack = [];
  let device = 'keyboard', resultData = null, toastTimer = 0;

  // ---- 开场加载：全屏场景图 + 底部提示、进度条与百分比 ----
  const tips = [
    ['火球蓄力', '按住左键或 F 蓄力，松开掷出。蓄得越满，火球越大，爆炸也越远。'],
    ['找寻风路', '挂在溪边的白布、岸上的种芽、工坊外的铜线，都通向一处坏掉的装置。'],
    ['点亮石灯', '用火球或落雷击中石灯旁的地面。小地图上的菱形标出了六座石灯的位置。'],
    ['风铃花径', '自由漫步时，营地小径上有一朵合拢的白花。用「生长」把它唤醒。'],
    ['顺风的火', '火会沿着风向在草地上蔓延，留下焦痕。用「生长」可以让焦土重新长出草。'],
    ['疾风', '疾风会推开前方的草，也能把火苗吹向别处。'],
    ['镜头', '按住右键拖动可以转动镜头，Q、C 也能左右旋转。'],
  ];
  let tipIndex = Math.floor(Math.random() * tips.length), tipTimer = 0, shownPercent = -1;
  const showTip = () => {
    const [title, text] = tips[tipIndex % tips.length];
    $('tip-title').textContent = title;
    $('tip-text').textContent = text;
    $('tip').classList.remove('swap'); void $('tip').offsetWidth; $('tip').classList.add('swap');
    tipIndex++;
  };
  showTip();
  tipTimer = setInterval(showTip, 3600);
  function setProgress(value, label) {
    $('bar').style.setProperty('--p', value);
    $('loading-label').textContent = label;
    const percent = Math.round(value * 100);
    if (percent !== shownPercent) {
      shownPercent = percent;
      $('loading-percent').textContent = percent + '%';
      $('loading').setAttribute('aria-valuenow', percent);
    }
  }
  function loadingFailed(message) {
    clearInterval(tipTimer);
    $('loading-label').textContent = message;
    $('loading').classList.add('failed');
  }
  const dialog = $('story-dialog'), dialogArt = $('story-art'), dialogActions = $('story-actions');
  const artBySpeaker = {};
  $('story-skip').addEventListener('click', () => { audio.unlock(); actions.storySkip(); });
  dialog.addEventListener('cancel', event => { event.preventDefault(); actions.storySkip(); });
  function ready(begin, art, keeperArt) {
    clearInterval(tipTimer);
    Object.assign(artBySpeaker, { traveler: art, keeper: keeperArt });
    const title = $('title'), splash = $('splash'), button = $('begin');
    if (art) {
      for (const canvas of [$('hero-art'), $('lobby-art')]) {
        canvas.width = art.width; canvas.height = art.height;
        canvas.getContext('2d').drawImage(art, 0, 0);
      }
    }
    $('menu-avatar').getContext('2d').drawImage($('hero-portrait'), 0, 0, 128, 128);
    title.classList.add('splash');
    $('loading').classList.add('done');
    splash.hidden = false;
    requestAnimationFrame(() => splash.classList.add('in'));
    button.focus({ preventScroll: true });
    const go = () => {
      removeEventListener('keydown', onKey);
      audio.unlock(); audio.ui('pick');
      title.classList.add('leaving');
      setTimeout(() => { title.hidden = true; }, 520);
      begin();
    };
    const onKey = event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); button.click(); } };
    addEventListener('keydown', onKey);
    button.addEventListener('click', go, { once: true });
  }
  function showDialogue(id) {
    const node = dialogueNode(id);
    dialog.dataset.speaker = node.speaker;
    dialog.dataset.scene = id;
    $('story-scene').textContent = node.scene;
    $('story-speaker').textContent = node.name;
    $('story-line').textContent = node.line;
    const ctx = dialogArt.getContext('2d');
    ctx.clearRect(0, 0, dialogArt.width, dialogArt.height);
    ctx.drawImage(artBySpeaker[node.speaker], 0, 0, dialogArt.width, dialogArt.height);
    const options = node.choices ?? [{ id: null, text: node.label ?? '继续' }];
    dialogActions.replaceChildren(...options.map(option => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = option.text;
      button.addEventListener('click', () => {
        audio.unlock();
        audio.ui('pick');
        actions.storyAdvance(option.id);
      });
      return button;
    }));
    if (!dialog.open) dialog.showModal();
    dialogActions.firstElementChild.focus({ preventScroll: true });
  }
  function closeDialogue() {
    if (dialog.open) dialog.close();
    $('view').focus({ preventScroll: true });
  }

  // ---- 菜单 ----
  // 主菜单右上角的音效与全屏开关。
  const lobbySound = $('lobby-sound');
  const paintLobbySound = () => {
    lobbySound.querySelector('i').innerHTML = icon(settings.sound ? 'sound' : 'muted');
    lobbySound.querySelector('span').textContent = settings.sound ? '音效' : '静音';
  };
  lobbySound.addEventListener('click', () => { audio.unlock(); actions.setting('sound', !settings.sound); paintLobbySound(); audio.ui('pick'); });
  $('lobby-full').querySelector('i').innerHTML = icon('expand');
  $('lobby-full').addEventListener('click', () => {
    audio.unlock(); audio.ui('pick');
    if (document.fullscreenElement) document.exitFullscreen?.();
    else document.documentElement.requestFullscreen?.().catch(() => {});
  });
  const choiceLabel = key => CHOICES[key].find(([value]) => value === settings[key])?.[1] ?? '';
  const cycle = key => {
    const index = CHOICES[key].findIndex(([value]) => value === settings[key]);
    return CHOICES[key][(index + 1) % CHOICES[key].length][0];
  };
  const back = { id: 'back', text: '返回', run: () => api.back() };
  const settingsItem = { id: 'settings', text: '设置', icon: 'settings', run: () => open('settings') };
  const menus = {
    main: () => ({ items: [
      { id: 'story', text: '开启旅程', hint: '给对岸的信', icon: 'scroll', run: () => actions.start('story') },
      { id: 'free', text: '自由漫步', hint: '追随风铃花种，解锁二段跳', icon: 'gust', run: () => actions.start('free') },
      { id: 'trial', text: '石灯试炼', icon: 'fire', run: () => actions.start('trial') },
      { text: '操作说明', icon: 'book', run: () => open('controls') }, settingsItem] }),
    pause: () => ({ title: '暂停', items: [
      { text: '继续', run: actions.resume }, { text: '重新开始', run: actions.restart },
      { text: '操作说明', run: () => open('controls') }, settingsItem, { text: '回到标题', run: actions.title }] }),
    controls: () => ({ title: '操作说明', items: [back],
      html: `<dl class="keys">${(device === 'touch' ? TOUCH_HELP : KEY_HELP).map(([key, text]) => `<dt>${key}</dt><dd>${text}</dd>`).join('')}</dl>
<p>旅程中，场景里的布条、种芽和铜线通往待修复的装置。试炼中，用火球或落雷点亮六座石灯。自由漫步时，循小地图的金星找到风铃花，用「生长」催开花苞。风环从第一环开始计时，走完即可。宝箱里的「踏风」让你在本局空中再跳一次。</p>` }),
    settings: () => ({ title: '设置', items: [
      { text: '音效', value: settings.sound ? '开' : '关', run: () => actions.setting('sound', !settings.sound) },
      { text: '音乐', value: settings.music ? '开' : '关', run: () => actions.setting('music', !settings.music) },
      { id: 'quality', text: '画质', value: choiceLabel('quality'), run: () => actions.setting('quality', cycle('quality')) },
      { text: '视角灵敏度', value: choiceLabel('sensitivity'), run: () => actions.setting('sensitivity', cycle('sensitivity')) },
      { text: '垂直视角', value: settings.invertY ? '反转' : '正常', run: () => actions.setting('invertY', !settings.invertY) },
      { text: '目标提示', value: settings.hints ? '显示' : '隐藏', run: () => actions.setting('hints', !settings.hints) },
      { text: '制作名单', run: () => open('credits') }, back] }),
    credits: () => ({ title: '制作名单', items: [back], html: `
<p><b>风吟草甸</b>是若境内置的 3D 模板。</p>
<p>营地、草甸、法术和声音为程序化制作，法师角色模型由创作者提供。</p>
<p>渲染使用 Three.js（MIT），界面图标使用 Lucide（ISC）。</p>
<p>随风的草地和会被法术改变的世界，受 blendi 的《Small Magic》启发。本模板为独立实现，未使用它的代码与素材。</p>` }),
    result: () => ({ title: resultData.won ? '石灯全部点亮' : '时间到', items: [
      { id: 'restart', text: '再来一次', run: actions.restart }, { text: '回到标题', run: actions.title }],
      html: `<p>${resultData.won ? `用时 <b>${resultData.time}</b>，还剩 ${resultData.left}。` : `点亮了 <b>${resultData.lit} / ${resultData.total}</b> 座石灯。`}</p>
<p>烧过的草地 ${resultData.scorched} 块，施法 ${resultData.casts} 次。</p>` }),
  };
  function render(focusIndex = 0) {
    const name = stack[stack.length - 1], menu = menus[name]();
    screen.dataset.menu = name;
    // 主菜单是大厅布局；其余菜单（包括从主菜单打开的设置等）都是居中面板。
    screen.classList.toggle('sheet', name !== 'main');
    if (name === 'main') paintLobbySound();
    heading.textContent = menu.title ?? '';
    heading.hidden = !menu.title;
    body.innerHTML = menu.html ?? '';
    body.hidden = !menu.html;
    list.replaceChildren(...menu.items.map(item => {
      const button = document.createElement('button');
      button.type = 'button';
      if (item.id) button.dataset.action = item.id;
      button.innerHTML = `${item.icon ? `<i>${icon(item.icon)}</i>` : ''}<span>${item.text}${item.hint ? `<small>${item.hint}</small>` : ''}</span>${item.value ? `<b>${item.value}</b>` : ''}`;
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
  for (const button of document.querySelectorAll('[data-icon]')) button.innerHTML = icon(button.dataset.icon);
  for (const [id, run] of [['controls-btn', () => actions.panel('controls')], ['settings-btn', () => actions.panel('settings')], ['sound-btn', actions.mute]]) {
    $(id).addEventListener('click', () => { audio.unlock(); audio.ui('pick'); run(); });
  }
  const spells = $('spells'), castButton = $('btn-cast');
  spells.innerHTML = SPELLS.map((spell, i) => `<button class="spell" type="button" style="--c:${spell.color}"
    data-spell="${spell.id}" aria-label="${spell.name}" title="${spell.name} · ${spell.tip}">
    <kbd>${i + 1}</kbd>${icon(spell.id)}<span class="charge-track" aria-hidden="true"></span></button>`).join('');
  const spellNodes = [...spells.children], spellName = $('spell-name'), pips = $('pips'), goalCount = $('goal-count');
  const timer = $('timer'), timeMeter = $('time-meter'), spellMeter = $('spell-meter'), spellState = $('spell-state');
  const toast = $('toast'), practiceLabel = $('practice-label'), miniMap = createCampMap($('map-canvas'));
  const hpFill = $('hp-text').previousElementSibling, mpFill = $('mp-text').previousElementSibling, xpFill = $('xp-track').firstElementChild;
  const hpText = $('hp-text'), mpText = $('mp-text'), levelBadge = $('hero-level'), heroName = $('hero-name');
  const interactHint = $('interact-hint'), interactText = $('interact-text'), interactBtn = $('btn-interact');
  const windGoal = $('wind-goal'), windHint = $('wind-hint'), windstep = $('windstep');
  spellNodes.forEach((node, i) => {
    node.addEventListener('pointerdown', event => event.preventDefault());
    node.addEventListener('click', () => actions.spell(i));
  });
  interactBtn.addEventListener('click', actions.interact);
  const storyTask = $('story-task'), siteList = $('task-sites'), taskCount = $('task-count'), taskObjective = $('task-objective');
  const taskRows = Object.entries(SITES).map(([key, site]) => {
    const row = document.createElement('li');
    row.style.setProperty('--site-color', site.color);
    const detail = document.createElement('details'), title = document.createElement('summary');
    const area = document.createElement('span'), note = document.createElement('p');
    detail.name = 'story-site';
    title.textContent = site.name;
    area.textContent = site.area;
    title.append(area);
    detail.append(title, note);
    row.append(detail);
    siteList.append(row);
    return { key, site, row, detail, note };
  });
  let shownTime = '', shownProgress = '', shownVitals = '', shownInteract = '';
  const state = { charge: -1, cooldown: -1, label: '' };
  const clock = seconds => `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, '0')}`;
  const hud = {
    show(visible) { $('hud').hidden = !visible; },
    setStory(progress) {
      document.body.classList.toggle('story-mode', Boolean(progress));
      storyTask.hidden = !progress;
      $('map-canvas').setAttribute('aria-label', progress ? '地形小地图，金色箭头是你的当前位置和朝向' : '小地图，菱形是石灯');
      if (!progress) return;
      taskCount.textContent = `${progress.count} / ${taskRows.length}`;
      taskObjective.textContent = progress.arrived ? '信已送达对岸' : progress.sent ? '纸信正飞向对岸' :
        progress.ready ? '回到风车脚下寄信' : '沿着草甸上的线索接通风路';
      for (const { key, site, row, detail, note } of taskRows) {
        row.classList.toggle('repaired', progress.repairs[key]);
        if (progress.repairs[key] && note.textContent !== site.done) detail.open = false;
        note.textContent = progress.repairs[key] ? site.done : key === 'reeds' && progress.grown ?
          '踏上叶桥，到水里的铜铃旁取回铃舌。' : `${site.clue}${site.hint}`;
      }
    },
    setSpell(index) {
      spellNodes.forEach((node, i) => {
        node.classList.toggle('on', i === index);
        node.setAttribute('aria-pressed', i === index);
      });
      const spell = SPELLS[index];
      spellName.textContent = spell.name;
      castButton.innerHTML = icon(spell.id);
      castButton.style.setProperty('--c', spell.color);
    },
    // Write animation styles only when the displayed ratios change.
    setCasting(index, charge, cooldowns) {
      spellNodes.forEach((node, i) => {
        const progress = Math.round(cooldowns[i] / SPELLS[i].cooldown * 100);
        if (node.dataset.cooldown === String(progress)) return;
        node.dataset.cooldown = progress;
        node.style.setProperty('--cooldown', `${progress}%`);
      });
      const percent = Math.round(charge * 100);
      const cooldown = Math.round(cooldowns[index] / SPELLS[index].cooldown * 100);
      if (state.charge !== percent || state.cooldown !== cooldown) {
        spellMeter.style.setProperty('--fill', `${percent || (100 - cooldown)}%`);
        state.charge = percent;
        state.cooldown = cooldown;
      }
      const fill = `${percent}%`;
      const activeSlot = spellNodes[index];
      if (activeSlot.style.getPropertyValue('--charge') !== fill) activeSlot.style.setProperty('--charge', fill);
      const label = charge > 0 ? `蓄力 ${percent}%` : cooldowns[index] > 0 ? '冷却中' : '就绪';
      if (state.label !== label) { spellState.textContent = label; state.label = label; }
    },
    setLanterns(lit, total) {
      const progress = `${lit} / ${total}`;
      if (progress === shownProgress) return;
      shownProgress = goalCount.textContent = progress;
      if (pips.children.length !== total) pips.innerHTML = '<span></span>'.repeat(total);
      [...pips.children].forEach((pip, i) => pip.classList.toggle('lit', i < lit));
    },
    // 探索进度：百分比 + 已点亮石灯作为 pips。
    setExplore(percent, lit, total) {
      const progress = `${percent}%`;
      if (progress !== shownProgress) { shownProgress = goalCount.textContent = progress; }
      if (pips.children.length !== total) pips.innerHTML = '<span></span>'.repeat(total);
      [...pips.children].forEach((pip, i) => pip.classList.toggle('lit', i < lit));
    },
    // 红蓝血条：生命与法力，附当前/上限数字；经验条随等级进度增长。
    setVitals(hp, maxHp, mp, maxMp, level, xpRatio) {
      const key = `${Math.round(hp)}/${maxHp}/${Math.round(mp)}/${maxMp}/${level}/${Math.round(xpRatio * 100)}`;
      if (key === shownVitals) return;
      shownVitals = key;
      hpFill.style.width = `${Math.max(0, hp / maxHp * 100)}%`;
      mpFill.style.width = `${Math.max(0, mp / maxMp * 100)}%`;
      xpFill.style.width = `${Math.min(100, xpRatio * 100)}%`;
      hpText.textContent = `${Math.round(hp)} / ${maxHp}`;
      mpText.textContent = `${Math.round(mp)} / ${maxMp}`;
      levelBadge.textContent = level;
    },
    setHeroName(name) { heroName.textContent = name; },
    setTrail(hint, learned) {
      if (windHint.textContent !== hint) {
        windHint.textContent = hint;
        windGoal.hidden = !hint;
      }
      if (windstep.hidden === learned) windstep.hidden = !learned;
    },
    // 交互提示：usable 为 false 时显示锁定态（如封印宝箱）。
    setInteract(label, usable) {
      const key = label ? `${label}|${usable}` : '';
      if (key === shownInteract) return;
      shownInteract = key;
      interactHint.hidden = !label;
      interactBtn.hidden = !label;
      interactBtn.setAttribute('aria-label', label || '交互');
      interactBtn.disabled = Boolean(label) && !usable;
      if (!label) return;
      interactText.textContent = label;
      interactHint.classList.toggle('locked', !usable);
      interactBtn.classList.toggle('locked', !usable);
    },
    setTime(seconds) {
      const text = seconds === null ? '自由漫步' : clock(Math.max(0, Math.ceil(seconds)));
      if (text === shownTime) return;
      shownTime = timer.textContent = text;
      timeMeter.firstElementChild.textContent = seconds === null ? '模式' : '试炼';
      timeMeter.classList.toggle('free', seconds === null);
      timeMeter.style.setProperty('--fill', `${seconds === null ? 100 : seconds / RULES.trialSeconds * 100}%`);
      timer.classList.toggle('low', seconds !== null && seconds <= 20);
    },
    toast(text) {
      toast.textContent = text;
      toast.classList.add('on');
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => toast.classList.remove('on'), document.body.classList.contains('story-mode') ?
        Math.max(2400, Math.min(5800, text.length * 115)) : 2400);
    },
    clearToast() {
      clearTimeout(toastTimer);
      toast.textContent = '';
      toast.classList.remove('on');
    },
    setMap: miniMap,
    setPractice(point, hit) {
      practiceLabel.hidden = !point || (!settings.hints && !hit);
      if (practiceLabel.hidden) return;
      practiceLabel.classList.toggle('hit', hit);
      practiceLabel.style.left = `${(point.x + 1) * 50}%`;
      practiceLabel.style.top = `${(1 - point.y) * 50}%`;
    },
    setSound(enabled) {
      const button = $('sound-btn');
      button.innerHTML = icon(enabled ? 'sound' : 'muted');
      button.setAttribute('aria-pressed', enabled);
      button.title = enabled ? '关闭音效' : '开启音效';
    },
    setDevice(kind) {
      device = kind;
      document.body.classList.toggle('touch', kind === 'touch');
      $('touch').hidden = kind !== 'touch';
    },
  };

  const api = {
    hud, setProgress, loadingFailed, ready, open, closeAll, clock, showDialogue, closeDialogue,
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
