(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const against = document.documentElement.dataset.against;
  const study = against ? window.studyId + '-codex-' + against : window.studyId || 'paired-games-20261214';
  const works = !against ? window.studies : window.studies.map(game => ({
    ...game, draft:null, works:[game.reference, game.works.find(item => item.arm === against)]
  }));
  const guidance = study === 'mind-guidance-20261214';
  const preview = window.studyId === 'mind-preview-20261214';
  const blind = window.blindBallot === true;
  const storageKey = study + (blind ? '-v2' : '-v1');
  if (blind) {
    $('reveal').hidden = true;
    $('art').querySelector('p').textContent = '只看画风、构图和画面吸引力。';
    document.querySelector('footer > p').textContent = '匿名对照 · 每题随机排列 · 可跳过';
    $('method').previousElementSibling.textContent =
      '画面偏好可直接投票。两款都要开始游戏并操作一次，才能投重玩票。点选已投选项可撤销。';
    $('method').textContent =
      '请独立完成，最后导出一次。投票保存在本机，导出包含随机编号、顺序、选择和是否已操作，不记录按键内容。';
  }
  if (guidance) {
    document.title = '开工建议对照 · 同题试玩室';
    document.querySelector('.identity span').textContent = '美术对照室';
    $('score-note').textContent = '两版均使用若境 GameMind。画面满分 50，两次分数来自同一视觉模型换序评图。';
    $('method').textContent = '同一模型、工具、预算、实机截图和验收流程。只改变开工时是否自动加入美术建议。题目中指定的内容两版都保留。';
  }
  if (preview) {
    document.title = against ? 'Codex 对照 · 同题试玩室' : '首玩后的选择 · 同题试玩室';
    document.querySelector('.identity span').textContent = '首玩对照室';
    const nav = document.createElement('nav');
    nav.className = 'compare-tabs';
    nav.setAttribute('aria-label', '选择比较对象');
    for (const [key, name] of [['', '若境两版'], ['self', '自主 vs Codex'], ['notes', '有建议 vs Codex']]) {
      const link = document.createElement('a');
      link.textContent = name;
      link.href = key ? 'codex-' + key + '.html' : 'index.html';
      if (key === (against || '')) link.setAttribute('aria-current', 'page');
      nav.append(link);
    }
    document.querySelector('main').prepend(nav);
    document.querySelector('footer > p').textContent = against ? '同一题面 · 三种尺寸复测 · 顺序随机' : '同一初稿 · 分别修改 · 顺序随机';
    $('score-note').textContent = against
      ? 'Codex 为上一轮独立制作，本次仅复测。若境用量为从首玩继续制作与验收的新增用量，二者计量范围不同。'
      : '画面和体验由你投票。新用量包括继续制作与验收，已扣除回放初稿的请求和 Token。';
    $('method').textContent = against
      ? 'Codex 源码版与若境都使用 gpt-6.3-astra。两边工具和制作流程不同。本次把存档的 Codex 游戏和若境成品按同一套操作重新试玩。'
      : '两版都用若境 GameMind，从相同的代码和三张首玩原图继续。两边都关闭开工美术建议，唯一改变的是首次试玩后是否附加三段美术建议。';
    const intro = $('method').previousElementSibling;
    intro.textContent = intro.textContent.replace('每一轮都是独立制作，', '');
  }
  const sizes = {1440: 900, 390: 844, 320: 568};
  const labels = ['A', 'B'];
  const icon = name => '<svg aria-hidden="true"><use href="#' + name + '"/></svg>';
  const title = () => works[index];
  const turn = () => states[title().key];
  const count = answer => Number(!!answer.art) + Number(!!answer.feel);
  const T = (tag, text, className) => {
    const el = document.createElement(tag);
    el.textContent = text;
    if (className) el.className = className;
    return el;
  };
  const button = (text, handler, active) => {
    const el = T('button', text);
    if (active != null) el.setAttribute('aria-pressed', String(active));
    el.onclick = handler;
    return el;
  };
  const validPick = p => p === null || p === 'A' || p === 'B' || p === 'tie';
  const readLocal = () => {
    try { return JSON.parse(localStorage.getItem(storageKey)) || {}; } catch { return {}; }
  };
  const saved = readLocal();
  const participant = blind && (/^[0-9a-f]{32}$/.test(saved.participant) ? saved.participant :
    Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join(''));
  const requested = preview && location.hash.slice(1);
  let index = Math.max(0, works.findIndex(w => w.key === (requested || saved.current)));
  let width = Number(saved.width) in sizes ? +saved.width : (innerWidth < 730 ? 390 : 1440);
  let moment = title().labels.indexOf('操作');
  const states = Object.create(null);
  for (const work of works) {
    const old = saved.ballots?.[work.key];
    const ids = work.works.map(t => t.id);
    const valid = old && Array.isArray(old.order) && old.order.length === 2 &&
      old.order.slice().sort().join('/') === ids.slice().sort().join('/') &&
      validPick(old.art) && validPick(old.feel) && typeof old.revealed === 'boolean' &&
      Array.isArray(old.opened) && old.opened.length === 2 && old.opened.every(v => typeof v === 'boolean') &&
      (!blind || (!old.revealed && Array.isArray(old.played) && old.played.length === 2 &&
        old.played.every((v, i) => typeof v === 'boolean' && (!v || old.opened[i])) &&
        (!old.feel || old.played.every(Boolean))));
    if (valid) states[work.key] = old;
    else {
      if (crypto.getRandomValues(new Uint8Array(1))[0] % 2) ids.reverse();
      states[work.key] = {order:ids, art:null, feel:null, opened:[false,false], revealed:false};
      if (blind) states[work.key].played = [false, false];
    }
  }
  const entry = side => title().works.find(t => t.id === turn().order[side]);
  const playedSides = () => blind ? turn().played : turn().opened;
  const snapshot = side => entry(side).frames[width][moment];

  function save() {
    const data = {study, current:title().key, width, ballots:states};
    if (blind) data.participant = participant;
    try {
      localStorage.setItem(storageKey, JSON.stringify(data));
      $('save').textContent = '选择已保存到本机';
    } catch {
      $('save').textContent = '仅本页有效，请导出';
    }
    $('progress').textContent = '已投 ' + Object.values(states).reduce((n, s) => n + count(s), 0) + ' / ' + works.length * 2 + ' 票';
  }

  let timer;
  function notify(text) {
    $('toast').textContent = text;
    $('toast').hidden = false;
    clearTimeout(timer);
    timer = setTimeout(() => { $('toast').hidden = true; }, 3000);
  }
  function go(next) {
    const stageName = title().labels[moment];
    index = (next + works.length) % works.length;
    const target = title().labels.indexOf(stageName);
    moment = target < 0 ? title().labels.indexOf('操作') : target;
    $('brief').open = false;
    render();
    window.scrollTo({top:0, behavior:'instant'});
  }
  function details(side) {
    const d = entry(side).reveal;
    const el = document.createElement('div');
    const header = labels[side] + ' · ' + d.source;
    el.append(T('h3', header), T('p', d.status + (d.starter ? ' · 使用了《' + d.starter + '》模板' : ' · 原创工程')));
    const routes = Object.keys(d.counts).map(Number).sort((a,b) => b-a)
      .map(w => w + ' px　' + d.counts[w] + '/' + d.total).join('　');
    el.append(T('p', '实机路线　' + routes));
    if (!preview) el.append(T('p', '换序评图　' + (d.scores.length === 2 ? d.scores.join(' / ') + ' 分' : '未完整评图')));
    const scope = !preview ? '制作用量　' : d.requests == null ? '上轮整次制作　' : '首玩后新增　' + d.requests + ' 次请求，';
    el.append(T('p', scope + (d.tokens != null && d.seconds != null ?
      Math.round(d.seconds) + ' 秒，' + Number(d.tokens).toLocaleString('zh-CN') + ' 个 Token' : '记录不完整')));
    return el;
  }
  function tally() {
    const totals = [];
    for (const [group, heading] of [['art', '更喜欢的画面'], ['feel', '更想再玩']]) {
      const counts = new Map(works[0].works.map(t => [t.reveal.source, 0]).sort());
      counts.set('平手', 0);
      let voted = 0;
      for (const work of works) {
        const state = states[work.key];
        if (!state.revealed || !state[group]) continue;
        const value = state[group];
        const picked = value === 'tie' ? '平手' :
          work.works.find(t => t.id === state.order[labels.indexOf(value)]).reveal.source;
        counts.set(picked, counts.get(picked) + 1);
        voted++;
      }
      totals.push(T('p', heading + '（' + voted + ' 票）　' +
        Array.from(counts, ([name, n]) => name + ' ' + n).join('　')));
    }
    return totals;
  }
  function refreshVotes() {
    for (const group of ['art','feel']) {
      const host = $(group).querySelector('.choices');
      const locked = turn().revealed || (group === 'feel' && !playedSides().every(Boolean));
      const controls = [['A','A'],['tie','相当'],['B','B']].map(([key, label]) => {
        const item = button(label, () => {
          if (locked) return;
          turn()[group] = turn()[group] === key ? null : key;
          refreshVotes();
          save();
          host.querySelector('[data-pick="' + key + '"]').focus({preventScroll:true});
        }, turn()[group] === key);
        item.dataset.pick = key;
        item.disabled = locked;
        item.setAttribute('aria-label', (group === 'art' ? '画面' : '体验') + ' ' + label);
        return item;
      });
      host.replaceChildren(...controls);
    }
    const played = playedSides();
    $('prompt').textContent = turn().revealed ? '投票已锁定' : played.every(Boolean) ? '凭实际体验选择。' :
      played.some(Boolean) ? '再试试 ' + labels[played[0] ? 1 : 0] + ' 款。' :
      blind ? '两款都要开始并操作一次。' : '分别试玩两款后投票。';
    $('reveal').disabled = turn().revealed;
    $('reveal').innerHTML = icon('eye') + (turn().revealed ? '已揭晓' : '揭晓本对');
    $('results').hidden = !turn().revealed;
    $('stats').replaceChildren(...(turn().revealed ? [details(0), details(1)] : []));
    $('tally').replaceChildren(...(turn().revealed ? tally() : []));
    save();
  }
  function drawCard(side) {
    const d = entry(side);
    const letter = labels[side];
    const card = T('article', '', 'card');
    const bar = T('div', '', 'shothead');
    const play = button('', () => openViewer(side, true));
    play.setAttribute('aria-label', '试玩作品 ' + letter);
    play.className = 'play';
    play.innerHTML = icon('go') + '试玩';
    const source = snapshot(side);
    const zoom = button('', () => openViewer(side, false));
    zoom.setAttribute('aria-label', '放大作品 ' + letter);
    zoom.className = 'zoom';
    zoom.innerHTML = icon('zoom');
    zoom.disabled = !source;
    const text = turn().revealed ? d.reveal.source : (playedSides()[side] ? '已试玩' : '匿名作品');
    bar.append(T('span', letter, 'mark'), T('span', text, 'work'), zoom, play);
    const shot = button('', () => openViewer(side, false));
    shot.className = 'shot';
    shot.setAttribute('aria-label', '查看 ' + letter + ' 的' + title().labels[moment] + '画面');
    if (source) {
      const img = new Image();
      img.alt = letter + ' · ' + title().labels[moment];
      img.src = source;
      shot.append(img);
    } else {
      shot.disabled = true;
      shot.append(T('span', '这条路线没有到达该画面。可切换到开场或直接试玩。'));
    }
    card.append(bar, shot);
    return card;
  }

  function render() {
    const game = title();
    for (const link of document.querySelectorAll('.compare-tabs a')) link.hash = game.key;
    $('title').textContent = game.title;
    $('ordinal').textContent = String(index + 1).padStart(2,'0') + ' / ' + String(works.length).padStart(2,'0');
    const intro = game.text.indexOf('。');
    $('goal').textContent = game.text.slice(intro + 1).split('。')[0] + '。';
    $('task').textContent = game.text + ' 按 Enter 开始或重玩，手机可点屏幕上的按钮。';
    const rounds = works.map((w,i) => [w,i]).filter(([w]) => w.title === game.title);
    if (game.draft) {
      const showDraft = button('查看共同初稿', () => {
        const dialog = document.createElement('dialog');
        dialog.className = 'draft';
        dialog.setAttribute('aria-label', '共同初稿');
        const bar = T('div', '', 'bar');
        const close = button('关闭', () => dialog.close());
        close.className = 'ink';
        bar.append(T('h2', game.title + ' · 共同初稿'), close);
        const frames = T('div', '', 'draft-frames');
        game.draft.forEach((url, i) => {
          const label = ['开场', '开始游戏后', '第一次操作后'][i];
          const img = new Image();
          img.src = url;
          img.alt = label;
          const figure = document.createElement('figure');
          figure.append(T('figcaption', label), img);
          frames.append(figure);
        });
        dialog.append(bar, T('p', '两版收到的首玩原图相同。初稿按第一个可用按钮，成品按统一路线试玩，操作可能不同。'), frames);
        dialog.addEventListener('close', () => dialog.remove(), {once:true});
        document.body.append(dialog);
        dialog.showModal();
      });
      showDraft.className = 'line';
      $('rounds').replaceChildren(showDraft);
    } else {
      $('rounds').replaceChildren(...rounds.map(([w,i]) => button('第 ' + w.round + ' 轮', () => go(i), i === index)));
    }
    for (const btn of $('sizes').children) {
      btn.setAttribute('aria-pressed', String(+btn.dataset.size === width));
      btn.onclick = () => {width = +btn.dataset.size; render();};
    }
    $('resolution').textContent = width + ' × ' + sizes[width];
    $('stages').replaceChildren(...game.labels.map((name, i) => button(name, () => {moment = i; render();}, i === moment)));
    $('pair').className = 'pair w' + width;
    $('pair').replaceChildren(drawCard(0), drawCard(1));
    refreshVotes();
  }

  let activeSide = 0, live = false;
  const view = $('viewer');
  const screen = $('stage');
  if (blind) window.addEventListener('message', event => {
    const frame = screen.querySelector('iframe');
    if (!view.open || !live || !frame || event.source !== frame.contentWindow ||
        event.data !== 'rj-blind-played' || turn().played[activeSide]) return;
    turn().opened[activeSide] = turn().played[activeSide] = true;
    refreshVotes();
  });
  function scale() {
    const frame = screen.querySelector('iframe');
    if (!frame || !view.open) return;
    const factor = Math.min(screen.clientWidth / width, screen.clientHeight / sizes[width], 1.5);
    frame.style.left = ((screen.clientWidth - width*factor) / 2) + 'px';
    frame.style.top = ((screen.clientHeight - sizes[width]*factor) / 2) + 'px';
    frame.style.transform = 'scale(' + factor + ')';
  }
  new ResizeObserver(scale).observe(screen);
  function openViewer(side, playing) {
    screen.replaceChildren();
    activeSide = side;
    live = playing;
    const letter = labels[side];
    $('viewtitle').textContent = letter + ' · ' + title().title + (live ? '　试玩' : '　' + title().labels[moment]);
    $('switcher').textContent = '切换到 ' + labels[1-side];
    $('keyhelp').textContent = live ? 'Enter 开始或重玩' : '实机截图　' + width + ' × ' + sizes[width];
    $('reset').hidden = !live;
    if (!view.open) view.showModal();
    if (live) {
      const frame = document.createElement('iframe');
      frame.setAttribute('sandbox', 'allow-scripts');
      frame.setAttribute('title', letter + ' 游戏');
      frame.referrerPolicy = 'no-referrer';
      frame.width = width;
      frame.height = sizes[width];
      frame.onload = () => {
        if (!view.open || screen.firstChild !== frame) return;
        turn().opened[side] = true;
        refreshVotes();
        scale();
        frame.focus();
      };
      frame.src = entry(side).file;
      screen.append(frame);
      scale();
    } else {
      const path = snapshot(side);
      if (path) {
        const im = new Image();
        im.alt = $('viewtitle').textContent;
        im.src = path;
        screen.append(im);
      } else {
        screen.append(T('p', '没有这张截图。请在对照页选择其他时刻。'));
      }
    }
  }
  view.addEventListener('close', () => {screen.replaceChildren(); render();});
  $('switcher').onclick = () => openViewer(1-activeSide, live);
  $('reset').onclick = () => openViewer(activeSide, true);
  for (const btn of document.querySelectorAll('.dismiss')) btn.onclick = () => btn.closest('dialog').close();

  $('catalog').onclick = () => {
    $('grid').replaceChildren();
    for (const name of new Set(works.map(w => w.title))) {
      const row = T('div', '', 'item');
      row.append(T('b', name));
      works.forEach((w,i) => {
        if (name !== w.title) return;
        const state = states[w.key];
        const text = '第' + w.round + '轮 ' + ['','◐','●'][count(state)];
        const btn = button(text, () => {$('picker').close(); go(i);});
        btn.classList.toggle('chosen', i === index);
        if (state.revealed) btn.title = '已揭晓';
        row.append(btn);
      });
      $('grid').append(row);
    }
    $('picker').showModal();
  };
  $('prev').onclick = () => go(index-1);
  $('next').onclick = () => go(index+1);
  $('reveal').onclick = () => {if (!blind && !turn().revealed) $('confirm').showModal();};
  $('yes').onclick = () => {
    if (blind) return;
    $('confirm').close();
    turn().revealed = true;
    render();
    $('results').scrollIntoView({block:'nearest'});
  };
  $('export').onclick = () => {
    const data = blind ? {version:2, study, participant, ballots:states} : {version:1, study, ballots:states};
    const file = new Blob([JSON.stringify(data, null, 2)], {type:'application/json'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(file);
    a.download = preview ? study + '.json' : guidance ? '开工美术建议投票.json' : '同题试玩投票.json';
    if (blind) a.download = '匿名试玩-' + participant.slice(0, 8) + '.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    notify('已生成本机投票文件');
  };
  document.addEventListener('keydown', ev => {
    if (ev.altKey || ev.ctrlKey || ev.metaKey || document.querySelector('dialog[open]')) return;
    if (ev.key === 'ArrowLeft') go(index-1);
    if (ev.key === 'ArrowRight') go(index+1);
  });
  render();
})();
