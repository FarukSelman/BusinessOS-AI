"""
Turkish text normalization and WER / CER for the voice evaluation. Pure functions, no LLM.

normalize() makes the reference (what was read aloud) and the transcript comparable:
- Turkish lower case (İ -> i, I -> ı), circumflex dropped (kâr -> kar);
- punctuation removed; an apostrophe joins its suffix (3'te -> 3te, Doğan'ın -> doğanın);
- numbers written as digits: "üçte" -> "3te", "on beşe" -> "15e", "bin iki yüz elli" -> "1250",
  "1.250" -> "1250", "15:00'e" -> "15e" (a full hour), "15:30" -> "15 30";
- "TL" / "₺" -> "lira".
Both sides go through the same function, so an equivalence counts as a match on either side.
"""
from __future__ import annotations

import re
import unicodedata

UNITS = {"sıfır": 0, "bir": 1, "iki": 2, "üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7, "sekiz": 8,
         "dokuz": 9}
TENS = {"on": 10, "yirmi": 20, "otuz": 30, "kırk": 40, "elli": 50, "altmış": 60, "yetmiş": 70, "seksen": 80,
        "doksan": 90}
SCALES = {"yüz": 100, "bin": 1000, "milyon": 1_000_000}
NUMBER_WORDS = {**UNITS, **TENS, **SCALES}
# Longest first, so that "altmış" wins over "altı" and "onbeş" splits as "on" + "beş".
_WORDS_BY_LENGTH = sorted(NUMBER_WORDS, key=len, reverse=True)

# Case and derivational endings that may follow a number ("üçte", "beşe", "onda", "ikinci", "bine").
# A number word followed by anything else is an ordinary word ("onay", "ikindi", "birlikte").
SUFFIXES = {
    "a", "e", "ya", "ye", "ı", "i", "u", "ü", "yı", "yi", "yu", "yü", "da", "de", "ta", "te", "dan", "den",
    "tan", "ten", "ın", "in", "un", "ün", "nın", "nin", "nun", "nün", "yla", "yle", "la", "le",
    "ncı", "nci", "ncu", "ncü", "ıncı", "inci", "uncu", "üncü", "er", "ar", "şer", "şar", "lık", "lik",
    "luk", "lük", "dır", "dir", "dur", "dür", "tır", "tir", "tur", "tür", "lar", "ler", "sı", "si", "su", "sü",
}

APOSTROPHES = "'’‘`´ʼ"


def tr_lower(text: str) -> str:
    return (text or "").replace("İ", "i").replace("I", "ı").lower()


def _strip_circumflex(text: str) -> str:
    return text.replace("â", "a").replace("î", "i").replace("û", "u")


def split_number_word(token: str) -> tuple[list[str], str] | None:
    """'onbeşe' -> (['on', 'beş'], 'e'); 'üç' -> (['üç'], ''); 'onay' -> None."""
    parts: list[str] = []
    rest = token
    while rest:
        word = next((w for w in _WORDS_BY_LENGTH if rest.startswith(w)), None)
        if word is None:
            break
        parts.append(word)
        rest = rest[len(word):]
    if not parts:
        return None
    if rest and rest not in SUFFIXES:
        return None
    return parts, rest


def words_to_numbers(words: list[str]) -> list[int]:
    """
    Number words -> numbers, starting a new number when a place is already filled:
    ['bin', 'iki', 'yüz', 'elli'] -> [1250]; ['on', 'beş', 'otuz'] -> [15, 30]; ['bir', 'iki'] -> [1, 2].
    """
    out: list[int] = []
    total, current, started = 0, 0, False

    def flush():
        nonlocal total, current, started
        if started:
            out.append(total + current)
        total, current, started = 0, 0, False

    for w in words:
        if w in UNITS:
            if current % 10 or (started and w == "sıfır"):
                flush()
            current += UNITS[w]
        elif w in TENS:
            if current % 100:
                flush()
            current += TENS[w]
        elif w == "yüz":
            if current >= 100 or (current == 0 and total % 1000):
                flush()
            current = (current or 1) * 100
        else:  # bin, milyon
            if total and not current:  # "bin bin": two numbers
                flush()
            total += (current or 1) * SCALES[w]
            current = 0
        started = True
    flush()
    return out


def words_to_number(words: list[str]) -> int:
    """A single number: ['bin', 'iki', 'yüz', 'elli'] -> 1250."""
    numbers = words_to_numbers(words)
    if len(numbers) != 1:
        raise ValueError(f"not one number: {words}")
    return numbers[0]


