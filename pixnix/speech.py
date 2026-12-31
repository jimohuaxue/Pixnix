"""Run eSpeak in a short-lived process so its callbacks never race ASGI workers."""

import ctypes as ct
import io
import re
import subprocess
import sys
import wave


def synthesize(e, text, ipa=False):
    rate = e.espeak_Initialize(2, 0, b".", 0)
    if rate <= 0:
        raise RuntimeError("eSpeak unavailable")
    voice = b"cmn" if re.search("[一-鿿]", text) else b"en-us"
    if e.espeak_SetVoiceByName(voice) != 0:
        raise RuntimeError("missing voice")
    if ipa:
        phonemes = e.espeak_TextToPhonemes
        phonemes.argtypes = [ct.POINTER(ct.c_char_p), ct.c_int, ct.c_int]
        phonemes.restype = ct.c_char_p
        buf = text.encode("utf-8")
        cursor = ct.c_char_p(buf)
        return phonemes(ct.byref(cursor), 1, 2) or b""
    e.espeak_SetParameter(1, 145, 0)
    samples = bytearray()

    @ct.CFUNCTYPE(ct.c_int, ct.c_void_p, ct.c_int, ct.c_void_p)
    def render(data, length, events):
        if data and length:
            samples.extend(ct.string_at(data, length * 2))
        return 0

    e.espeak_SetSynthCallback(render)
    buf = text.encode("utf-8")
    e.espeak_Synth(buf, ct.c_size_t(len(buf) + 1), 0, 1, 0, 1, None, None)
    e.espeak_Synchronize()
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", ""))
        f.writeframes(samples)
    return out.getvalue()


if __name__ == "__main__":
    from contextlib import chdir
    from pathlib import Path

    import espeakng_loader as loader

    text = sys.stdin.buffer.read().decode()
    engine = loader.load_library()
    # eSpeak can truncate deep absolute paths. Only change the speech child's cwd.
    with chdir(Path(loader.get_data_path()).parent):
        sys.stdout.buffer.write(synthesize(engine, text, "--ipa" in sys.argv))


def routes(app, shelf):
    from fastapi import HTTPException, Response

    def run(text, *options):
        try:
            return subprocess.run(
                [sys.executable, '-B', __file__, *options],
                input=text.encode(),
                capture_output=True,
                check=True,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                timeout=12,
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(503, "语音引擎不可用") from exc

    @app.post("/api/phonetics")
    def phonetics(data: dict):
        text = str(data.get("text", "")).strip()
        if not re.fullmatch(r"[a-zA-Z][a-zA-Z’' ‑–-]{0,63}", text):
            raise ValueError("请选择英文单词或短语")
        return {"ipa": run(text, "--ipa").decode().strip()}

    @app.post("/api/speak")
    def speak(data: dict):
        text = str(data.get("text", "")).strip()
        if not 0 < len(text) <= 600:
            raise ValueError("请选择 1–600 个字符朗读")
        wav = run(text)
        if len(wav) < 100:
            raise ValueError("无法合成这段文字")
        return Response(wav, media_type="audio/wav")
