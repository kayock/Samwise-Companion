from __future__ import annotations

import asyncio
import io
import wave

import httpx
import pytest

from samwise_companion.jobs.engine import PayloadError
from samwise_companion.voice import VoiceService, normalize_base, validate_wav


def wav_bytes() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16_000)
        wav.writeframes(b"\0\0" * 160)
    return out.getvalue()


def test_normalize_base():
    assert normalize_base("http://10.0.0.45:8768") == "http://10.0.0.45:8768/v1"
    assert normalize_base("http://10.0.0.45:8768/v1/audio/speech") == "http://10.0.0.45:8768/v1"


def test_wav_validation_rejects_provider_garbage():
    with pytest.raises(RuntimeError, match="invalid WAV"):
        validate_wav(b"not audio")
    assert validate_wav(wav_bytes())["duration_seconds"] == 0.01


def test_discovery_unicode_synthesis_and_persistence(app):
    settings, db = app.state.companion.settings, app.state.companion.db
    seen = {}
    async def handler(request: httpx.Request):
        if request.url.path.endswith("/voices"):
            return httpx.Response(200, json={"data": [{"voice": "picard", "name": "Captain Picard"}]})
        if request.url.path.endswith("/audio/speech"):
            seen.update(__import__("json").loads(request.content))
            return httpx.Response(200, content=wav_bytes(), headers={"content-type": "audio/wav"})
        return httpx.Response(200, json={"data": []})
    async def scenario():
        service = VoiceService(settings, db, transport=httpx.MockTransport(handler))
        try:
            assert (await service.voices())[0]["voice"] == "picard"
            path, metadata = await service.synthesize("Hello 🌟", "picard")
            assert path.is_file() and metadata["bytes"] == len(wav_bytes())
            assert seen["input"] == "Hello 🌟" and seen["response_format"] == "wav"
        finally:
            await service.close()
    asyncio.run(scenario())


def test_playback_requires_explicit_global_enable(app):
    settings, db = app.state.companion.settings, app.state.companion.db
    service = VoiceService(settings, db, transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    with pytest.raises(PayloadError, match="speaker playback is disabled"):
        service.speech_spec().validate({"text": "hello", "play": True})
    asyncio.run(service.close())
