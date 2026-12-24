"""Format canvas design documents and group related nodes into task briefs."""
import csv
import io
import json

from .canvas_rules import references
from . import canvas_runtime
from .canvas_media import GENERATION_TYPES
from .page_layout import page_dir

TASK_INSTRUCTIONS_LIMIT = 7800
NODE_LABELS = {"game": "游戏", "params": "数值表", "entity": "角色 / 道具", "level": "关卡", "rule": "规则", "note": "便签"}
NODE_LABELS.update(text="文本生成", image="图片生成", video="视频生成", model3d="3D 生成")
NODE_LABELS['effect'] = '特效'
NODE_LABELS['blockout'] = '白膜场景'
NODE_LABELS.update(component='游戏组件', page='页面拼装', audio='音频', playtest='试玩验收')
NODE_LABELS.update(input='输入映射', animation='动画')

QUEST_LANES = {'main': '主线', 'side': '支线', 'hidden': '隐藏'}
QUEST_STATUSES = {'draft': '草案', 'writing': '编写中', 'implemented': '已实装'}
CHARACTER_ROLES = {'protagonist': '主角', 'deuteragonist': '第二主角', 'supporting': '配角', 'mentor': '导师', 'ally': '盟友',
                   'antagonist': '反派', 'npc': 'NPC', 'faction': '势力'}


def _cell(value) -> str:
    """Markdown 表格单元格：换行转 <br>，竖线转义，空值显示为破折号。"""
    text = str(value or '').strip()
    return text.replace('|', '\\|').replace('\r', '').replace('\n', '<br>') if text else '—'


