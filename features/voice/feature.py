"""Text to speech. Every spoken line is kept, so the same line is never made (or paid for) twice."""
import asyncio
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from mediavideo.text import strip_tags
from mediavideo.util import NOWIN, data_dir, ffmpeg, probe, read_json, write_json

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

    def transcribe(path, verbatim=False):
        """Words with times from the speech in a video (ElevenLabs speech-to-text, Nepali).
        Only the sound is sent, as a small file. The answer is kept, so the same video is never sent twice."""
        import subprocess
        import uuid
        s = api.settings()
        key = str(s["key"] or "").strip()
        if not key:
            raise RuntimeError("Speech to text needs your ElevenLabs API key (Voice settings).")
        src = Path(path)
        st = src.stat()
        model = str(s.get("stt_model") or "scribe_v2")
        out = cache("stt", src.name, st.st_size, st.st_mtime_ns, model, verbatim).with_suffix(".json")
        old = read_json(out, None)
        if old and isinstance(old.get("words"), list):
            return old
        snd = out.with_suffix(f".{os.getpid()}.mp3")
        r = subprocess.run([ffmpeg(), "-y", "-v", "error", "-nostdin", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(snd)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace", creationflags=NOWIN)
        if r.returncode or not snd.exists():
            raise RuntimeError("This video has no sound that can be read.")
        try:
            b = uuid.uuid4().hex
            fields = {"model_id": model, "language_code": str(s.get("stt_language") or "ne"), "timestamps_granularity": "word",
                      "tag_audio_events": "false", "no_verbatim": "false" if verbatim else "true"}
            body = b"".join(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode() for k, v in fields.items())
            body += (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech.mp3\"\r\nContent-Type: audio/mpeg\r\n\r\n".encode()
                     + snd.read_bytes() + f"\r\n--{b}--\r\n".encode())
            req = urllib.request.Request("https://api.elevenlabs.io/v1/speech-to-text", data=body, method="POST",
                                         headers={"xi-api-key": key, "Content-Type": f"multipart/form-data; boundary={b}", "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=600) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                said = ""
                try:
                    d = json.loads(e.read().decode("utf-8", "replace")).get("detail")
                    said = (d.get("status", "") + " " + d.get("message", "")) if isinstance(d, dict) else str(d or "")
                except Exception:
                    pass
                low = said.lower()
                if "permission" in low:
                    why = ("your API key is not allowed to use Speech to Text. On elevenlabs.io open Developers > API Keys, "
                           "edit the key and set Speech to Text to Access (or make a new key with it on)")
                elif e.code == 402 or "quota" in low or "credit" in low:
                    why = "your plan or credits do not cover speech to text. Check Subscription on elevenlabs.io"
                else:
                    why = {401: "the API key is wrong. Copy it again from elevenlabs.io (Developers > API Keys)",
                           422: "the sound or settings were not accepted", 429: "too many requests, wait a little"}.get(e.code, f"error {e.code}")
                raise RuntimeError(f"ElevenLabs speech to text: {why}." + (f" (ElevenLabs says: {said.strip()[:160]})" if said.strip() else ""))
            except OSError as e:
                raise RuntimeError(f"ElevenLabs could not be reached ({getattr(e, 'reason', e)}).")
        finally:
            snd.unlink(missing_ok=True)
        words = [{"text": w.get("text", ""), "start": float(w.get("start") or 0), "end": float(w.get("end") or 0), "type": w.get("type", "word")}
                 for w in data.get("words") or []]
        res = {"text": data.get("text", ""), "language": data.get("language_code", ""), "words": words}
        write_json(out, res)
        return res

    api.service("voice.speak", speak)
    api.service("voice.transcribe", transcribe)
    api.route("speak", run_job)
