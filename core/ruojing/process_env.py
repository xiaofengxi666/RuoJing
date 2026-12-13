import os
import re
from contextvars import ContextVar


managed_proxy_env = ContextVar("ruojing_managed_proxy_env", default=None)


SENSITIVE_ENV = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|PRIVATE", re.IGNORECASE)
SENSITIVE_ENV_NAMES = {"SSH_AUTH_SOCK", "GPG_AGENT_INFO", "KRB5CCNAME"}


def sensitive_env_name(name: str) -> bool:
    return name.upper() in SENSITIVE_ENV_NAMES or bool(SENSITIVE_ENV.search(name))


def child_environment(overrides: dict | None = None) -> dict[str, str]:
    env = {name: value for name, value in os.environ.items() if not sensitive_env_name(name)}
    for name, value in (overrides or {}).items():
        key = name.upper() if os.name == "nt" else name
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value
    if proxy := managed_proxy_env.get():
        env.update(proxy)
    return env
