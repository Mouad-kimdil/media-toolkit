"""
Translate English subtitles into Arabic on this computer, without any online service.
Uses the Argos Translate English → Arabic model (a one-time download).
"""

import importlib.util
import os
import re
import subprocess
import sys
import zipfile

from downloads import download
from ui import ask_yes_no

MODEL_URL = "https://argos-net.com/v1/translate-en_ar-1_0.argosmodel"
MODEL_SHA256 = "e2a6e84337f7ebbb55f9dc61dcba3a861c0d786ae5a46fa198fd8d6473f5c775"
MODEL_DIR = os.path.expanduser("~/.cache/media-toolkit/translator")
PACKAGES = ("ctranslate2", "sentencepiece")
MODEL_FILES = {
    "en_ar/sentencepiece.model": "sentencepiece.model",
    "en_ar/model/model.bin": "model.bin",
    "en_ar/model/shared_vocabulary.txt": "shared_vocabulary.txt",
}
NOTICE = "ترجمة آلية"  # "machine translation", shown for the first seconds

Cue = tuple[float, float, str]  # start, end, text


# ─── Setup ───────────────────────────────────────────────────────────────────

def is_ready() -> bool:
    return all(importlib.util.find_spec(p) for p in PACKAGES) and \
        all(os.path.isfile(os.path.join(MODEL_DIR, f)) for f in MODEL_FILES.values())


def _download_model() -> None:
    archive = os.path.join(MODEL_DIR, "model.zip")
    download(MODEL_URL, archive, MODEL_SHA256, "Downloading the translator")
    with zipfile.ZipFile(archive) as z:
        for member, name in MODEL_FILES.items():
            with z.open(member) as src, open(os.path.join(MODEL_DIR, name), "wb") as dst:
                while chunk := src.read(1 << 20):
                    dst.write(chunk)
    os.remove(archive)


_declined = False


def ensure_ready() -> bool:
    """Set the translator up if needed, after asking (once per run)."""
    global _declined
    if is_ready():
        return True
    if _declined:
        return False
    print("  There are English subtitles for this, but no Arabic ones.")
    print("  This computer can translate them. It needs a one-time download of about 130 MB.")
    if not ask_yes_no("Set up the translator now?", "y"):
        _declined = True
        return False
    try:
        if not all(importlib.util.find_spec(p) for p in PACKAGES):
            print("  Installing the translation engine…")
            subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                            "--only-binary", ":all:", *PACKAGES], check=True)
            importlib.invalidate_caches()
        _download_model()
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as e:
        print(f"  The translator couldn't be set up: {e}")
        return False
    return is_ready()


# ─── Subtitle files ──────────────────────────────────────────────────────────

def _seconds(stamp: str) -> float:
    total = 0.0
    for part in stamp.replace(",", ".").split(":"):
        total = total * 60 + float(part)
    return total