def _design_documents(nodes: list[dict]) -> dict[str, str | bytes]:
    """设计包里给人读的文档：角色、任务线、世界地图、配方、开发进度和数值表；没有内容的部分不生成。"""
    by_id = {n['id']: n for n in nodes}
    name = lambda key: by_id[key]['name'] if key in by_id else '（未导出）'  # noqa: E731
    files: dict[str, str | bytes] = {}
    quests = [n for n in nodes if n['type'] == 'rule' and n['data'].get('quest')]
    places = [n for n in nodes if n['type'] == 'level' and n['data'].get('location')]
    place_of: dict[str, list[str]] = {}
    for n in places:
        if n['data']['location'].get('quest_id'):
            place_of.setdefault(n['data']['location']['quest_id'], []).append(n['name'])

    cards = [n for n in nodes if n['type'] == 'entity' and n['data'].get('character')]
    if cards:
        lines = ['# 角色设定', '']
        for n in cards:
            card = n['data']['character']
            lines += [f"## {n['name']}（{CHARACTER_ROLES.get(card.get('role') or 'supporting', '配角')}）", '',
                      f"- 身份：{card.get('identity') or '未填写'}",
                      f"- 性格：{card.get('personality') or '未填写'}",
                      f"- 动机 / 目标：{card.get('motivation') or '未填写'}"]
            if n['data'].get('description'):
                lines.append(f"- 描述：{n['data']['description']}")
            if card.get('relations'):
                lines.append('- 关系：' + '；'.join(f"{r['label']} → {name(r['target'])}" for r in card['relations']))
            lines.append('')
        files['文档/角色设定.md'] = '\n'.join(lines)

    if quests:
        lines = ['# 剧情任务线', '']
        for lane, title in QUEST_LANES.items():
            rows = [q for q in quests if q['data']['quest'].get('lane', 'main') == lane]
            if not rows:
                continue
            lines += [f'## {title}', '', '| 任务 | 进度 | 触发条件 | 任务结果 | 后续任务 | 发生地点 |', '| --- | --- | --- | --- | --- | --- |']
            for q in rows:
                quest = q['data']['quest']
                lines.append('| ' + ' | '.join(_cell(v) for v in (
                    q['name'], QUEST_STATUSES.get(quest.get('status') or 'draft', '草案'), q['data'].get('when'),
                    q['data'].get('then'), '、'.join(name(t) for t in quest.get('next') or []),
                    '、'.join(place_of.get(q['id'], [])))) + ' |')
            lines.append('')
        files['文档/任务线.md'] = '\n'.join(lines)

        total = len(quests)
        counts = {key: sum(1 for q in quests if (q['data']['quest'].get('status') or 'draft') == key) for key in QUEST_STATUSES}
        done = counts['implemented'] + counts['writing'] / 2
        lines = ['# 开发进度', '', f"任务实装度：{round(100 * done / total)}%（已实装算 1、编写中算 0.5）", '',
                 '| 任务线 | 已实装 | 编写中 | 草案 |', '| --- | --- | --- | --- |']
        for lane, title in QUEST_LANES.items():
            rows = [q for q in quests if q['data']['quest'].get('lane', 'main') == lane]
            if rows:
                lines.append(f"| {title} | " + ' | '.join(
                    str(sum(1 for q in rows if (q['data']['quest'].get('status') or 'draft') == key))
                    for key in ('implemented', 'writing', 'draft')) + ' |')
        lines.append(f"| 合计 | {counts['implemented']} | {counts['writing']} | {counts['draft']} |")
        files['文档/开发进度.md'] = '\n'.join(lines) + '\n'

    maps = [n for n in nodes if n['type'] == 'level' and n['data'].get('tilemap')]
    if places or maps:
        lines = ['# 世界与地图', '']
        if places:
            lines += ['## 地点', '']
            for n in places:
                loc = n['data']['location']
                quest = f" · 关联任务：{name(loc['quest_id'])}" if loc.get('quest_id') else ''
                owner = loc.get('map_id')
                visible_maps = [m for m in maps if not owner or m['id'] == owner]
                cells = []
                for m in visible_maps:
                    grid = m['data']['tilemap']
                    x = min(grid['cols'] - 1, int(loc['x'] * grid['cols'] / 100))
                    y = min(grid['rows'] - 1, int(loc['y'] * grid['rows'] / 100))
                    cells.append(f"{m['name']}（第 {x} 列第 {y} 行）")
                scope = (' · 所属地图：' if owner else ' · 共享地点：') + '、'.join(cells) if cells else ''
                desc = f" — {n['data']['description']}" if n['data'].get('description') else ''
                lines.append(f"- {n['name']}（横 {loc['x']}%，纵 {loc['y']}%）{quest}{scope}{desc}")
            lines.append('')
        for n in maps:
            lines += [f"## {n['name']}", '', '```', _tilemap_text(n['name'], n['data']['tilemap']), '```', '']
        files['文档/世界与地图.md'] = '\n'.join(lines)

    recipes = [n for n in nodes if n['type'] == 'rule' and n['data'].get('recipe')]
    if recipes:
        made = {r['data']['recipe']['product']['name'] for r in recipes}
        used = {i['name'] for r in recipes for i in r['data']['recipe']['ingredients']}
        amount = lambda a: f"{a['quantity']} × {a['name']}"  # noqa: E731
        lines = ['# 合成配方', '']
        lines += [f"- {r['name']}：" + ' + '.join(amount(i) for i in r['data']['recipe']['ingredients'])
                  + ' → ' + amount(r['data']['recipe']['product']) for r in recipes]
        order = list(dict.fromkeys([i['name'] for r in recipes for i in r['data']['recipe']['ingredients']]
                                   + [r['data']['recipe']['product']['name'] for r in recipes]))
        lines += ['', '## 合成层级', '',
                  '- 原材料：' + ('、'.join(x for x in order if x in used and x not in made) or '无'),
                  '- 中间产物：' + ('、'.join(x for x in order if x in used and x in made) or '无'),
                  '- 最终产物：' + ('、'.join(x for x in order if x in made and x not in used) or '无'), '']
        files['文档/合成配方.md'] = '\n'.join(lines)

    table = [(n['name'], NODE_LABELS.get(n['type'], n['type']), item) for n in nodes for item in n['data'].get('items') or []]
    if table:
        out = io.StringIO()
        writer = csv.writer(out, lineterminator='\r\n')
        writer.writerow(['节点', '类型', '数值项', '值', '单位', '说明'])
        for node_name, kind, item in table:
            value = item.get('value')
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            writer.writerow([node_name, kind, item.get('label') or item.get('key'),
                             ('开启' if value else '关闭') if isinstance(value, bool) else value,
                             item.get('unit') or '', item.get('hint') or ''])
        # 带 BOM，Excel 直接双击打开不会乱码。
        files['数据/数值表.csv'] = out.getvalue().encode('utf-8-sig')

    if files:
        index = {'设计说明.md': '交给 AI 实现游戏的完整制作说明', 'design.json': '结构化的节点、连线与素材清单',
                 '文档/角色设定.md': '角色定位、身份、性格、动机与关系', '文档/任务线.md': '主线 / 支线 / 隐藏任务的条件、结果、后续与地点',
                 '文档/开发进度.md': '各任务线的实装进度', '文档/世界与地图.md': '地点坐标与图块地图',
                 '文档/合成配方.md': '配方与原材料 → 中间产物 → 最终产物层级', '数据/数值表.csv': '全部数值项，可用 Excel 打开'}
        present = ['设计说明.md', 'design.json', *files]
        files['README.md'] = '# 设计包内容\n\n' + '\n'.join(f"- `{f}`：{index[f]}" for f in present if f in index) + \
            ('\n- `assets/`：引用的素材文件' if any(n['data'].get('asset_id') for n in nodes) else '') + '\n'
    return files


