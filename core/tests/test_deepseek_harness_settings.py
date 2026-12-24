import pytest

from ruojing.config import Settings


def test_deepseek_harness_settings_validate_and_keep_api_key_masked(tmp_path):
    path = tmp_path / "settings.json"
    settings = Settings(path)

    saved = settings.update({"agent": {
        "deepseek_harness_provider": "deepseek-official",
        "deepseek_harness_model": "deepseek-v4-flash",
        "deepseek_harness_profile": "sdk-custom",
        "deepseek_harness_base_url": "https://api.deepseek.com/",
        "deepseek_harness_api_key": "sk-local-harness-secret",
        "deepseek_harness_dsh_home": "D:\\Users\\player\\.dsh",
    }})

    assert saved["agent"]["deepseek_harness_api_key"] == "***"
    assert settings.get("agent.deepseek_harness_api_key") == "sk-local-harness-secret"
    assert settings.get("agent.deepseek_harness_base_url") == "https://api.deepseek.com"
    assert settings.get("agent.deepseek_harness_profile") == "sdk-custom"
    assert settings.get("agent.deepseek_harness_dsh_home") == "D:\\Users\\player\\.dsh"
    assert Settings(path).get("agent.deepseek_harness_api_key") == "sk-local-harness-secret"
    assert settings.redact("request failed: sk-local-harness-secret") == "request failed: [REDACTED]"


@pytest.mark.parametrize("patch, message", [
    ({"deepseek_harness_provider": "Invalid/Provider"}, "Provider"),
    ({"deepseek_harness_profile": "../profile"}, "Profile"),
    ({"deepseek_harness_base_url": "https://user:pass@example.test/v1"}, "Base URL"),
    ({"deepseek_harness_api_key": "key with spaces"}, "API Key"),
])
def test_deepseek_harness_settings_reject_invalid_values(tmp_path, patch, message):
    settings = Settings(tmp_path / "settings.json")

    with pytest.raises(ValueError, match=message):
        settings.update({"agent": patch})


def test_deepseek_harness_reasoning_effort_validates(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    settings.update({"agent": {"deepseek_harness_reasoning_effort": " high "}})
    assert settings.get("agent.deepseek_harness_reasoning_effort") == "high"
    with pytest.raises(ValueError, match="推理强度"):
        settings.update({"agent": {"deepseek_harness_reasoning_effort": "High Effort"}})
