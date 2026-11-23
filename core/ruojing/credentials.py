import json
import re

from .process_env import sensitive_env_name


REDACTED = "[REDACTED]"


def settings_secrets(data, names):
    for key, value in data.items():
        if key in names and isinstance(value, str) and value:
            yield value
        elif isinstance(value, dict):
            yield from settings_secrets(value, names)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    yield from settings_secrets(item, names)


def library_secrets(data):
    for source in data.get("knowledge_sources", []):
        yield from (source.get("token"), source.get("app_secret"))
    for server in data.get("mcps", []):
        for name, value in server.get("env", {}).items():
            if sensitive_env_name(name):
                yield value
        for name, value in server.get("headers", {}).items():
            if sensitive_env_name(name) or name.lower() in {"authorization", "proxy-authorization", "cookie"}:
                yield value
                if value.lower().startswith(("bearer ", "basic ")):
                    yield value.split(" ", 1)[1].strip()


class SecretFilter:
    def __init__(self, values):
        literals = set()
        for value in values:
            if value:
                literals.update((value, json.dumps(value, ensure_ascii=False)[1:-1], json.dumps(value)[1:-1]))
        patterns = [re.escape(value) if len(value) >= 8 else rf"(?<!\w){re.escape(value)}(?!\w)"
                    for value in sorted(literals, key=len, reverse=True)]
        self.pattern = re.compile("|".join(patterns)) if patterns else None

    def __call__(self, text):
        return self.pattern.sub(REDACTED, text) if self.pattern else text


def redact_strings(value, clean):
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        return {key: redact_strings(item, clean) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_strings(item, clean) for item in value]
    return value