def _fmt_value(item: dict) -> str:
    value = item.get("value")
    if isinstance(value, bool):
        return "开启" if value else "关闭"
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    unit = str(item.get("unit") or "").strip()
    return f"{value}{(' ' + unit) if unit else ''}"


# 与前端 canvas-tilemap.ts 的 TERRAINS / STAMPS 一致，tilemapText 输出必须逐字相同。
TILE_TERRAINS = {'g': ('草地', '.'), 'w': ('水面', '~'), 'r': ('道路', '='),
                 'x': ('墙', '#'), 'f': ('地板', '_'), 'd': ('门', '+')}
TILE_STAMPS = {'tree': ('树', 'T'), 'pine': ('松树', 'P'), 'flower': ('花丛', '*'), 'lamp': ('路灯', 'i'),
               'well': ('水井', 'O'), 'boat': ('船', 'B'), 'crate': ('木箱', 'C'), 'hazard': ('危险', '!')}


def _tilemap_text(name: str, tilemap: dict) -> str:
    legend = ' '.join(f"{char} {label}" for label, char in TILE_TERRAINS.values()) + ' ' + \
             ' '.join(f"{char} {label}" for label, char in TILE_STAMPS.values())
    cols = tilemap['cols']
    stamp_at = {s['y'] * cols + s['x']: TILE_STAMPS[s['kind']][1] for s in tilemap.get('stamps') or []}
    tiles = tilemap['tiles']
    lines = [''.join(stamp_at.get(y * cols + x) or TILE_TERRAINS.get(tiles[y * cols + x], ('?', '?'))[1]
                     for x in range(cols)) for y in range(tilemap['rows'])]
    names = ''
    if tilemap.get('labels'):
        names = '\n地名：' + '、'.join(f"{l['text']}（第 {l['x']} 列第 {l['y']} 行）" for l in tilemap['labels'])
    elevations = tilemap.get('elevations')
    heights = ''
    if elevations and any(h != '0' for h in elevations):
        heights = '\n地形高度（0–4 层）：\n' + '\n'.join(
            elevations[i:i + cols] for i in range(0, len(elevations), cols))
    return (f"图块地图「{name}」{cols}×{tilemap['rows']}（每个字符一格，左上角为第 0 列第 0 行）：\n"
            f"图例：{legend}\n" + '\n'.join(lines) + names + heights)


