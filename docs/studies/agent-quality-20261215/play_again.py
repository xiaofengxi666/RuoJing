"""Upgrade the verified v2 offline room. Keep the old games, archive and votes intact."""
import argparse
from copy import deepcopy
from collections import Counter
import json
from pathlib import Path
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-preview-20261214"))
from blind import TRACKER, digest, encoded, read, require, summarize, write_package

STAGES = ("opened", "started", "played", "finished", "restarted", "continued")
CONTROLS = {"snow1": "12", "tram1": "123", "pond1": "12", "cloud2": "12"}


def replace(text, old, new):
    require(text.count(old) == 1, "原试玩室结构已改变，请重新核对 " + old[:42])
    return text.replace(old, new, 1)


def room_script(script):
    """Retain the shared offline UI. Tighten the unlock condition and never overwrite old votes."""
    text = script.decode().replace("\r\n", "\n")
    stages = json.dumps(STAGES)
    intro = """
  const steps = STAGES;
  const validRounds = row => steps.every((key, n) =>
    Array.isArray(row[key]) && row[key].length === 2 && row[key].every((v,i) =>
      typeof v === 'boolean' && (!v || !n || row[steps[n-1]][i]))) &&
    (!row.feel || row.finished.every(Boolean));
  const storageKey = study + '-v3';
"""
    text = replace(text, "  const storageKey = study + (blind ? '-v2' : '-v1');", intro.replace("STAGES", stages))
    text = replace(text, "(!old.feel || old.played.every(Boolean))", "validRounds(old)")
    text = replace(text, "if (blind) states[work.key].played = [false, false];",
                   "for (const stage of steps) states[work.key][stage] = [false,false];")
    text = replace(text, "blind ? turn().played : turn().opened", "turn().finished")
    text = replace(text, "'已试玩' : '匿名作品'", "'已结算' : '匿名作品'")
    text = replace(text, "const bar = T('div', '', 'shothead');",
                   "const bar = T('div', '', 'shothead');\n    bar.classList.toggle('done', playedSides()[side]);")
    text = replace(text, "'凭实际体验选择。'", "'两款均已结算，可投票或跳过。'")
    text = replace(text, "两款都要开始并操作一次。", "两款都到结算后可投票。")
    text = replace(text, "再试试 ", "还需玩完 ")
    text = replace(text, "两款都要开始游戏并操作一次，才能投重玩票。", "两款都到过结算画面，才能投重玩票。")
    text = replace(text, "导出包含随机编号、顺序、选择和是否已操作，不记录按键内容。",
                   "导出包含随机编号、顺序、选择，以及是否打开、开始、操作、结算、重开和继续操作。"
                   "不采集具体按键、分数或用时，也不会联网。")
    text = replace(text, "version:2, study", "version:3, study")
    text = replace(text, "if (blind) a.download = '匿名试玩-'", "if (blind) a.download = '匿名试玩-v3-'")
    start = text.index("      frame.onload = () => {")
    end = text.index("      frame.src = entry(side).file;", start)
    text = text[:start] + """
      frame.setAttribute('aria-busy', 'true');
      frame.tabIndex = -1;
      $('viewtitle').textContent = letter + ' · 正在加载';
      setTimeout(() => {
        if (view.open && screen.firstChild === frame && !frame.dataset.ready) {
          $('viewtitle').textContent = letter + ' · 未就绪，请重新载入';
        }
      }, 8000);
""" + text[end:]
    begin = text.index("  if (blind) window.addEventListener('message'")
    end = text.index("  function scale()", begin)
    return (text[:begin] + """
  window.addEventListener('message', event => {
    const frame = screen.querySelector('iframe');
    if (!view.open || !live || !frame || event.source !== frame.contentWindow ||
        typeof event.data !== 'string' || !event.data.startsWith('round-study:')) return;
    const stage = event.data.slice('round-study:'.length);
    if (stage === 'ready' && !frame.dataset.ready) {
      frame.dataset.ready = 'yes';
      frame.removeAttribute('aria-busy');
      frame.tabIndex = 0;
      turn().opened[activeSide] = true;
      $('viewtitle').textContent = labels[activeSide] + ' · ' + title().title + '　试玩';
      refreshVotes();
      scale();
      frame.focus();
      return;
    }
    const n = steps.indexOf(stage);
    if (!frame.dataset.ready || n < 1 || !turn()[steps[n-1]][activeSide]) return;
    if (stage === 'finished') $('viewtitle').textContent = labels[activeSide] + ' · 已结算';
    if (stage === 'restarted') $('viewtitle').textContent = labels[activeSide] + ' · ' + title().title + '　试玩';
    if (turn()[stage][activeSide]) return;
    turn()[stage][activeSide] = true;
    refreshVotes();
  });
""" + text[end:]).encode()