def _join_number_words(tokens: list[str]) -> list[str]:
    out: list[str] = []
    run: list[str] = []

    def emit(suffix: str = ""):
        numbers = [str(n) for n in words_to_numbers(run)]
        if numbers:
            numbers[-1] += suffix
        out.extend(numbers)
        run.clear()

    for token in tokens:
        split = split_number_word(token)
        if split is None:
            emit()
            out.append(token)
            continue
        parts, suffix = split
        run.extend(parts)
        if suffix:  # a suffix closes the number: "bin iki yüz elliye"
            emit(suffix)
    emit()
    return out


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "")
    text = _strip_circumflex(tr_lower(text))
    text = text.replace("₺", " lira ").replace("%", " yüzde ")
    text = re.sub(r"\btl\b", "lira", text)
    for ch in APOSTROPHES:
        text = text.replace(ch, "")
    text = re.sub(r"\b(\d{1,2})[:.]00(?!\d)", r"\1", text)        # 15:00 / 15.00 -> 15
    text = re.sub(r"\b(\d{1,2})[:.](\d{2})\b(?!\.\d)", r"\1 \2", text)  # 15:30 / 15.30 -> 15 30
    text = re.sub(r"\b\d{1,3}(?:\.\d{3})+\b", lambda m: m.group(0).replace(".", ""), text)  # 1.250 -> 1250
    text = re.sub(r"(\d),(\d)", r"\1_\2", text)                  # keep a decimal comma through punctuation
    text = re.sub(r"[^\w\s]", " ", text)
    text = text.replace("_", ",")
    return " ".join(_join_number_words(text.split()))


# ---------------------------------------------------------------- error rates

def edit_distance(ref: list | str, hyp: list | str) -> int:
    """Levenshtein distance (substitutions, deletions, insertions)."""
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1]


def error_counts(reference: str, hypothesis: str) -> dict:
    """Word and character edits on normalized text (characters: spaces included, single spaced)."""
    ref, hyp = normalize(reference), normalize(hypothesis)
    ref_words, hyp_words = ref.split(), hyp.split()
    return {
        "ref_norm": ref, "hyp_norm": hyp,
        "word_edits": edit_distance(ref_words, hyp_words), "ref_words": len(ref_words),
        "char_edits": edit_distance(ref, hyp), "ref_chars": len(ref),
    }


def wer(reference: str, hypothesis: str) -> float:
    c = error_counts(reference, hypothesis)
    return c["word_edits"] / c["ref_words"] if c["ref_words"] else float(bool(c["hyp_norm"]))


def cer(reference: str, hypothesis: str) -> float:
    c = error_counts(reference, hypothesis)
    return c["char_edits"] / c["ref_chars"] if c["ref_chars"] else float(bool(c["hyp_norm"]))


def corpus_rates(counts: list[dict]) -> dict:
    """Total WER / CER = all edits / all reference units (not the mean of per-sentence rates)."""
    words = sum(c["ref_words"] for c in counts)
    chars = sum(c["ref_chars"] for c in counts)
    return {
        "wer": sum(c["word_edits"] for c in counts) / words if words else None,
        "cer": sum(c["char_edits"] for c in counts) / chars if chars else None,
        "ref_words": words, "ref_chars": chars,
        "exact_sentences": sum(1 for c in counts if c["word_edits"] == 0),
        "sentences": len(counts),
    }


# ---------------------------------------------------------------- audio

def mp4_duration_seconds(data: bytes) -> float | None:
    """Duration from the 'moov/mvhd' box of an MP4 / M4A file (Windows Ses Kaydedici), or None."""
    def boxes(buf: bytes, start: int, end: int):
        pos = start
        while pos + 8 <= end:
            size = int.from_bytes(buf[pos:pos + 4], "big")
            kind = buf[pos + 4:pos + 8]
            header = 8
            if size == 1 and pos + 16 <= end:
                size, header = int.from_bytes(buf[pos + 8:pos + 16], "big"), 16
            elif size == 0:
                size = end - pos
            if size < header:
                return
            yield kind, pos + header, min(pos + size, end)
            pos += size

    for kind, body, end in boxes(data, 0, len(data)):
        if kind != b"moov":
            continue
        for sub, sbody, _send in boxes(data, body, end):
            if sub != b"mvhd":
                continue
            version = data[sbody]
            if version == 1:
                timescale = int.from_bytes(data[sbody + 20:sbody + 24], "big")
                duration = int.from_bytes(data[sbody + 24:sbody + 32], "big")
            else:
                timescale = int.from_bytes(data[sbody + 12:sbody + 16], "big")
                duration = int.from_bytes(data[sbody + 16:sbody + 20], "big")
            return duration / timescale if timescale else None
    return None