def _node_brief(node: dict) -> str:
    """给任务说明的一行节点摘要，与前端 nodeSummary 保持同样的信息层级。"""
    data, type_ = node.get("data") or {}, node["type"]
    if type_ == "game":
        text = " ".join(str(x) for x in (data.get("summary"), data.get("goal")) if x)
    elif type_ == "rule":
        text = f"当 {data.get('when') or '（未写）'}，则 {data.get('then') or '（未写）'}"
        if data.get('structure'):
            text += '；结构化事件/条件/动作（以此为准）：' + json.dumps(data['structure'], ensure_ascii=False)
        if not data.get("enabled", True):
            text += "（先不启用）"
    elif type_ == "note":
        text = str(data.get("text") or "")
    elif type_ in GENERATION_TYPES:
        text = str(data.get("prompt") or "") + "；" + str(data.get("output_text") or data.get("asset_id") or "未生成")
    elif type_ in ('input', 'animation'):
        text = json.dumps(data, ensure_ascii=False)
    elif type_ == 'effect':
        text = f"{data['effect_id']}；参数：{json.dumps(data['options'], ensure_ascii=False)}；{data.get('description') or ''}"
        if data.get('composition'):
            text += f"；自制特效工程：{json.dumps(data['composition'], ensure_ascii=False)}"
        if data.get('asset_id'):
            text += f"；项目特效资产 {data['asset_id']}（透明 PNG 精灵图，帧信息见资产元数据 pixel_effect）"
            if data.get('rendered') != {key: data[key] for key in ('effect_id', 'options', 'composition') if key in data}:
                text += '；已保存资产与当前参数不同，请先在特效工作台重新保存，勿把旧图集当作当前效果'
        else:
            text += '；尚未保存特效资产，请先在特效工作台保存精灵图'
    elif type_ == 'component':
        params = json.dumps(data.get('params') or {}, ensure_ascii=False)
        text = (f"游戏组件 {data.get('component_id') or '（未选择）'}，挂载参数（覆盖组件默认值）：{params}；"
                "组件源码与接口见已安装组件清单")
    elif type_ == 'page':
        screen = data.get('screen') or {}
        slots = data.get('slots') or []
        parts = [f"{slot['name']}（{slot['component_id']}）位于 ({slot['x']:.0f}, {slot['y']:.0f}) 尺寸 {slot['width']:.0f}×{slot['height']:.0f}"
                 + (f" 参数 {json.dumps(slot['params'], ensure_ascii=False)}" if slot.get('params') else '')
                 for slot in slots]
        text = (f"页面 {data.get('title') or data.get('slug')}，设计屏幕 {screen.get('width')}×{screen.get('height')} px，"
                + (f"{len(slots)} 个组件：" + '；'.join(parts) if parts else '尚未摆放组件'))
        if data.get('exported'):
            mount = "mountPage(root, overrides, runtime)" if canvas_runtime.uses_runtime([node]) else "mountPage(root, overrides)"
            text += (f"；布局代码已生成在 {data['exported']['path']}，在游戏中用其中的 {mount} 挂载，"
                     "overrides 按组件键传入 onStart 等回调")
        else:
            text += f"；尚未生成布局代码（生成后位于 {page_dir(data.get('slug') or 'main')}/page.js）"
    elif type_ == 'blockout':
        scene = data.get('scene') or {}
        slots = scene.get('slots') or []
        text = str(data.get('prompt') or '')
        if slots:
            parts = []
            for slot in slots:
                lo, hi = slot['bbox']
                size = '×'.join(f"{hi[i] - lo[i]:.2f}" for i in range(3))
                where = f"中心 ({(lo[0] + hi[0]) / 2:.2f}, {lo[1]:.2f}, {(lo[2] + hi[2]) / 2:.2f})"
                done = f"→ 内置资产 {slot['replacedWith']}" if slot.get('replacedWith') else '（仍为灰盒）'
                asset = f"，项目模型 {slot['fittedAssetId']}" if slot.get("fittedAssetId") else ""
                check = f"，试玩 check_id={slot['check_id']}" if slot.get("check_id") else ""
                parts.append(f"{slot['label']} [{slot['id']}, {slot.get('role', 'scenery')}] {size} m {where}{done}{asset}{check}")
            text += ('；' if text else '') + f"白膜场景 {len(slots)} 个物体（米，Y 轴向上）：" + '；'.join(parts)
        else:
            text += ('；' if text else '') + '尚未生成白膜'
    else:
        text = str(data.get("description") or "")
        if type_ == 'level' and data.get('tilemap'):
            text += ('；' if text else '') + _tilemap_text(node['name'], data['tilemap'])
    items = data.get("items") or []
    if items:
        summary = "，".join(f"{item.get('label') or item.get('key')}={_fmt_value(item)}"
                           + ("（局内，可存档）" if item.get('persist') else "（局内）" if item.get('runtime') else "")
                           for item in items)
        text = (text.strip() + "；" if text.strip() else "") + "数值：" + summary
    if type_ == 'game' and data.get('save_on'):
        text += f"；存档时机 {data['save_on']}"
    exec_ = node.get("exec") or {}
    hints = []
    if exec_.get("role"):
        hints.append(f"由 {exec_['role']} 执行")
    if exec_.get("model"):
        hints.append(f"模型 {exec_['model']}")
    if exec_.get("skill_ids"):
        hints.append("技能 " + "、".join(exec_["skill_ids"]))
    if exec_.get("tools"):
        hints.append("工具 " + "、".join(exec_["tools"]))
    if hints:
        text += "（" + "；".join(hints) + "）"
    return text.strip()


