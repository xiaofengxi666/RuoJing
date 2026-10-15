"""Deterministic knowledge views: lossless deduplication, topics and citation checks.

Source records stay independent. A merged view never broadens their scope, publication
state or permissions, and automatically splits when one source is edited.
"""
import copy
import hashlib
import json
import posixpath
import re
import unicodedata
import time
from collections import Counter, defaultdict
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit, urlunsplit

from .events import now
from .retrieval import tokens

TOPICS = {
    "design": ("策划与玩法", ("策划", "玩法", "关卡", "gdd", "机制", "数值", "设计")),
    "art": ("美术与资产", ("美术", "像素", "贴图", "材质", "配色", "精灵", "sprite", "模型")),
    "license": ("素材授权", ("授权", "许可", "license", "版权", "商用", "署名", "cc0")),
    "engineering": ("引擎与工程", ("引擎", "godot", "unity", "unreal", "phaser", "代码", "存档", "架构", "性能")),
    "qa": ("验收与制作经验", ("验收", "测试", "失败", "复盘", "修复", "bug", "经验", "qa")),
    "audio": ("音频与叙事", ("音效", "音乐", "音频", "对白", "剧情", "audio")),
}


def content_key(content):
    # Preserve indentation and internal whitespace: code and literal values are facts.
    text = unicodedata.normalize("NFC", content.replace("\r\n", "\n").replace("\r", "\n")).strip("\n\ufeff")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def scope_key(item):
    return (item.get("project_id"), tuple(sorted(item.get("roles", []))),
            tuple(sorted(item.get("engines", []))), item.get("status", "published"))


def merge_views(items):
    groups = defaultdict(list)
    for item in items:
        groups[(content_key(item["content"]), scope_key(item))].append(item)
    merged = []
    for members in groups.values():
        members = sorted(members, key=lambda item: (item.get("created_at", ""), item["id"]))
        primary = copy.deepcopy(members[0])
        if len(members) > 1:
            primary["aliases"] = [item["id"] for item in members[1:]]
            primary["references"] = [{key: copy.deepcopy(item[key]) for key in
                                      ("id", "version", "title", "source", "origin") if key in item} for item in members]
            primary["tags"] = list(dict.fromkeys(tag for item in members for tag in item.get("tags", [])))
        merged.append(primary)
    return merged


def without_code(content):
    return re.sub(r"`[^`\n]*`", "", re.sub(r"(?ms)^\s*(`{3,}|~{3,}).*?^\s*\1\s*$", "", content))


def anchors(content):
    result, seen = set(), Counter()
    text = re.sub(r"(?ms)^\s*(`{3,}|~{3,}).*?^\s*\1\s*$", "", content)
    for heading in re.findall(r"(?m)^#{1,6}\s+(.+?)\s*#*\s*$", text):
        heading = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", heading)
        slug = re.sub(r"[^\w\-\s]", "", heading.lower()).strip().replace(" ", "-")
        suffix = f"-{seen[slug]}" if seen[slug] else ""
        seen[slug] += 1
        result.add(slug + suffix)
    result.update(html_anchors(text))
    return result


def html_anchors(content):
    class Parser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.found = set()

        def handle_starttag(self, tag, attrs):
            self.found.update(value for key, value in attrs if value and (key == 'id' or (tag == 'a' and key == 'name')))
    parser = Parser()
    parser.feed(content)
    return parser.found


def references(content):
    text = without_code(content)
    definitions = {label.casefold().strip(): target for label, target in re.findall(r"(?m)^\s*\[([^\]]+)\]:\s*<?([^\s>]+)>?", text)}
    refs = []
    # Balanced URL parentheses (common in wiki links), angle destinations and titles.
    destination = r"<[^>]+>|(?:[^\s()\\]|\\.|\((?:[^()\\]|\\.)*\))+"
    for label, target in re.findall(r"!?\[([^\]]*)\]\(\s*(" + destination + r")(?:\s+[^)]*)?\)", text):
        refs.append((label, target.strip("<>")))
    for label, key in re.findall(r"(?<!!)\[([^\]\n]+)\]\[([^\]\n]*)\]", text):
        refs.append((label, definitions.get((key or label).casefold().strip(), "missing-definition:" + (key or label))))
    for label in re.findall(r"(?<![\[!])\[([^\]\n]+)\](?![\[\](:])", text):
        if not label.startswith('^') and label.casefold().strip() in definitions:
            refs.append((label, definitions[label.casefold().strip()]))
    refs.extend((label, "knowledge:" + target.split("|", 1)[0]) for target, label in
                ((match, match.split("|", 1)[-1]) for match in re.findall(r"\[\[([^\]\n]+)\]\]", text)))
    for label in re.findall(r"\[\^([^\]\n]+)\](?!:)", text):
        refs.append((label, "footnote:" + label if "^" + label in definitions else "missing-definition:^" + label))
    # Remove parsed Markdown constructs before discovering bare URLs, avoiding a
    # second truncated citation for URLs containing parentheses.
    bare = re.sub(r"!?\[([^\]]*)\]\(\s*(" + destination + r")(?:\s+[^)]*)?\)", "", text)
    bare = re.sub(r"(?m)^\s*\[[^\]]+\]:.*$", "", bare)
    refs.extend(("链接", url.rstrip(".,，。；;")) for url in re.findall(r"https?://[^\s<>\]\)\"']+", bare))
    unique = {}
    for label, target in refs:
        unique.setdefault(target, (label, target))
    return list(unique.values())


