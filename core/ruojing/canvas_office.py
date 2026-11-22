"""Preview paragraphs and worksheet rows without writing to the project's canvas."""
import io
import posixpath
import re
import zipfile
from xml.etree import ElementTree as ET

LIMIT = 12 * 1024 * 1024
HEAD = re.compile(r"^(角色|人物|任务|主线(?:任务)?|支线(?:任务)?|隐藏(?:任务)?)[：:\s]+(.+)$")
FIELDS = {"身份": "identity", "动机": "motivation", "触发条件": "when", "触发": "when",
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
        title = HEAD.match(parts[0])
        if parts[0].rstrip("：:") in ("角色", "人物", "角色设定", "角色表", "任务", "剧情任务", "任务线"):
            section = "character" if "角" in parts[0] or "人物" in parts[0] else "quest"
            current = None
            continue
        key = re.split(r"[:：]", parts[0], 1)[0]
        if title or not current or key not in FIELDS:
            kind = ("character" if title[1] in ("角色", "人物") else "quest") if title else section
            # Untagged paragraphs stay available for manual classification in preview.
            current = {"kind": kind or "note", "name": title[2] if title else parts[0],
                       "fields": {}, "at": f"段落 {i}", "source": ""}
            if title and kind == "quest":
                current["fields"]["lane"] = {"支线": "side", "隐藏": "hidden"}.get(title[1][:2], "main")
            rows.append(current)
            parts = parts[1:]
        current["source"] = (current["source"] + "\n" + text).strip()
        for part in parts:
            pair = re.split(r"[:：]", part, 1)
            if len(pair) == 2 and pair[0].strip() in FIELDS:
                current["fields"][FIELDS[pair[0].strip()]] = pair[1].strip()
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
            kind = "params" if "参数" in name or "数值" in name or headers[name_col].startswith(("参数", "数值")) else "item"
            result.append({"kind": kind, "name": cells[name_col], "fields": props,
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
