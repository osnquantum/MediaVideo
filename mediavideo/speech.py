"""Speech in a raw video: remove "umm", long pauses and repeats, and put the best sentences in the
HOOK > Problem > Curiosity > Education > Proof > Benefit > CTA order.

Works on a list of words with times, as ElevenLabs speech-to-text returns them:
    [{"text": "नमस्ते", "start": 0.12, "end": 0.48, "type": "word"}, ...]
Without words (no ElevenLabs key) only the pauses are found, from the sound itself.
"""
from __future__ import annotations

import re

from .util import NOWIN, ffmpeg

ROLES = ["Hook", "Problem", "Curiosity", "Education", "Proof", "Benefit", "CTA"]

# sounds that only fill time, in Nepali and English
FILLERS = {"उम्", "उम्म", "उम", "उँ", "उं", "अँ", "अं", "आँ", "आं", "ह्म", "ह्म्म", "हम्म", "एँ", "अह", "अम्",
           "um", "umm", "uh", "uhh", "uhm", "hmm", "hm", "erm", "er", "ah", "eh", "mm"}
END = ("।", "?", "!", ".", "॥")

# words that tell which part of the story a sentence belongs to (everyday Nepali and common clinic words)
CUES = [
    ["?", "के तपाईं", "थाहा छ", "थाहा पाउनुभयो", "रोकिनुहोस्", "सुन्नुहोस्", "हेर्नुहोस्", "किन", "कहिल्यै", "सबैभन्दा"],
    ["समस्या", "पिम्पल", "दाग", "डाग", "धब्बा", "चाउरी", "रुखो", "सुख्खा", "चिल्लो", "एलर्जी", "दुख", "गाह्रो", "चिन्ता", "झर्ने", "खस्ने", "कालो", "डर"],
    ["तर", "कसरी", "के गर्ने", "रहस्य", "धेरैलाई थाहा", "अचम्म", "सोच्नुभएको"],
    ["किनभने", "कारण", "गर्नुपर्छ", "नगर्नुहोस्", "पहिले", "सधैं", "ट्रिटमेन्ट", "क्रिम", "सनस्क्रिन", "स्टेप", "तरिका", "मिल्दो", "छाला हेर्ने"],
    ["अनुभव", "वर्ष", "क्लाइन्ट", "ग्राहक", "नतिजा", "रिजल्ट", "सर्टिफाइड", "डाक्टर", "मेसिन", "धेरै जना", "पहिले र पछि", "ट्रेनिङ"],
    ["ग्लो", "चम्किलो", "फाइदा", "उज्यालो", "आत्मविश्वास", "सुन्दर", "नरम", "राम्रो देखिन्छ", "फरक", "खुसी"],
    ["आउनुहोस्", "सम्पर्क", "बुक", "मेसेज", "फोन", "कमेन्ट", "फलो", "सेभ", "शेयर", "भेट", "आजै", "अफर", "छुट"],
]


def norm(w):
    return re.sub(r"[\s,.;:!?।॥'\"“”‘’()\-–—…]+", "", str(w)).lower()


def is_filler(w):
    n = norm(w)
    return not n or n in FILLERS


def clean_words(words):
    """Only spoken words, without fillers, stutters and repeated phrases (the second, finished try is kept)."""
    ws = [dict(w) for w in words if w.get("type", "word") == "word" and str(w.get("text", "")).strip()
          and not is_filler(w["text"]) and float(w.get("end", 0)) > float(w.get("start", 0))]
    changed = True
    while changed:
        changed = False
        keys = [norm(w["text"]) for w in ws]
        for n in (4, 3, 2, 1):
            for i in range(len(ws) - 2 * n + 1):
                if keys[i:i + n] == keys[i + n:i + 2 * n] and all(keys[i:i + n]):
                    del ws[i:i + n]           # "म म भन्छु" -> "म भन्छु"
                    changed = True
                    break
            if changed:
                break
    return ws


def sentences(words, pause=0.7, long_pause=2.0):
    """Group words into sentences: at a full stop or question mark. A pause ends a sentence only when it is very long,
    or the sentence is already long (the gaps left by a removed "umm" or repeat do not split a sentence)."""
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        gap = float(nxt["start"]) - float(w["end"]) if nxt else 0
        if nxt is None or str(w["text"]).rstrip().endswith(END) or gap > long_pause or (gap > pause and len(cur) >= 8):
            out.append({"words": cur, "start": float(cur[0]["start"]), "end": float(cur[-1]["end"]),
                        "text": " ".join(str(x["text"]).strip() for x in cur)})
            cur = []
    return [s for s in out if s["end"] - s["start"] >= 0.5 and len(s["words"]) >= 2]