def _components(nodes: list[dict], edges: list[dict]) -> list[list[dict]]:
    """按无向连线分组；同一组默认由一个专家任务完成，组内可用 exec.group 再拆。"""
    ids = {node["id"] for node in nodes}
    graph = {node_id: set() for node_id in ids}
    for edge in edges:
        source, target = edge.get("from", edge.get("source")), edge.get("to", edge.get("target"))
        if source in ids and target in ids:
            graph[source].add(target)
            graph[target].add(source)
    seen, result = set(), []
    for node in nodes:
        if node["id"] in seen:
            continue
        stack, found = [node["id"]], set()
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            found.add(current)
            stack.extend(graph[current] - seen)
        result.append([node for node in nodes if node["id"] in found])
    return result


def _rules_by_target(nodes: list[dict]) -> dict:
    by_target = {}
    for rule in nodes:
        if rule["type"] != "rule" or not (structure := rule["data"].get("structure")):
            continue
        targets = {(ref["node_id"], ref.get("item_id")) for ref in references(structure)}
        for target in targets:
            by_target.setdefault(target, []).append(rule)
    return by_target


def _related_rule_notes(members, member_ids, rules_by_target):
    matches = {}
    for node in members:
        if node["type"] not in ("entity", "level", "params"):
            continue
        for item_id in [None, *(item["id"] for item in node["data"]["items"])]:
            for rule in rules_by_target.get((node["id"], item_id), ()):
                if rule["id"] not in member_ids:
                    refs = matches.setdefault(rule["id"], (rule, []))[1]
                    refs.append(f"{node['id']}/{item_id}" if item_id else node["id"])
    notes = {}
    for rule_id, (rule, refs) in matches.items():
        data = rule["data"]
        status = "" if data.get("enabled", True) else "（已停用）"
        notes[rule_id] = (f"- 规则「{rule['name']}」[{rule_id}]{status} 引用 {'、'.join(refs)}。"
                          f"当 {data['when'] or '（未写）'}，则 {data['then'] or '（未写）'}")
    return notes


def _append_reference_notes(lines: list[str], notes: list[str]) -> None:
    if not notes:
        return
    lines += ["", "关联规则（只读）与源码绑定："]
    remaining = TASK_INSTRUCTIONS_LIMIT - len("\n".join(lines))
    if sum(len(note) + 1 for note in notes) <= remaining:
        lines.extend(notes)
        return
    remaining -= len(f"\n（篇幅所限，省略 {len(notes)} 条关联信息）")
    omitted = 0
    for note in notes:
        size = len(note) + 1
        if size <= remaining:
            lines.append(note)
            remaining -= size
        else:
            omitted += 1
    lines.append(f"（篇幅所限，省略 {omitted} 条关联信息）")