def canonical_url(value):
    try:
        parts = urlsplit(value)
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), unquote(parts.path).rstrip("/"), parts.query, ""))
    except ValueError:
        return value


def citation_report(item, items, sources):
    by_id = {entry["id"]: entry for entry in items}
    paths, urls, titles = defaultdict(list), defaultdict(list), defaultdict(list)
    for entry in items:
        origin = entry.get("origin", {})
        paths[(origin.get("source_id"), origin.get("path"))].append(entry)
        urls[canonical_url(entry.get("source", ""))].append(entry)
        titles[entry["title"]].append(entry)
    source_by_id = {source["id"]: source for source in sources}
    origin = item.get("origin", {})
    issues = []
    if not item.get("source"):
        issues.append({"kind": "missing_source", "message": "缺少出处"})
    if origin:
        source = source_by_id.get(origin.get("source_id"))
        entry = (source or {}).get("files", {}).get(origin.get("path"), {})
        if source is None:
            issues.append({"kind": "retired_source", "message": "来源已移除，保留历史出处"})
        elif entry.get("state") != "ready" and not entry.get("detached"):
            issues.append({"kind": "source_unavailable", "message": "来源文件缺失、冲突或读取失败"})
        elif not any(part["id"] == item["id"] for part in entry.get("parts", [])):
            issues.append({"kind": "untracked_source", "message": "来源清单中已无此知识版本"})
        elif entry.get("hash") != origin.get("sha256") and not entry.get("detached"):
            issues.append({"kind": "source_version_mismatch", "message": "知识出处哈希与最近采集版本不同"})
    checks = []
    for label, target in references(item["content"]):
        check = {"label": label[:120], "target": target, "state": "unverified", "targets": []}
        fragment, version, candidates = "", None, []
        try:
            if target.startswith("missing-definition:"):
                check.update(state="broken", message="引用标记没有对应定义")
            elif target.startswith("footnote:"):
                check.update(state="valid", message="脚注定义存在")
            elif target.startswith("knowledge:"):
                key, _, fragment = target[len("knowledge:"):].partition("#")
                fragment = unquote(fragment)
                key, sep, raw_version = key.partition("@v")
                if sep:
                    version = int(raw_version)
                candidates = [by_id[key]] if key in by_id else titles.get(key, [])
                if not candidates:
                    check.update(state="broken", message="引用的知识不存在")
            else:
                url = urlsplit(target)
                fragment = unquote(url.fragment)
                if url.scheme in {"http", "https", "file"}:
                    if url.username or url.password:
                        check.update(state="invalid", message="引用链接包含登录信息")
                    else:
                        candidates = urls.get(canonical_url(target), [])
                        check.update(message="外部链接尚未验证可访问性" if not candidates else "已匹配采集文档")
                elif url.scheme:
                    check.update(state="invalid", message="不支持的引用协议")
                elif not url.path:
                    candidates = [item]
                else:
                    relative = posixpath.normpath(posixpath.join(posixpath.dirname(origin.get("path", "")), unquote(url.path)))
                    candidates = paths.get((origin.get("source_id"), relative), []) if origin else []
                    if relative.startswith("../") or relative.startswith("/"):
                        check.update(state="invalid", message="引用路径超出来源范围")
                        candidates = []
                    elif not candidates:
                        check.update(state="unresolved", message="相对路径未采集，无法校验目标")
            if candidates:
                if version is not None:
                    candidates = [historical for entry in candidates for historical in [entry, *entry.get("history", [])] if historical["version"] == version]
                if not candidates:
                    check.update(state="broken", message="引用版本不存在或已超过保留范围")
                elif len({entry["id"] for entry in candidates}) > 1 and target.startswith("knowledge:"):
                    check.update(state="ambiguous", message="同名知识不唯一，请使用知识 ID")
                elif fragment and not any(fragment in anchors(entry["content"]) for entry in candidates):
                    check.update(state="broken", message="引用的章节锚点不存在")
                else:
                    check.update(state="valid", message="文档与章节引用有效", targets=[entry["id"] for entry in candidates])
        except (ValueError, TypeError):
            check.update(state="invalid", message="引用格式无效")
        checks.append(check)
    return {"knowledge_id": item["id"], "version": item["version"], "issues": issues, "references": checks,
            "valid": not issues and all(check["state"] == "valid" for check in checks)}


