"""Request-local aliases for replay; never discard source content or revision hashes.

Only explicit environment bindings, transport call IDs and runtime-generated IDs
seen in tool results are variable. Aliases are local to a request, so concurrent
sessions cannot affect each other's numbering. Responses use the same aliases
and are expanded against the replay request before any tool is dispatched.
"""
import json
import re

PREFIX = "<ruojing-cassette:"
TOKEN = re.compile(r"<ruojing-cassette:[a-zA-Z0-9_.:-]+>")
RUNTIME_ID = re.compile(r"(?<![\w-])(?:prj|run|asset|ast|pt|out|kn|note|vi|vr)_(?:[a-f0-9]{32}|[a-f0-9]{12})(?![\w-])")
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})")
TIME_FIELDS = {"created_at", "updated_at", "timestamp", "ts"}
JSON_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')


def _walk(value, transform):
    if isinstance(value, str):
        return transform(value)
    if isinstance(value, list):
        return [_walk(item, transform) for item in value]
    if isinstance(value, dict):
        return {key: _walk(item, transform) for key, item in value.items()}
    return value


def _json_value(text):
    try:
        value = json.loads(text)
        return value if isinstance(value, (dict, list)) else None
    except (TypeError, ValueError):
        return None


class RequestNormalizer:
    def __init__(self, messages, bindings=()):
        self.aliases = {}
        self.values = {}
        self.counts = {}
        self.metadata_aliases = set()
        for name, value in sorted(dict(bindings).items()):
            self._add(str(value), f"binding:{name}")
        # Only protocol fields and tool results introduce aliases. A random ID or
        # a date in the user's instructions/source files remains part of the key.
        for message in messages:
            for call in message.get("tool_calls") or []:
                if isinstance(call.get("id"), str):
                    self._numbered(call["id"], "call")
            if message.get("role") == "tool":
                if isinstance(message.get("tool_call_id"), str):
                    self._numbered(message["tool_call_id"], "call")
                content = message.get("content")
                structured = _json_value(content)
                if structured is not None:
                    self._discover(structured)
        # Match once, longest first. Replacement text must not be replaced again.
        variants = dict(self.aliases)
        for value, alias in self.aliases.items():
            if "\\" in value or "/" in value:
                for path in {value.replace("\\", "/"), value.replace("/", "\\")}:
                    variants.setdefault(path, alias)
                    variants.setdefault(json.dumps(path, ensure_ascii=False)[1:-1], alias)
        self.variants = variants
        def pattern(values):
            return re.compile("|".join(r"(?<![\w-])" + re.escape(value) + r"(?![\w-])"
                                      for value in sorted(values, key=len, reverse=True))) if values else None
        self.pattern = pattern(variants)
        self.request_pattern = pattern({value: alias for value, alias in variants.items() if alias not in self.metadata_aliases})

    def _add(self, value, name):
        if not value or value in self.aliases:
            return
        alias = f"{PREFIX}{name}>"
        self.aliases[value] = alias
        self.values[alias] = value

    def _numbered(self, value, kind):
        if value in self.aliases:
            return
        index = self.counts.get(kind, 0)
        self.counts[kind] = index + 1
        self._add(value, f"{kind}:{index}")

    def _discover(self, value):
        if isinstance(value, dict):
            for key in sorted(value):
                item = value[key]
                if key in {"id", "project_id", "run_id", "asset_id", "evidence_id", "reference", "review_id", "visual_issue_id", "issue_id"} and isinstance(item, str):
                    if RUNTIME_ID.fullmatch(item):
                        self._numbered(item, item.split("_", 1)[0])
                # Only top-level result metadata is ignored; dates or elapsed
                # times inside game state, source content and checks are evidence.
                if key in TIME_FIELDS and isinstance(item, str) and TIMESTAMP.fullmatch(item):
                    self._numbered(item, key)
                    self.metadata_aliases.add(self.aliases[item])
            # Asset/evidence lists are common tool results. Do not recursively
            # treat arbitrary nested game state as runtime metadata.
            if isinstance(value.get("id"), str) and re.fullmatch(r"vr_[a-f0-9]{32}", value["id"]):
                # Only the known visual-review envelope introduces nested issue IDs.
                self._discover(value.get("issues", []))
            if isinstance(value.get("id"), str) and re.fullmatch(r"vi_[a-f0-9]{32}", value["id"]):
                self._discover(value.get("resolution", {}))
        elif isinstance(value, list):
            for item in value:
                self._discover(item)

    def encode(self, value, *, metadata=True):
        pattern = self.pattern if metadata else self.request_pattern
        def substitute(text):
            if PREFIX in text:
                raise ValueError("请求或响应包含 cassette 保留标记")
            return pattern.sub(lambda match: self.variants[match[0]], text) if pattern else text
        return _walk(value, substitute)

    def _metadata(self, value):
        if isinstance(value, dict):
            return {key: self.aliases.get(item, item) if key in TIME_FIELDS and isinstance(item, str) else item
                    for key, item in value.items()}
        if isinstance(value, list):
            return [self._metadata(item) for item in value]
        return value

    def decode(self, value):
        def substitute(text):
            def expand(match):
                if match[0] not in self.values:
                    raise ValueError("响应引用了当前请求中不存在的运行标识")
                return self.values[match[0]]
            return TOKEN.sub(expand, text)
        return _walk(value, substitute)

    def response(self, value, *, decode=False):
        transform = self.decode if decode else self.encode

        def json_text(text):
            # Preserve provider formatting byte-for-byte unless an alias actually
            # changes a string. Reserializing all JSON would alter assistant
            # history on the next request, and also streaming callback arguments.
            if _json_value(text) is None:
                return transform(text)
            def replace(match):
                original = json.loads(match[0])
                changed = transform(original)
                return match[0] if original == changed else json.dumps(changed, ensure_ascii=False)
            return JSON_STRING.sub(replace, text)

        result = dict(value)
        calls = []
        for original in result.pop("tool_calls", []):
            call = dict(original)
            arguments = call.pop("arguments", "{}")
            call = transform(call)
            call["arguments"] = json_text(arguments)
            calls.append(call)
        content = result.pop("content", "")
        content = json_text(content)
        return {**transform(result), "content": content, "tool_calls": calls}

    def request(self, messages, tools, options, default_model):
        normalized = []
        for original in messages:
            message = dict(original)
            # JSON object property order/spacing is not a semantic change. Only
            # decode protocol JSON, never parse user prompts or write_file content.
            if message.get("role") == "tool" and (value := _json_value(message.get("content"))) is not None:
                message["content"] = value
            if message.get("tool_calls"):
                message["tool_calls"] = []
                for original_call in original["tool_calls"]:
                    call = {**original_call, "function": dict(original_call.get("function") or {})}
                    if (value := _json_value(call["function"].get("arguments"))) is not None:
                        call["function"]["arguments"] = value
                    message["tool_calls"].append(call)
            normalized.append(message)
        options = {key: value for key, value in options.items() if not key.startswith("on_")}
        model = options.pop("model", None) or default_model
        normalized = self.encode(normalized, metadata=False)
        for message in normalized:
            if message.get("role") == "tool":
                message["content"] = self._metadata(message.get("content"))
        return {"messages": normalized, "tools": tools or [], "options": options, "model": model}
