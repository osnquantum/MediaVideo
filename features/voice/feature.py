"""Text to speech. Every spoken line is kept, so the same line is never made (or paid for) twice."""
import asyncio
import hashlib
import json
import os
import time
import urllib.error
import urllib.request

from mediavideo.text import strip_tags
from mediavideo.util import data_dir, probe

VOICES = ["ne-NP-HemkalaNeural", "ne-NP-SagarNeural"]


def register(api):
    def cache(prefix, *parts):
        h = hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:20]
        folder = data_dir() / "voices"
        folder.mkdir(exist_ok=True)
        return folder / f"{prefix}_{h}.mp3"

    def elevenlabs(text, s):
        key = str(s["key"] or "").strip()
        if not key:
            raise RuntimeError("Add your ElevenLabs API key in the Voice settings first.")
        vid, model = str(s["voice_id"]).strip(), str(s["model"]).strip() or "eleven_v3"
        if not vid.isalnum():
            raise RuntimeError("The ElevenLabs voice ID is not correct.")
        spoken = " ".join(text.replace("/", " ").replace("*", "").split())
        if not model.startswith(("eleven_v3", "eleven_v4")):
            spoken = strip_tags(spoken)
        out = cache("el", vid, model, s["stability"], spoken)
        if out.exists() and out.stat().st_size > 1000:
            return out
        body = json.dumps({"text": spoken, "model_id": model, "voice_settings": {"stability": float(s["stability"]), "similarity_boost": 0.8}}).encode()
        req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}?output_format=mp3_44100_128", data=body, method="POST",
                                     headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            why = {401: "the API key is wrong or not allowed", 402: "your plan or credits do not cover this voice", 404: "the voice ID was not found",
                   422: "the text or settings were not accepted", 429: "too many requests, wait a little"}.get(e.code, f"error {e.code}")
            raise RuntimeError(f"ElevenLabs: {why}.")
        except OSError as e:
            raise RuntimeError(f"ElevenLabs could not be reached ({getattr(e, 'reason', e)}).")
        if len(data) < 1000:
            raise RuntimeError("ElevenLabs sent an empty sound.")
        tmp = out.with_suffix(f".{os.getpid()}.part")
        tmp.write_bytes(data)
        os.replace(tmp, out)
        return out

    def microsoft(text, s):
        spoken = strip_tags(text.replace("/", " ").replace("*", ""))
        voice = s["ms_voice"] if s["ms_voice"] in VOICES else VOICES[1]
        rate = f"{int(float(s['speed'] or 0)):+d}%"
        out = cache("ms", voice, rate, spoken)
        if out.exists() and out.stat().st_size > 1000:
            return out
        import edge_tts
        tmp, last = out.with_suffix(f".{os.getpid()}.part"), None

        async def go():
            await edge_tts.Communicate(spoken, voice, rate=rate).save(str(tmp))
        for _ in range(3):
            try:
                asyncio.run(asyncio.wait_for(go(), timeout=45))
                if tmp.exists() and tmp.stat().st_size > 1000:
                    os.replace(tmp, out)
                    return out
            except Exception as e:
                last = e
                time.sleep(1.2)
        raise RuntimeError(f"The Microsoft voice could not be made. Is the internet on? ({type(last).__name__})")

    def speak(text, engine=None):
        """Returns the library item of the spoken line, plus a note if the free voice had to be used."""
        if not strip_tags(text or ""):
            raise RuntimeError("Write what the voice should say first.")
        s = api.settings()
        want = engine or s["engine"]
        if want == "auto":
            want = "elevenlabs" if str(s["key"] or "").strip() else "microsoft"
        note = ""
        if want == "elevenlabs":
            try:
                f = elevenlabs(text, s)
            except RuntimeError as e:
                if not s["fallback"] or engine == "elevenlabs":
                    raise
                f, note, want = microsoft(text, s), f"{e} The free Microsoft voice was used.", "microsoft"
        else:
            f = microsoft(text, s)
        item = api.app.add_media(f, "Voice: " + strip_tags(text.replace("/", " "))[:50], voice_text=text, prepare=False)
        if not item.get("ready"):
            api.app.lib.prepare(item["id"])
        return dict(api.app.lib.get(item["id"]), note=note, engine=want, dur=probe(f)["dur"])

    def run_job(b):
        text, engine = str(b.get("text", ""))[:3000], b.get("engine") or None
        if not strip_tags(text):
            raise ValueError("Write what the voice should say first.")

        def work(job):
            job.step("Making the voice", 0.3)
            it = speak(text, engine)
            return {"media": it["id"], "dur": it["dur"], "note": it["note"]}
        return {"job": api.job("Voice", work).id}

    api.service("voice.speak", speak)
    api.route("speak", run_job)