def _stamp(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def _clean(text: str) -> str:
    """Drop styling, sound descriptions such as [door opens], and song lines."""
    text = re.sub(r"<[^>]*>|\{[^}]*\}", "", text).replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", text)
    lines = [re.sub(r"^\s*[A-Z][A-Z .'\d]+:\s*", "", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if re.search(r"\w", line) and not re.search("[♪♫#]", line))


def parse_cues(text: str, clean=_clean) -> list[Cue]:
    """Read SRT, WebVTT or ASS subtitles."""
    cues = []
    if "[Script Info]" in text:
        for line in text.splitlines():
            fields = line.split(",", 9)
            # Positioned or drawn lines are on-screen signs and karaoke, not dialogue.
            if line.startswith("Dialogue:") and len(fields) == 10 and not re.search(r"\\(pos|move|p\d|k)", fields[9]):
                cues.append((_seconds(fields[1]), _seconds(fields[2]), clean(fields[9])))
    else:
        time = r"((?:\d+:)?\d+:\d+[.,]\d+)"
        blocks = re.split(rf"^{time}[ \t]*-->[ \t]*{time}.*$", text.replace("\r", ""), flags=re.M)
        for start, end, body in zip(blocks[1::3], blocks[2::3], blocks[3::3]):
            body = re.sub(r"\n\s*\d+\s*$", "", body.rstrip())  # the next cue's number
            cues.append((_seconds(start), _seconds(end), clean(body)))
    cues = sorted(c for c in cues if c[2])
    return [c for i, c in enumerate(cues) if i == 0 or c != cues[i - 1]]


def to_srt(cues: list[Cue]) -> str:
    return "\n".join(f"{i}\n{_stamp(a)} --> {_stamp(b)}\n{t}\n" for i, (a, b, t) in enumerate(cues, 1))


def join(texts: list[str], lengths: list[float]) -> str:
    """One SRT for videos that are played one after the other, from the subtitles of each."""
    cues, start = [], 0.0
    for text, length in zip(texts, lengths):
        cues += [(start + a, start + min(b, length), t) for a, b, t in parse_cues(text, str.strip) if a < length]
        start += length
    return to_srt(cues)


# ─── Translation ─────────────────────────────────────────────────────────────

_engine = None


def translate_lines(lines: list[str]) -> list[str]:
    global _engine
    if _engine is None:
        import ctranslate2
        import sentencepiece
        _engine = (ctranslate2.Translator(MODEL_DIR, device="cpu", compute_type="int8"),
                   sentencepiece.SentencePieceProcessor(os.path.join(MODEL_DIR, "sentencepiece.model")))
    translator, pieces = _engine
    results = translator.translate_batch(pieces.encode(lines, out_type=str), beam_size=2,
                                         max_batch_size=1024, batch_type="tokens", no_repeat_ngram_size=4)
    return [pieces.decode(r.hypotheses[0]) for r in results]


def _sentences(cues: list[Cue]) -> list[list[int]]:
    """Group cues that are pieces of one sentence, so they are translated together."""
    groups: list[list[int]] = []
    for i, (start, _, text) in enumerate(cues):
        previous = cues[i - 1] if i else None
        if previous and len(groups[-1]) < 3 and start - previous[1] < 1 and text[0].islower() \
                and not re.search(r"[.!?\"]$", previous[2]) and "\n-" not in previous[2] + text:
            groups[-1].append(i)
        else:
            groups.append([i])
    return groups


def _split_like(text: str, parts: list[str]) -> list[str]:
    """Spread a translated sentence over cues in proportion to the original pieces."""
    words, total, done, out = text.split(), sum(map(len, parts)), 0, []
    for i, part in enumerate(parts):
        done += len(part)
        end = len(words) if i == len(parts) - 1 else round(len(words) * done / total)
        out.append(" ".join(words[sum(len(o.split()) for o in out):end]))
    return out


def translate_subtitle(text: str) -> str | None:
    """Translate a whole subtitle file. None if there is nothing to translate."""
    cues = parse_cues(text)
    if not cues:
        return None
    jobs: list[str] = []
    plan: list[tuple[list[int], int]] = []  # cue numbers, how many jobs they use
    for group in _sentences(cues):
        lines = cues[group[0]][2].split("\n")
        if len(group) == 1 and len(lines) > 1 and all(line[0] in "-–—" for line in lines):
            jobs += [line.lstrip("-–— ") for line in lines]  # two speakers
            plan.append((group, len(lines)))
        else:
            jobs.append(" ".join(cues[i][2].replace("\n", " ") for i in group))
            plan.append((group, 1))
    done = iter(translate_lines(jobs))
    out: list[Cue] = []
    for group, count in plan:
        if count > 1:
            texts = ["\n".join(f"- {next(done)}" for _ in range(count))]
        else:
            texts = _split_like(next(done), [cues[i][2] for i in group])
        out += [(cues[i][0], cues[i][1], t) for i, t in zip(group, texts) if t]
    first = out[0][0] if out else 0
    if first > 1:
        out.insert(0, (0.0, min(4.0, first), NOTICE))
    return to_srt(out)