def build(original, output):
    key = read(original / "key.json")
    archive = original / "play.zip"
    require(digest(archive.read_bytes()) == key["archive"], "原压缩包与校验记录不符")
    with ZipFile(archive) as bundle:
        files = {name: bundle.read(name) for name in bundle.namelist()}
    require(all(not Path(name).is_absolute() and ".." not in Path(name).parts and "\\" not in name
                and ":" not in name and name != "key.json" for name in files), "原包路径异常")
    require(set(key["pairs"]) == set(CONTROLS) and set(key["arms"]) == {"mind", "codex"}, "对照题目不符")
    cards = json.loads(files.pop("games.js").split(b"window.studies = ")[1].rstrip(b";\r\n"))
    require(len(cards) == len(CONTROLS) and {c["key"] for c in cards} == set(CONTROLS), "配对不完整")
    mapping = {}
    tracker = (HERE / "rounds.js").read_bytes().replace(b"\r\n", b"\n")
    for card in cards:
        name = card["key"]
        mapping[name] = {}
        controls = CONTROLS[name].encode()
        old = TRACKER.replace(b"CONTROLS", controls)
        new = b"<script>" + tracker.replace(b"CONTROLS", controls) + b"</script>"
        for item in card["works"]:
            data = files.pop(item["file"])
            require(digest(data)[:24] == item["id"] and data.count(old) == 1, "旧版游戏或观察器不符")
            # Restrict the packaging change to the observer and script start tags.
            # There are no external scripts or load handlers in these eight files.
            tags = [(b'<script>', b'<script type="text/plain" data-round-script="classic">'),
                    (b'<script type="module">', b'<script type="text/plain" data-round-script="module">')]
            head, body = data.split(old)
            require(b"<script" not in head and body.count(b"<script") == sum(body.count(t) for t, _ in tags)
                    and 1 <= body.count(b"<script") == body.count(b"</script>"), "请复核作品的脚本启动方式")
            for tag, pending in tags:
                require(pending not in body, "作品已有启动标记")
                body = body.replace(tag, pending)
            changed = head + new + body
            restored = changed.replace(new, old, 1)
            for tag, pending in tags:
                restored = restored.replace(pending, tag)
            require(restored == data, "游戏内容发生了变化")
            ident = digest(changed)[:24]
            mapping[name][ident] = key["pairs"][name][item["id"]]
            item.update(id=ident, file="games/" + ident + ".html")
            files[item["file"]] = changed
        require(set(mapping[name].values()) == set(key["arms"]), "来源不完整")
        card["works"].sort(key=lambda item: item["id"])
    files["room.js"] = room_script(files["room.js"])
    html = files["index.html"].decode()
    note = ('<p class="round-note">两款都玩到结算后可投重玩票，也可跳过。'
            '导出包含随机编号、顺序、选择和各款是否打开、开始、操作、结算、重开及继续操作。'
            '不会联网，切换作品会重置当前局。</p>')
    files["index.html"] = replace(html, '<section class="toolbar">', note + '<section class="toolbar">').encode()
    files["room.css"] += b"\n.round-note{font-size:13px;color:#485e5a;line-height:1.65;margin:10px 0 0}\n"
    files["room.css"] += b'#stage iframe[aria-busy]{opacity:0;pointer-events:none}\n'
    files["room.css"] += b"""
.done .work{color:#026055}
@media(max-width:730px) {
  .shothead{padding:0 1px 6px;gap:5px;min-height:46px;flex-wrap:nowrap}
  .shothead .zoom{display:none}
  .shothead .work{display:block;margin:0 auto;color:#566966;font-size:11px;white-space:nowrap}
  .shothead.done .work{color:#026055}
  .shothead .play{padding:5px 8px;min-height:40px}
  .shothead .play svg{display:none}
  .shothead .mark{flex-shrink:0}
  .shothead.done .mark{background:#026055}
}
@media(max-width:365px) {
  .shothead{gap:3px}
  .shothead .play{padding:4px 6px}
}
"""
    result = write_package(output, key["arms"], files, cards, mapping, key["archive"])
    require(result["study"] != key["study"], "新旧批次不应混用")
    print(result["study"], result["archive"], output / "play.zip")


