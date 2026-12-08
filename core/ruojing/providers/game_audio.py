"""Music and sound effect generation through independent provider slots."""
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ..operations import OperationError, http_error_code

PROVIDERS = {"custom": "自定义 HTTP 音频接口", "elevenlabs": "ElevenLabs"}
ELEVENLABS_MODELS = {"music": "music_v1", "sfx": "eleven_text_to_sound_v2"}
FORMATS = {"audio/wav": ".wav", "audio/x-wav": ".wav", "audio/mpeg": ".mp3", "audio/ogg": ".ogg"}
MAX_BYTES = 12 * 1024 * 1024


class GameAudioInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["music", "sfx"]
    prompt: str = Field(min_length=3, max_length=800)
    seconds: float = Field(4, ge=.25, le=45)
    name: str = Field("", max_length=64)


class GameAudioError(OperationError):
    pass


def configured(config):
    if config.get("provider") == "elevenlabs":
        return bool(config.get("api_key"))
    return bool(config.get("base_url"))


def request_spec(config, inputs):
    if not configured(config):
        raise GameAudioError("音频生成服务尚未配置，请设置 API Key 或自定义接口地址", error_code="NOT_CONFIGURED")
    provider = config.get("provider", "custom")
    model = config.get("model", "")
    if provider == "elevenlabs":
        model = model or ELEVENLABS_MODELS[inputs.kind]
        base = "https://api.elevenlabs.io"
        if inputs.kind == "music":
            if inputs.seconds < 3:
                raise GameAudioError("ElevenLabs 背景音乐至少为 3 秒", error_code="INVALID_ARGUMENTS")
            url = base + "/v1/music"
            body = {"prompt": inputs.prompt, "music_length_ms": round(inputs.seconds * 1000),
                    "force_instrumental": True, "model_id": model}
        else:
            if not .5 <= inputs.seconds <= 30:
                raise GameAudioError("ElevenLabs 音效长度须为 0.5–30 秒", error_code="INVALID_ARGUMENTS")
            url = base + "/v1/sound-generation"
            body = {"text": inputs.prompt, "duration_seconds": inputs.seconds, "model_id": model}
        headers = {"xi-api-key": config["api_key"]}
        params = {"output_format": "mp3_44100_128"}
    else:
        url = config["base_url"]
        body = {"kind": inputs.kind, "prompt": inputs.prompt, "duration_seconds": inputs.seconds, "model": model}
        headers = {"Authorization": "Bearer " + config["api_key"]} if config.get("api_key") else {}
        params = None
    return url, body, headers, params, model


def _matches_audio(data, suffix):
    if suffix == ".wav":
        return len(data) >= 44 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    if suffix == ".ogg":
        return len(data) >= 28 and data.startswith(b"OggS\x00")
    offset = 0
    if data.startswith(b"ID3") and len(data) >= 10:
        if any(byte >= 128 for byte in data[6:10]):
            return False
        offset = 10 + sum(byte << shift for byte, shift in zip(data[6:10], (21, 14, 7, 0)))
        if data[5] & 16:
            offset += 10
    return (len(data) >= offset + 4 and data[offset] == 255 and data[offset + 1] & 224 == 224
            and data[offset + 1] & 6 != 0 and data[offset + 2] & 240 not in {0, 240}
            and data[offset + 2] & 12 != 12)


async def generate(url, body, headers, params):
    try:
        async with httpx.AsyncClient(timeout=110, follow_redirects=False) as http:
            async with http.stream("POST", url, headers=headers, json=body, params=params) as response:
                if response.status_code != 200:
                    raise GameAudioError(f"音频生成返回 HTTP {response.status_code}，可复用本地素材或 Web Audio",
                                         error_code=http_error_code(response.status_code),
                                         uncertain=response.status_code >= 500)
                content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                suffix = FORMATS.get(content_type)
                if not suffix:
                    raise GameAudioError("音频接口应返回 WAV、MP3 或 Ogg 二进制数据", uncertain=True)
                data = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    if len(data) + len(chunk) > MAX_BYTES:
                        raise GameAudioError("音频服务返回的文件超过 12 MiB", uncertain=True)
                    data.extend(chunk)
                if not _matches_audio(data, suffix):
                    raise GameAudioError("音频文件内容与响应格式不符", uncertain=True)
                request_id = response.headers.get("request-id") or response.headers.get("x-request-id")
                return bytes(data), suffix, request_id[:120] if request_id else None
    except httpx.TimeoutException:
        raise GameAudioError("音频生成超时，服务端可能已接受请求", error_code="TIMEOUT", uncertain=True) from None
    except httpx.RequestError as error:
        raise GameAudioError("音频服务连接失败，可复用本地素材或 Web Audio", error_code="CONNECTION_FAILED",
                             uncertain=not isinstance(error, httpx.ConnectError)) from None
