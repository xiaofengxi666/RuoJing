"""Package the built-in Tideline game's drawing and simulation code for offline use."""
import json
import re

from . import _ROOT, _read, _styles

_GAME = _ROOT.parent / "game_starters" / "tpl_00000000ad01" / "game"
_PORTRAITS = ("rules", "paint", "icons", "faces")
_BOARD = (*_PORTRAITS, "actors", "harbor", "scene", "signatures", "recon", "view")


def _inline_modules(names):
    """The catalog sandbox accepts one inline ES module. Keep each source's private names local.

    Only the listed built-in files are combined, in dependency order. They use single-line
    named imports and named declarations. No project source is read or evaluated here.
    """
    exposed = {}
    for name in names:
        source = (_GAME / "src" / f"{name}.js").read_text(encoding="utf-8")
        lines = []
        exports = []
        for line in source.splitlines():
            if line.startswith("import "):
                match = re.fullmatch(r"import \{ (.+) \} from '\./(\w+)\.js'", line)
                if not match or not set(match[1].split(", ")) <= exposed.get(match[2], set()):
                    raise ValueError(f"Unsupported Tideline import in {name}.js: {line}")
                continue
            if line.startswith("export "):
                match = re.match(r"export (?:const|(?:async )?function) (\w+)", line)
                if not match or any(match[1] in symbols for symbols in exposed.values()):
                    raise ValueError(f"Unsupported Tideline export in {name}.js: {line}")
                exports.append(match[1])
                line = line.removeprefix("export ")
            lines.append(line)
        exposed[name] = set(exports)
        fields = "{ " + ", ".join(exports) + " }"
        yield f"// src/{name}.js\nconst {fields} = (() => {{\n" + "\n".join(lines) + f"\nreturn {fields}\n}})();"


def tideline_components():
    tuning = json.loads((_GAME / "tuning.json").read_text(encoding="utf-8"))["parameters"]
    for item in json.loads(_read("tideline.json")):
        key, preview = item["id"], item["preview"]
        board = key != "tideline-crew"
        modules = _BOARD if board else _PORTRAITS
        if key == "tideline-battle":
            modules = (*modules, "drills")
        for p in tuning:
            if key == "tideline-battle" or (key == "tideline-intel" and p["id"] == "pressure"):
                preview["params"].append(dict(key=p["id"], label=p["name"] + "（" + p["unit"] + "）",
                                              kind="number", min=p["min"], max=p["max"], default=p["value"]))
        defaults = {p["key"]: p["default"] for p in preview["params"]}
        parts = [f"const defaults = {json.dumps(defaults, ensure_ascii=False)};", *_inline_modules(modules),
                 _read("tideline.js")]
        art = []
        if board:
            parts.append(_read("tideline-map.js"))
            art = ["tideline-lagoon.webp", "tideline-pier.webp"]
        parts.append(_read(key + ".js"))
        sheets = _styles(key, art, _read("tideline.css"), panel="rjt-panel")
        yield {
            **item, "version": "1.1.0", "engines": ["web"], "license": "Apache-2.0",
            "tags": ["潮痕防线", "塔防", *item["tags"]], "canvas_summary": item["description"],
            "interfaces": [f"{preview['mount']}(root, options)", *item["interfaces"], "update(patch) / destroy()"],
            "preview": {**preview, "entry": key + ".js", "stylesheets": [s["path"] for s in sheets], "fit": "stretch"},
            "files": [{"path": key + ".js", "content": "\n\n".join(parts)}, *sheets],
        }