def segments(words, gap=0.35, pad=0.08):
    """Parts of the raw video to keep. A pause longer than `gap` is cut out; a short breath stays."""
    segs = []
    for w in words:
        a, b = float(w["start"]), float(w["end"])
        if segs and a - segs[-1][1] <= gap:
            segs[-1][1] = b
        else:
            segs.append([a, b])
    out = []
    for a, b in segs:
        a, b = max(0.0, a - pad), b + pad
        if out and a < out[-1][1]:
            a = out[-1][1]
        if b - a > 0.12:
            out.append([round(a, 3), round(b, 3)])
    return out


def score(text, role):
    t = text.lower()
    s = sum(1.0 for cue in CUES[role] if cue in t)
    if role == 0 and t.rstrip().endswith("?"):
        s += 1.5
    return s


GREETINGS = ("नमस्ते", "नमस्कार", "हेल्लो", "hello", "hi ")


def is_greeting(text):
    t = text.lower().strip()
    return t.startswith(GREETINGS) and len(t.split()) <= 6


def arrange(sents, limit=60.0):
    """Pick sentences for HOOK > Problem > Curiosity > Education > Proof > Benefit > CTA.
    Returns [(role, sentence)]. If the speech does not fit the pattern, the sentences stay in their own order.
    A short greeting ("नमस्ते, म ... हुँ") is left out: on TikTok the first second has to be the hook."""
    if len(sents) > 2:
        sents = [x for x in sents if not is_greeting(x["text"])] or sents
    picked, used = [], set()
    for role in range(len(ROLES)):
        best = None
        for i, s in enumerate(sents):
            if i in used:
                continue
            sc = score(s["text"], role)
            if role == 0 and i == 0:
                sc += 0.3                    # the first sentence is often a good opening
            if role == 6 and i == len(sents) - 1:
                sc += 0.3                    # and the last one a good ending
            if sc > 0 and (best is None or sc > best[0]):
                best = (sc, i)
        if best:
            used.add(best[1])
            picked.append((role, best[1]))
    if len({r for r, _ in picked}) < 3:
        # not enough to build the pattern: keep the speaker's own order, the first sentence opens
        picked = [(0 if i == 0 else 6 if i == len(sents) - 1 and i > 0 else 3, i) for i in range(len(sents))]
    out, total = [], 0.0
    for role, i in picked:
        d = sents[i]["end"] - sents[i]["start"]
        if total + d > limit and out and role != 6:
            continue
        out.append((role, sents[i]))
        total += d
    # spare time: add more of what the speaker said, in their order, before the CTA
    rest = [i for i in range(len(sents)) if i not in {sents.index(s) for _, s in out}]
    for i in rest:
        d = sents[i]["end"] - sents[i]["start"]
        if total + d > min(limit, 40):
            break
        at = next((k for k, (r, _) in enumerate(out) if r == 6), len(out))
        out.insert(at, (3, sents[i]))
        total += d
    return out


def caption_chunks(words, size=4, longest=1.8):
    """Short captions of a few words, timed with the speech (the way TikTok captions look)."""
    out, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= size or float(cur[-1]["end"]) - float(cur[0]["start"]) >= longest or str(w["text"]).rstrip().endswith(END + (",",)):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    merged = []
    for c in out:
        if merged and len(c) == 1 and len(merged[-1]) < size + 2:
            merged[-1] = merged[-1] + c     # no caption with one lonely word
        else:
            merged.append(c)
    out = merged
    return [{"text": " ".join(str(x["text"]).strip() for x in c), "start": float(c[0]["start"]), "end": float(c[-1]["end"])} for c in out]


def silences(path, noise_db=-35, least=0.45):
    """Pauses in the sound itself: [(start, end)]. Used when no word times are available."""
    import subprocess
    r = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-i", str(path), "-vn", "-af",
                        f"highpass=f=100,silencedetect=noise={noise_db}dB:d={least}", "-f", "null", "-"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace", creationflags=NOWIN)
    out, start = [], None
    for line in r.stderr.splitlines():
        m = re.search(r"silence_start: (-?[\d.]+)", line)
        if m:
            start = max(0.0, float(m[1]))
        m = re.search(r"silence_end: ([\d.]+)", line)
        if m and start is not None:
            out.append((start, float(m[1])))
            start = None
    return out


def speech_parts(dur, quiet, keep=0.15, shortest=0.4):
    """The parts between pauses, with a short breath kept on each side."""
    parts, t = [], 0.0
    for a, b in quiet:
        if a - t >= shortest:
            parts.append([round(max(0.0, t - keep), 3), round(min(dur, a + keep), 3)])
        t = b
    if dur - t >= shortest:
        parts.append([round(max(0.0, t - keep), 3), round(dur, 3)])
    merged = []
    for a, b in parts:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return merged