def build_space(items, sources, external_checks=None):
    active = [item for item in items if item["status"] != "archived"]
    groups = merge_views(active)
    counts, terms, nodes = Counter(), {}, []
    for item in groups:
        text = item["title"] + " " + " ".join(item.get("tags", [])) + " " + item["content"][:4000]
        terms[item["id"]] = Counter(tokens(text))
        counts.update(terms[item["id"]].keys())
    for item in groups:
        text = (item["title"] + " " + " ".join(item.get("tags", [])) + " " + item["content"][:4000]).lower()
        matched = [key for key, (_, words) in TOPICS.items() if any(word in text for word in words)] or ["other"]
        keywords = sorted(terms[item["id"]], key=lambda word: (-terms[item["id"]][word] / counts[word], word))[:8]
        nodes.append(dict(id=item["id"], title=item["title"], version=item["version"], status=item["status"],
                          topics=matched, keywords=keywords, content_key=content_key(item["content"]),
                          members=[item["id"], *item.get("aliases", [])], source=item["source"]))
    canonical = {member: node["id"] for node in nodes for member in node["members"]}
    reports = [citation_report(item, items, sources) for item in active]
    for report in reports:
        saved = (external_checks or {}).get(report["knowledge_id"], {})
        if saved.get("version") != report["version"]:
            continue
        for ref in report["references"]:
            if ref["state"] == "unverified" and ref["target"] in saved.get("results", {}):
                ref.update(saved["results"][ref["target"]])
        report["valid"] = not report["issues"] and all(ref["state"] == "valid" for ref in report["references"])
    edges = {}
    for report in reports:
        for ref in report["references"]:
            for target in ref["targets"]:
                pair = (canonical[report["knowledge_id"]], canonical.get(target, target))
                if pair[0] != pair[1]:
                    edges[(*pair, "citation")] = dict(source=pair[0], target=pair[1], kind="citation", label=ref["label"])
    # Bounded inverted index: score only documents sharing uncommon terms.
    inverted = defaultdict(list)
    for node in nodes:
        for term in node["keywords"]:
            if counts[term] <= 40:
                inverted[term].append(node["id"])
    for node in nodes:
        scores = Counter(target for term in node["keywords"] for target in inverted[term] if target != node["id"])
        for target, score in scores.most_common(3):
            if score >= 2:
                pair = tuple(sorted((node["id"], target)))
                edges.setdefault((*pair, "related"), dict(source=pair[0], target=pair[1], kind="related", label="共同关键词", score=score))
    topics = [dict(id=key, name=name, documents=[node["id"] for node in nodes if key in node["topics"]])
              for key, name in [(key, value[0]) for key, value in TOPICS.items()] + [("other", "其他资料")]]
    revision = hashlib.sha256(json.dumps({'documents': [(item['id'], item['version']) for item in items],
        'sources': [(source['id'], source['version']) for source in sources], 'checks': external_checks}, sort_keys=True).encode()).hexdigest()
    return dict(revision=revision, generated_at=now(), nodes=nodes, edges=list(edges.values()), topics=topics,
                citations=reports, merged_count=len(active) - len(groups), record_count=len(active))


def check_external_citations(library, item_id, version):
    from .library import LibraryConflict
    from .public_http import fetch_public
    with library._lock:
        items = copy.deepcopy(library._data["knowledge"])
        item = next((entry for entry in items if entry["id"] == item_id), None)
        if item is None:
            raise KeyError(item_id)
        if item["version"] != version:
            raise LibraryConflict("知识已变化，请刷新后校验引用")
        report = citation_report(item, items, library._data["knowledge_sources"])
        saved = copy.deepcopy(library._data.get('knowledge_link_checks', {}).get(item_id, {}))
    results = saved.get('results', {}) if saved.get('version') == version else {}
    started, checked = time.monotonic(), 0
    targets = list(dict.fromkeys(ref["target"] for ref in report["references"] if ref["state"] == "unverified"))
    pending = [target for target in targets if target not in results]
    # Resume long documents before rechecking previously inspected links.
    for target in pending or sorted(targets, key=lambda url: results[url].get('checked_at', '')):
        if checked >= 20 or time.monotonic() - started > 45:
            break
        checked += 1
        try:
            fragment = unquote(urlsplit(target).fragment)
            response = fetch_public(target, headers_only=not fragment)
            code = response["status"]
            # Reachability is not evidence that a cited claim is true.
            state = "reachable" if code == 200 else "broken" if code in {404, 410} else "unverified"
            message = "链接可访问；内容真实性需人工核验" if code == 200 else f"HTTP {code}：未确认可用"
            if code == 200 and fragment:
                if fragment in html_anchors(response['text']):
                    message = "链接可访问且页面包含目标锚点；内容真实性需人工核验"
                else:
                    state, message = 'unverified', '页面可访问，但未找到目标锚点；动态页面需人工核验'
            results[target] = dict(state=state, http_status=code, checked_at=now(), message=message)
        except ValueError as error:
            results[target] = dict(state="unverified", message=str(error), checked_at=now())
    with library._lock:
        data = copy.deepcopy(library._data)
        current = next((entry for entry in data["knowledge"] if entry["id"] == item_id), None)
        if current is None or current["version"] != version:
            raise LibraryConflict("校验期间知识已变化，本轮结果未保存")
        data.setdefault("knowledge_link_checks", {})[item_id] = dict(version=version, results=results, checked_at=now())
        library._commit(data)
    return dict(checked=checked, remaining=sum(target not in results for target in targets), results=results)
