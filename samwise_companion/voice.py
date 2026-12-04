"""Kayock Voice client and native Windows WAV playback.

Remote synthesis and local playback are deliberately separate operations.  The
Kayock adapter does not advertise cancellation, so ``stop`` only interrupts the
local speaker operation.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import wave
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from samwise_companion.jobs.engine import JobContext, PayloadError, TaskSpec


def normalize_base(url: str) -> str:
    base = (url or "").strip().rstrip("/")
    for suffix in ("/audio/speech", "/voices", "/models"):
        if base.endswith(suffix):
            base = base[:-len(suffix)]
    if not base.endswith("/v1"):
        base += "/v1"
    return base


def validate_endpoint(url: str) -> str:
    base = normalize_base(url)
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Kayock Voice endpoint must be an http(s) URL without credentials")
    if parsed.query or parsed.fragment:
        raise ValueError("Kayock Voice endpoint must not contain a query or fragment")
    return base


def validate_wav(data: bytes) -> dict[str, Any]:
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise RuntimeError("voice provider returned invalid WAV audio")
    import io
    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            frames = wav.getnframes()
            rate = wav.getframerate()
            channels = wav.getnchannels()
            width = wav.getsampwidth()
    except (wave.Error, EOFError) as exc:
        raise RuntimeError(f"voice provider returned unreadable WAV audio: {exc}") from exc
    if not frames or not rate or channels not in (1, 2) or width not in (1, 2, 3, 4):
        raise RuntimeError("voice provider returned an empty or unsupported WAV file")
    return {"frames": frames, "sample_rate": rate, "channels": channels,
            "sample_width": width, "duration_seconds": round(frames / rate, 3)}


class VoiceService:
    def __init__(self, settings, db, *, transport=None):
        self.settings = settings
        self.db = db
        self.endpoint = validate_endpoint(settings.kayock_voice_url)
        self.audio_dir = settings.resolved_data_dir / "audio"
        self.audio_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.client = httpx.AsyncClient(base_url=self.endpoint,
                                        timeout=settings.kayock_voice_timeout_seconds,
                                        transport=transport)
        self._play_lock = asyncio.Lock()
        self._playing: str | None = None

    async def close(self):
        await self.stop_playback()
        await self.client.aclose()

    async def health(self) -> dict[str, Any]:
        try:
            response = await self.client.get("/models")
            response.raise_for_status()
            return {"healthy": True, "endpoint": self.endpoint, "status_code": response.status_code}
        except Exception as exc:
            return {"healthy": False, "endpoint": self.endpoint, "error": str(exc)[:300]}

    async def voices(self) -> list[dict[str, Any]]:
        last: Exception | None = None
        for path in ("/voices", "/models"):
            try:
                response = await self.client.get(path)
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                body = response.json()
                items = body.get("data", []) if isinstance(body, dict) else body
                result = []
                for item in items if isinstance(items, list) else []:
                    if isinstance(item, str):
                        result.append({"voice": item, "name": item})
                    elif isinstance(item, dict):
                        voice = item.get("voice") or item.get("voice_id") or item.get("id")
                        if voice:
                            result.append({**item, "voice": str(voice),
                                           "name": str(item.get("name") or voice)})
                return result
            except Exception as exc:
                last = exc
        raise RuntimeError(f"voice discovery failed: {last or 'no discovery endpoint'}")

    async def synthesize(self, text: str, voice: str) -> tuple[Path, dict[str, Any]]:
        response = await self.client.post("/audio/speech", json={
            "model": self.settings.kayock_voice_model,
            "voice": voice,
            "input": text,
            "response_format": "wav",
        })
        response.raise_for_status()
        audio = response.content
        metadata = validate_wav(audio)
        digest = hashlib.sha256(audio).hexdigest()
        path = self.audio_dir / f"speech-{digest[:24]}.wav"
        if not path.exists():
            path.write_bytes(audio)
        metadata.update({"sha256": digest, "bytes": len(audio), "filename": path.name})
        return path, metadata

    async def play(self, path: Path) -> dict[str, Any]:
        if os.name != "nt":
            raise RuntimeError("native speaker playback is available on Windows only")
        import winsound
        async with self._play_lock:
            self._playing = path.name
            try:
                await asyncio.to_thread(winsound.PlaySound, str(path),
                                        winsound.SND_FILENAME | winsound.SND_NODEFAULT)
            finally:
                self._playing = None
        return {"requested": True, "completed": True, "backend": "winsound.PlaySound",
                "human_confirmed_audible": False}

    async def stop_playback(self) -> dict[str, Any]:
        previous = self._playing
        if os.name == "nt":
            import winsound
            winsound.PlaySound(None, 0)
        self._playing = None
        return {"local_playback_stopped": bool(previous), "previous": previous,
                "remote_synthesis_cancelled": False,
                "note": "Kayock Voice does not expose synthesis cancellation"}

    def cleanup(self) -> int:
        import time
        cutoff = time.time() - self.settings.kayock_audio_retention_seconds
        removed = 0
        for path in self.audio_dir.glob("speech-*.wav"):
            if path.stat().st_mtime < cutoff and path.name != self._playing:
                path.unlink(missing_ok=True)
                removed += 1
        return removed

    def speech_spec(self) -> TaskSpec:
        def validate(payload: dict[str, Any]) -> dict[str, Any]:
            unknown = set(payload) - {"text", "voice", "play"}
            if unknown:
                raise PayloadError(f"unknown speech fields: {', '.join(sorted(unknown))}")
            text = payload.get("text")
            if not isinstance(text, str) or not text.strip():
                raise PayloadError("payload.text must be a non-empty string")
            if len(text) > self.settings.kayock_voice_max_chars:
                raise PayloadError(f"payload.text exceeds {self.settings.kayock_voice_max_chars} characters")
            voice = payload.get("voice", self.settings.kayock_voice_default_voice)
            if not isinstance(voice, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", voice):
                raise PayloadError("payload.voice is invalid")
            play = payload.get("play", False)
            if not isinstance(play, bool):
                raise PayloadError("payload.play must be a boolean")
            if play and not self.settings.kayock_auto_play_enabled:
                raise PayloadError("speaker playback is disabled; enable kayock_auto_play_enabled explicitly")
            return {"text": text, "voice": voice, "play": play}

        async def run(ctx: JobContext) -> dict[str, Any]:
            await ctx.checkpoint()
            path, audio = await self.synthesize(ctx.payload["text"], ctx.payload["voice"])
            result = {"voice": ctx.payload["voice"], "synthesis": "completed", "audio": audio,
                      "audio_url": f"/api/voice/audio/{path.name}",
                      "playback": {"requested": bool(ctx.payload["play"]), "completed": False,
                                   "human_confirmed_audible": False}}
            if ctx.payload["play"]:
                # Persist a pre-play marker.  If the process dies after audio starts,
                # restart recovery will not produce an unexpected duplicate sound.
                marker = f"voice-playback-started:{path.name}"
                seen = self.db.query_one("SELECT id FROM job_events WHERE job_id=? AND detail=?",
                                         (ctx.job_id, marker))
                if seen is None:
                    with self.db.transaction():
                        self.db.execute("INSERT INTO job_events(job_id, event, detail, created_at) VALUES(?,?,?,?)",
                                        (ctx.job_id, "playback", marker, __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()))
                    result["playback"] = await self.play(path)
                else:
                    result["playback"] = {"requested": True, "completed": False,
                                          "suppressed_on_recovery": True,
                                          "human_confirmed_audible": False}
            self.cleanup()
            return result

        return TaskSpec(kind="speech", title="Kayock speech",
                        description="Generate WAV speech and optionally play it through Windows speakers.",
                        default_timeout_seconds=self.settings.kayock_voice_timeout_seconds + 120,
                        validate_fn=validate, run_fn=run)

    def stop_spec(self) -> TaskSpec:
        def validate(payload):
            if payload:
                raise PayloadError("speech_stop payload must be empty")
            return {}
        async def run(ctx):
            await ctx.checkpoint()
            return await self.stop_playback()
        return TaskSpec(kind="speech_stop", title="Stop local speech playback",
                        description="Stops Windows playback only; remote synthesis is not cancelled.",
                        default_timeout_seconds=10, validate_fn=validate, run_fn=run)
