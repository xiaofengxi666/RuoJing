"""Preview paragraphs and worksheet rows without writing to the project's canvas."""
import io
import posixpath
import re
import zipfile
from xml.etree import ElementTree as ET

LIMIT = 12 * 1024 * 1024
HEAD = re.compile(r"^(角色|人物|任务|主线(?:任务)?|支线(?:任务)?|隐藏(?:任务)?)[：:\s]+(.+)$")
CHAPTER = re.compile(r"^第[零一二三四五六七八九十百千万\d]+[章节篇部][\s、.：:]*")
SECTIONS = {
    "角色": "character", "人物": "character", "角色设定": "character", "角色表": "character",
    "任务": "quest", "剧情任务": "quest", "任务线": "quest", "主线": "quest", "支线": "quest", "隐藏": "quest",
    "主线任务": "quest", "支线任务": "quest", "隐藏任务": "quest",
    "物品": "item", "道具": "item", "物品表": "item", "道具表": "item",
}
LANES = {"支线": "side", "隐藏": "hidden"}
CHARACTER_ROLES = {"主角", "主人公", "第二主角", "导师", "反派", "盟友", "配角", "势力", "NPC"}
FIELDS = {"身份": "identity", "动机": "motivation", "性格": "personality", "定位": "role", "触发条件": "when", "触发": "when",
          "条件": "when", "结果": "then", "奖励": "then", "目标": "then", "描述": "description", "说明": "description"}
NAMES = {"名称", "名字", "物品", "物品名称", "道具", "道具名称", "参数名", "参数名称", "参数", "数值名称", "属性", "项目"}


def xml(book, name):
    entry = book.getinfo(name)
    if entry.file_size > LIMIT:
        raise ValueError("文档内容过大，请按章节或工作表拆分导入。")
    return ET.fromstring(book.read(entry))


def word_rows(book):
    rows = []
    current = None
    section = None
    heading = ""
    lane = "main"
    for i, p in enumerate(xml(book, "word/document.xml").iterfind(".//{*}body//{*}p"), 1):
        chunks = []
        for child in p.iter():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "t":
                chunks.append(child.text or "")
            elif tag in ("br", "cr", "tab"):
                chunks.append("\n")
        text = "".join(chunks).strip()
        if not text:
            continue
        parts = [v.strip() for v in re.split(r"[；;\n]", text) if v.strip()]
        if not parts:
            continue
        section_name = CHAPTER.sub("", text).rstrip("：:").strip()
        if section_name in SECTIONS:
            heading = text
            section = SECTIONS[section_name]
            lane = LANES.get(section_name[:2], "main")
            current = None
            continue
        title = HEAD.match(parts[0])
        key = re.split(r"[:：]", parts[0], 1)[0].strip()
        if title or not current or key not in FIELDS:
            kind = ("character" if title[1] in ("角色", "人物") else "quest") if title else section
            name = title[2].strip() if title else parts[0]
            parts = parts[1:]
            if kind in ("character", "item"):
                entry = re.split(r"[：:]", name, maxsplit=1)
            elif kind == "quest":
                entry = re.split(r"\s*(?:——|—|\s-\s)\s*", name, maxsplit=1)
            else:
                entry = [name]
            current = {"kind": kind or "note", "name": entry[0].strip() if kind else entry[0].strip()[:40],
                       "fields": {}, "at": f"段落 {i}", "source": "", "section": heading}
            if len(entry) > 1:
                parts.insert(0, entry[1])
            if kind == "quest":
                current["fields"]["lane"] = LANES.get(title[1][:2], "main") if title and title[1] != "任务" else lane
            if kind == "character":
                role = entry[0].strip()
                if role not in CHARACTER_ROLES and len(entry) > 1:
                    role = re.split(r"[，,。；;\s]", entry[1].strip(), maxsplit=1)[0]
                if role in CHARACTER_ROLES:
                    current["fields"]["role"] = role
            rows.append(current)
        current["source"] = (current["source"] + "\n" + text).strip()
        for part in parts:
            pair = re.split(r"[:：]", part, 1)
            if len(pair) == 2 and pair[0].strip() in FIELDS:
                field = FIELDS[pair[0].strip()]
                if current["kind"] == "character" and pair[0].strip() == "目标":
                    field = "motivation"
                current["fields"][field] = pair[1].strip()
            else:
                current["fields"]["description"] = (current["fields"].get("description", "") + "\n" + part).strip()
    return rows


def excel_rows(book):
    workbook = xml(book, "xl/workbook.xml")
    links = {r.get("Id"): r.get("Target", "") for r in xml(book, "xl/_rels/workbook.xml.rels")
             if r.get("TargetMode") != "External"}
    strings = []
    if "xl/sharedStrings.xml" in book.namelist():
        strings = ["".join(t.text or "" for t in s.iterfind(".//{*}t")) for s in xml(book, "xl/sharedStrings.xml")]
    result = []
    for sheet in workbook.iterfind(".//{*}sheet"):
        rid = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), "")
        target = links.get(rid)
        if not target:
            continue
        path = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target))
        name = sheet.get("name", "")
        headers = {}
        name_col = ""
        for index, row in enumerate(xml(book, path).iterfind(".//{*}sheetData/{*}row"), 1):
            cells = {}
            for cell in row.iterfind("{*}c"):
                col = re.sub(r"\d+", "", cell.get("r", ""))
                value = cell.findtext("{*}v", "")
                if cell.get("t") == "s":
                    value = strings[int(value)]
                elif cell.get("t") == "inlineStr":
                    value = "".join(t.text or "" for t in cell.iterfind(".//{*}t"))
                elif cell.get("t") == "b":
                    value = "true" if value == "1" else "false"
                elif not value and cell.find("{*}f") is not None:
                    value = "=" + (cell.findtext("{*}f") or "")
                if value.strip():
                    cells[col] = value.strip()
            if not cells:
                continue
            if not headers:
                if len(cells) == 1 and not any(v in NAMES for v in cells.values()):
                    continue
                headers = cells
                name_col = next((k for k, v in cells.items() if v in NAMES), next(iter(cells)))
                continue
            if not cells.get(name_col):
                continue
            props = {headers.get(k, k): v for k, v in cells.items() if k != name_col}
            is_item_table = any(word in name or word in headers[name_col] for word in ("物品", "道具"))
            is_param_table = "参数" in name or "数值" in name or headers[name_col].startswith(("参数", "数值"))
            kind = "params" if is_param_table and not is_item_table else "item"
            result.append({"kind": kind, "name": cells[name_col], "fields": props,
                           "section": name, "cells": [[headers.get(k, k), v] for k, v in cells.items()],
                           "at": f"{name} · 第 {row.get('r', index)} 行",
                           "source": "　".join(f"{headers.get(k, k)}：{v}" for k, v in cells.items())})
    return result


def preview(filename: str, data: bytes):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as book:
            if sum(entry.file_size for entry in book.infolist()) > 64 * 1024 * 1024:
                raise ValueError("文档展开后过大，请拆分导入。")
            rows = word_rows(book) if filename.lower().endswith(".docx") else excel_rows(book)
    except (zipfile.BadZipFile, KeyError, IndexError, ET.ParseError, RuntimeError, OSError) as error:
        raise ValueError("无法读取 Office 文件，请使用有效的 .docx 或 .xlsx。") from error
    if not rows:
        raise ValueError("没有可预览的条目。请检查文档段落或工作表的表头和数据行。")
    if len(rows) > 400:
        raise ValueError("单次最多预览 400 条，请拆分文档。")
    return rows
