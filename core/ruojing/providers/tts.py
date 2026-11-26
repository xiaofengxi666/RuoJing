"""Synchronous speech synthesis delivered as a complete, locally playable audio file."""
import asyncio
import base64
import io
import json
import uuid
import wave
from typing import Literal

import httpx
import msgpack
from pydantic import BaseModel, ConfigDict, Field

from ..http_sse import sse_payloads
from ..operations import OperationError, http_error_code

SpeechProvider = Literal["fishaudio", "minimax", "volcengine", "qwentts"]
NAMES = {"fishaudio": "Fish Audio", "minimax": "MiniMax", "volcengine": "火山引擎", "qwentts": "Qwen-TTS"}
AUDIO_LIMIT = 20 * 1024 * 1024


class SpeechInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=10000, description="要朗读的台词或旁白")
    provider: SpeechProvider | None = None


class SpeechError(OperationError):
    pass


def configured(provider, cfg):
    model = cfg.get("resource_id") if provider == "volcengine" else cfg.get("model")
    return bool(model and cfg.get("api_key") and cfg.get("base_url") and (cfg.get("voice") or provider == "fishaudio"))


def _request(provider, cfg, text):
    key, voice = cfg["api_key"], cfg["voice"]
    bearer = {"Authorization": f"Bearer {key}"}
    if provider == "fishaudio":
        return "/v1/tts", {**bearer, "model": cfg["model"], "Content-Type": "application/msgpack"}, {
            "text": text, "format": "mp3", **({"reference_id": voice} if voice else {})}
    if provider == "minimax":
        return "/v1/t2a_v2", bearer, {
            "model": cfg["model"], "text": text, "stream": False, "output_format": "hex",
            "voice_setting": {"voice_id": voice}, "audio_setting": {"format": "mp3"}}
    if provider == "volcengine":
        auth = {"X-Api-App-Id": cfg["app_id"], "X-Api-Access-Key": key} if cfg["app_id"] else {"X-Api-Key": key}
        return "/api/v3/tts/unidirectional/sse", {**auth, "X-Api-Resource-Id": cfg["resource_id"],
                "X-Api-Request-Id": uuid.uuid4().hex}, {
            "user": {"uid": "ruojing"}, "req_params": {"text": text, "speaker": voice,
                                                       "audio_params": {"format": "mp3", "sample_rate": 24000}}}
    return "/api/v1/services/aigc/multimodal-generation/generation", {**bearer, "X-DashScope-SSE": "enable"}, {
        "model": cfg["model"], "input": {"text": text, "voice": voice, "language_type": "Auto"}}


async def _read_bytes(response, limit):
    data = bytearray()
    async for chunk in response.aiter_bytes():
        data.extend(chunk)
        if len(data) > limit:
            raise SpeechError("语音响应超过大小限制，请分段生成")
    return bytes(data)


async def _stream_audio(provider, response):
    audio = bytearray()
    finished = False
    async for payload in sse_payloads(response):
        if payload == "[DONE]":
            break
        event = json.loads(payload)
        if provider == "volcengine":
            code = event["code"]
            if code not in (0, 20000000):
                raise SpeechError(f"火山引擎语音合成失败（服务码 {int(code)}），请检查资源 ID 和音色")
            data = event.get("data")
            finished = code == 20000000
        else:
            if event.get("code"):
                raise SpeechError("Qwen-TTS 拒绝了语音请求，请检查模型、音色和文本长度")
            output = event["output"]
            data = (output.get("audio") or {}).get("data")
            finished = output.get("finish_reason") == "stop"
        if data:
            audio.extend(base64.b64decode(data, validate=True))
        if len(audio) > AUDIO_LIMIT:
            raise SpeechError("语音超过 20 MB，请分段生成")
        if finished:
            break
    if not finished or not audio:
        raise SpeechError("语音流未完整返回，请检查服务商的生成记录")
    if provider == "qwentts":
        # DashScope streams raw 24 kHz, 16-bit mono PCM.
        if len(audio) % 2:
            raise SpeechError("Qwen-TTS 返回了不完整的 PCM 音频")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            wav.writeframes(audio)
        return buffer.getvalue(), ".wav"
    return bytes(audio), ".mp3"


async def synthesize(provider, cfg, text):
    if not configured(provider, cfg):
        raise SpeechError(f"请先在设置 → 语音生成中完成 {NAMES[provider]} 的连接和音色配置",
                          error_code="NOT_CONFIGURED")
    path, headers, body = _request(provider, cfg, text)
    payload = {"content": msgpack.packb(body, use_bin_type=True)} if provider == "fishaudio" else {"json": body}
    try:
        async with asyncio.timeout(120), httpx.AsyncClient(timeout=90) as client:
            async with client.stream("POST", cfg["base_url"].rstrip("/") + path, headers=headers, **payload) as response:
                if not response.is_success:
                    raise SpeechError(f"{NAMES[provider]} 请求失败（HTTP {response.status_code}），请检查鉴权、模型和音色",
                                      error_code=http_error_code(response.status_code))
                if provider in {"qwentts", "volcengine"}:
                    audio, suffix = await _stream_audio(provider, response)
                elif provider == "minimax":
                    result = json.loads(await _read_bytes(response, AUDIO_LIMIT * 2 + 65536))
                    code = result["base_resp"]["status_code"]
                    if code != 0:
                        raise SpeechError(f"MiniMax 语音合成失败（服务码 {int(code)}），请检查模型和音色")
                    audio, suffix = bytes.fromhex(result["data"]["audio"]), ".mp3"
                else:
                    audio, suffix = await _read_bytes(response, AUDIO_LIMIT), ".mp3"
    except (httpx.TimeoutException, TimeoutError):
        raise SpeechError(f"{NAMES[provider]} 语音生成超时，请检查服务商的生成记录", error_code="TIMEOUT", uncertain=True) from None
    except httpx.RequestError:
        raise SpeechError(f"无法连接 {NAMES[provider]} 语音服务，请检查网络与地址", error_code="CONNECTION_FAILED",
                          uncertain=True) from None
    except (ValueError, TypeError, KeyError, AttributeError):
        raise SpeechError(f"{NAMES[provider]} 语音响应格式无效，请核对模型和服务地址") from None
    if suffix == ".mp3" and not (audio.startswith(b"ID3") or (len(audio) >= 4 and audio[0] == 0xff and audio[1] & 0xe0 == 0xe0)):
        raise SpeechError(f"{NAMES[provider]} 未返回 MP3 音频")
    return audio, suffix
