"""DeepSeek native TTS provider (``tts.provider: deepseek``).

``POST https://api.deepseek.com/v1/tools/tts`` — same DEEPSEEK_API_KEY as
the chat models. Two voices: ``stella`` (海星, female, default) and ``tide``
(暗潮, male). Languages auto-detected from text (zh/yue/en/ja/ko/ms/ar/id/
th/vi). No speed control, no streaming-interrupt. The endpoint streams audio
back as it synthesizes; format is ``wav`` (default) or raw 24 kHz 16-bit
mono ``pcm``. Billed per 10k chars (hanzi counts 2).

DeepSeek only emits WAV/PCM, so non-WAV targets (mp3 / ogg voice bubbles)
go through ffmpeg, mirroring the Gemini/NeuTTS built-in paths.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent.tts_provider import TTSProvider
from hermes_cli._subprocess_compat import windows_hide_flags

logger = logging.getLogger(__name__)

TTS_URL = "https://api.deepseek.com/v1/tools/tts"
_TTS_TIMEOUT = 120

VOICES = (
    {"id": "stella", "display": "海星 Stella — 女声（默认）", "gender": "female"},
    {"id": "tide", "display": "暗潮 Tide — 男声", "gender": "male"},
)

# Billed-character cap per request (API docs). The dispatcher truncates
# before calling us when configured via tts.deepseek.max_text_length.
MAX_TEXT_LENGTH = 10000


def _load_api_key() -> str:
    try:
        from hermes_cli.config import get_env_value

        return (get_env_value("DEEPSEEK_API_KEY") or "").strip()
    except Exception:
        return os.environ.get("DEEPSEEK_API_KEY", "").strip()


class DeepseekTTSProvider(TTSProvider):
    @property
    def name(self) -> str:
        return "deepseek"

    @property
    def display_name(self) -> str:
        return "DeepSeek"

    def is_available(self) -> bool:
        return bool(_load_api_key())

    def list_voices(self) -> List[Dict[str, Any]]:
        return [dict(v) for v in VOICES]

    def get_setup_schema(self) -> Dict[str, Any]:
        return {
            "name": self.display_name,
            "badge": "paid",
            "tag": "DeepSeek 原生语音（stella/tide 双音色，复用对话 key）",
            "env_vars": [
                {
                    "key": "DEEPSEEK_API_KEY",
                    "prompt": "DeepSeek API key",
                    "url": "https://platform.deepseek.com/",
                }
            ],
        }

    @property
    def voice_compatible(self) -> bool:
        # WAV → ffmpeg → Opus works fine for voice-bubble delivery.
        return True

    def synthesize(
        self,
        text: str,
        output_path: str,
        *,
        voice: Optional[str] = None,
        model: Optional[str] = None,
        speed: Optional[float] = None,
        format: str = "mp3",
        **extra: Any,
    ) -> str:
        import requests

        api_key = _load_api_key()
        if not api_key:
            raise ValueError(
                "DEEPSEEK_API_KEY not set. Get one at https://platform.deepseek.com/"
            )
        voice_id = (voice or "stella").strip() or "stella"
        if voice_id not in {v["id"] for v in VOICES}:
            raise ValueError(
                f"Unknown DeepSeek voice {voice_id!r} — available: "
                + ", ".join(v["id"] for v in VOICES)
            )

        response = requests.post(
            TTS_URL,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={"text": text, "voice_id": voice_id, "format": "wav"},
            timeout=_TTS_TIMEOUT,
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"DeepSeek TTS HTTP {response.status_code}: {response.text[:300]}"
            )
        if not response.content:
            raise RuntimeError("DeepSeek TTS returned empty audio")

        target = Path(output_path)
        if target.suffix.lower() == ".wav":
            target.write_bytes(response.content)
            return str(target)

        # DeepSeek only emits WAV/PCM — convert via ffmpeg for mp3/ogg.
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            # Keep the audio usable: write the WAV bytes to a .wav sibling.
            wav_path = str(target.with_suffix(".wav"))
            Path(wav_path).write_bytes(response.content)
            logger.warning(
                "ffmpeg not found; DeepSeek TTS wrote WAV to %s instead of %s",
                wav_path, output_path,
            )
            return wav_path

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp.write(response.content)
            wav_tmp = tmp.name
        try:
            cmd = [ffmpeg, "-i", wav_tmp, "-y", "-loglevel", "error"]
            if target.suffix.lower() == ".ogg":
                # Voice bubbles require Opus specifically (ffmpeg's default
                # for .ogg is Vorbis).
                cmd += ["-acodec", "libopus", "-ac", "1", "-b:a", "64k", "-vbr", "off"]
            cmd.append(str(target))
            proc = subprocess.run(
                cmd, capture_output=True, timeout=60, stdin=subprocess.DEVNULL,
                creationflags=windows_hide_flags(),
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    "ffmpeg conversion failed: "
                    + proc.stderr.decode("utf-8", errors="ignore")[:300]
                )
        finally:
            try:
                os.remove(wav_tmp)
            except OSError:
                pass
        return str(target)