def tally(key, exports):
    """Validate booleans and order, then reuse the v2 randomization and vote decoder."""
    entries, seen = [], {}
    stages = {name: {arm: Counter({s: 0 for s in STAGES}) for arm in key["arms"]} for name in key["pairs"]}
    paired = {name: dict.fromkeys([*key["arms"], "both", "neither", "incomplete"], 0) for name in key["pairs"]}
    for data in exports:
        require(isinstance(data, dict) and set(data) == {"version", "study", "participant", "ballots"}
                and type(data.get("version")) is int and data["version"] == 3 and data.get("study") == key["study"]
                and isinstance(data.get("participant"), str) and isinstance(data.get("ballots"), dict)
                and set(data["ballots"]) == set(key["pairs"]), "答卷批次、匿名编号或题目无效")
        participant = data["participant"]
        record = deepcopy(data)
        record["version"] = 2
        for row in record["ballots"].values():
            require(isinstance(row, dict) and isinstance(row.get("order"), list)
                    and all(isinstance(i, str) for i in row["order"]), "顺序无效")
            require(isinstance(row, dict) and all(isinstance(row.get(s), list) and len(row[s]) == 2
                    and all(type(v) is bool for v in row[s]) for s in STAGES), "试玩记录无效")
            require(all(not row[b][i] or row[a][i] for a, b in zip(STAGES, STAGES[1:]) for i in (0, 1)),
                    "试玩阶段不连续")
            require(row.get("feel") is None or all(row["finished"]), "投重玩票前须两款均结算")
            for field in set(STAGES) - {"opened", "played"}:
                row.pop(field)
        entries.append(record)
        require(participant not in seen or encoded(seen[participant]) == encoded(data),
                "同一编号有不同答卷，请只保留最终导出")
        seen[participant] = data
    result = summarize(key, entries)
    result["version"] = 3
    for data in seen.values():
        for name, row in data["ballots"].items():
            arms = [key["pairs"][name][item] for item in row["order"]]
            for i, arm in enumerate(arms):
                stages[name][arm].update(s for s in STAGES if row[s][i])
            continued = [arm for i, arm in enumerate(arms) if row["continued"][i]]
            label = ("incomplete" if not all(row["finished"]) else
                     "both" if len(continued) == 2 else continued[0] if continued else "neither")
            paired[name][label] += 1
    result.update(stages=stages, second_round_action=paired)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("package", type=Path)
    parser.add_argument("--from-v2", type=Path)
    parser.add_argument("--ballots", type=Path, nargs="+")
    args = parser.parse_args()
    if args.from_v2 and not args.ballots:
        build(args.from_v2, args.package)
    elif args.ballots and not args.from_v2:
        print(json.dumps(tally(read(args.package / "key.json"), [read(path) for path in args.ballots]),
                         indent=2, ensure_ascii=False))
    else:
        parser.error("select --from-v2 or --ballots")
