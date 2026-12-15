"""Standalone components for the game catalog, canvas and exported Web pages."""
import base64
import json
from pathlib import Path

_ROOT = Path(__file__).parent


def _read(name: str) -> str:
    return (_ROOT / name).read_text(encoding="utf-8").strip()


def _styles(key: str, art: list[str], shared: str, panel: str = "rjh-panel") -> list[dict[str, str]]:
    """Keep the editable CSS readable and each embedded art sheet below the text file limit."""
    sheets = [{"path": key + ".css", "content": shared + "\n\n" + _read(key + ".css")}]
    css = ""
    for filename in art:
        path = _ROOT / "art" / filename
        media = {".svg": "svg+xml", ".webp": "webp"}[path.suffix]
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        rule = f'.{panel}[data-kit="{key}"] {{ --art-{path.stem}: url("data:image/{media};base64,{data}"); }}'
        if css and len(css) + len(rule) >= 160_000:
            sheets.append({"path": f"{key}-art-{len(sheets)}.css", "content": css})
            css = ""
        css = f"{css}\n{rule}" if css else rule
    if css:
        sheets.append({"path": f"{key}-art-{len(sheets)}.css", "content": css})
    return sheets


def harbor_components():
    shared_js, shared_css = _read("panel.js"), _read("panel.css")
    for item in json.loads(_read("catalog.json")):
        key = item["id"]
        preview = item["preview"]
        sheets = _styles(key, item.pop("art", []), shared_css)
        # Use the same defaults when mounted directly, on the canvas, or in a page.
        defaults = {p["key"]: p.get("default") for p in preview["params"]}
        script = (f"const kit = {json.dumps(key)};\nconst defaults = {json.dumps(defaults, ensure_ascii=False, indent=2)};"
                  f"\n\n{shared_js}\n\n{_read(key + '.js')}")
        yield {
            "version": "1.1.0", **item, "engines": ["web"], "license": "Apache-2.0",
            "tags": ["灯港", *item["tags"]], "canvas_summary": item["description"],
            "interfaces": [f"{preview['mount']}(root, options)", *item["interfaces"], "update(patch) / destroy()"],
            "preview": {**preview, "entry": key + ".js", "stylesheets": [s["path"] for s in sheets], "fit": "stretch"},
            "files": [{"path": key + ".js", "content": script}, *sheets],
        }
