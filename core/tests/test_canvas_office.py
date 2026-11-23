from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from ruojing.canvas_office import preview


def test_chapter_scoped_character_and_quest_keep_source_locations():
    paragraphs = [
        "第二章 角色", "主角：十七岁，想找到父亲留下的星之航路。", "目标：找到父亲",
        "小衣：第二主角，用一部旧手机算出云里的风。",
        "第三章 支线任务", "序章：黄昏的来信 —— 主角收到父亲的旧信。",
        "任务：离开港口；触发：收到来信；结果：出海",
    ]
    data = BytesIO()
    with ZipFile(data, "w") as book:
        book.writestr("word/document.xml", "<document><body>" +
                      "".join(f"<p><r><t>{line}</t></r></p>" for line in paragraphs) +
                      "</body></document>")
    rows = preview("策划案.docx", data.getvalue())
    assert [(r["kind"], r["name"]) for r in rows] == [
        ("character", "主角"), ("character", "小衣"), ("quest", "序章：黄昏的来信"), ("quest", "离开港口")
    ]
    assert rows[0]["fields"] == {"role": "主角", "description": "十七岁，想找到父亲留下的星之航路。", "motivation": "找到父亲"}
    assert rows[0]["source"] == "\n".join(paragraphs[1:3])
    assert (rows[0]["at"], rows[0]["section"]) == ("段落 2", "第二章 角色")
    assert rows[1]["fields"]["role"] == "第二主角"
    assert rows[2]["fields"] == {"lane": "side", "description": "主角收到父亲的旧信。"}
    assert rows[3]["fields"] == {"lane": "side", "when": "收到来信", "then": "出海"}


def test_item_stat_sheet_is_an_item_and_preserves_table_cells():
    fixture = Path(__file__).parents[1] / "scripts/fixtures/harbor-items.xlsx"
    data = BytesIO()
    with ZipFile(fixture) as template, ZipFile(data, "w") as book:
        for info in template.infolist():
            content = template.read(info)
            if info.filename == "xl/workbook.xml":
                content = content.replace("道具表".encode(), "物品数值表".encode())
            book.writestr(info, content)
    rows = preview("物品数值表.xlsx", data.getvalue())
    assert rows[0]["kind"] == "item"
    assert rows[0]["section"] == "物品数值表"
    assert rows[0]["at"] == "物品数值表 · 第 2 行"
    assert rows[0]["cells"] == [["道具名称", "石块"], ["数量", "3"], ["售价", "8"]]
    assert rows[-1]["kind"] == "params"
