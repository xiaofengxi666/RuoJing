"""Export FastAPI OpenAPI schema to TypeScript definitions (web/src/api-types.ts)."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core"))

from ruojing.app import app  # noqa: E402


def _ts_type(schema: dict, indent: int = 0) -> str:
    if not isinstance(schema, dict):
        return "unknown"
    if "$ref" in schema:
        return schema["$ref"].split("/")[-1]
    if "enum" in schema:
        return " | ".join(json.dumps(v, ensure_ascii=False) for v in schema["enum"])
    if "const" in schema:
        return json.dumps(schema["const"], ensure_ascii=False)
    for comb, sep in (("anyOf", " | "), ("oneOf", " | "), ("allOf", " & ")):
        if comb in schema:
            parts = []
            for item in schema[comb]:
                t = _ts_type(item, indent)
                if t not in parts:
                    parts.append(t)
            return sep.join(parts) if parts else "unknown"
    stype = schema.get("type")
    if isinstance(stype, list):
        return " | ".join(_ts_type({"type": t}, indent) for t in stype)
    if stype == "string":
        return "string"
    if stype in ("integer", "number"):
        return "number"
    if stype == "boolean":
        return "boolean"
    if stype == "null":
        return "null"
    if stype == "array":
        item_type = _ts_type(schema.get("items", {}), indent)
        if "|" in item_type or "&" in item_type:
            return f"({item_type})[]"
        return f"{item_type}[]"
    if stype == "object" or "properties" in schema or "additionalProperties" in schema:
        props = schema.get("properties")
        required = set(schema.get("required") or ())
        if props:
            pad = "  " * (indent + 1)
            lines = ["{"]
            for name, prop_schema in props.items():
                opt = "" if name in required else "?"
                key = name if name.isidentifier() else json.dumps(name, ensure_ascii=False)
                lines.append(f"{pad}{key}{opt}: {_ts_type(prop_schema, indent + 1)}")
            lines.append("  " * indent + "}")
            return "\n".join(lines)
        add_props = schema.get("additionalProperties")
        if isinstance(add_props, dict):
            return f"Record<string, {_ts_type(add_props, indent)}>"
        return "Record<string, unknown>"
    return "unknown"


def generate_typescript(openapi: dict) -> str:
    lines = [
        "// Auto-generated from FastAPI OpenAPI schema by core/scripts/export_openapi_types.py.",
        "// Do not edit by hand; run `npm run generate:types` in web/ or `python core/scripts/export_openapi_types.py`.",
        "",
    ]
    schemas = openapi.get("components", {}).get("schemas", {})
    for name in sorted(schemas):
        body = _ts_type(schemas[name], 0)
        lines.append(f"export type {name} = {body}")
        lines.append("")

    lines.append("export interface ApiEndpoints {")
    paths = openapi.get("paths", {})
    for path in sorted(paths):
        methods = paths[path]
        if not isinstance(methods, dict):
            continue
        lines.append(f"  {json.dumps(path)}: {{")
        for method in sorted(methods):
            op = methods[method]
            if not isinstance(op, dict):
                continue
            req_type = "never"
            req_content = op.get("requestBody", {}).get("content", {})
            if "application/json" in req_content:
                req_type = _ts_type(req_content["application/json"].get("schema", {}), 2)
            resp_type = "unknown"
            responses = op.get("responses", {})
            ok_resp = responses.get("200") or responses.get("201") or {}
            resp_content = ok_resp.get("content", {})
            if "application/json" in resp_content:
                resp_type = _ts_type(resp_content["application/json"].get("schema", {}), 2)
            lines.append(f"    {method.upper()}: {{ request: {req_type}; response: {resp_type} }}")
        lines.append("  }")
    lines.append("}")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    target = ROOT / "web" / "src" / "api-types.ts"
    spec = app.openapi()
    content = generate_typescript(spec)
    target.write_text(content, encoding="utf-8")
    print(f"Wrote {target} ({len(spec.get('components', {}).get('schemas', {}))} schemas, {len(spec.get('paths', {}))} paths)")


if __name__ == "__main__":
    main()
