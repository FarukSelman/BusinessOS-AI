"""
Voice command evaluation: Turkish normalization, WER / CER, the sentence list, the bindings to
v1.0 samples, the audio helpers and the summary. No database, no API call, no LLM.
"""
from datetime import date
from pathlib import Path

import pytest

from evals.assistant import runner
from evals.assistant.placeholders import FIXTURE_KEYS, PLACEHOLDER, date_values, placeholders_in, resolve
from evals.voice import bindings
from evals.voice.metrics import (
    cer,
    corpus_rates,
    edit_distance,
    error_counts,
    mp4_duration_seconds,
    normalize,
    split_number_word,
    tr_lower,
    wer,
    words_to_number,
    words_to_numbers,
)
from evals.voice.report import markdown, summarize
from evals.voice.run import (
    CATEGORIES,
    VoiceRunner,
    audio_inventory,
    build_sample,
    cancel_placeholders,
    linked_samples,
    load_price,
    load_prompts,
    transcription_cost,
)

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def rows():
    return load_prompts()


# ---------------------------------------------------------------- normalization

def test_turkish_lower_case_dotted_and_dotless_i():
    assert tr_lower("İPTAL") == "iptal"
    assert tr_lower("IŞIK") == "ışık"
    assert normalize("Kübra ÇINAR, İpek IŞIK!") == "kübra çınar ipek ışık"


def test_punctuation_and_spaces_removed():
    assert normalize("  Yarın   kaç randevumuz var?! ") == "yarın kaç randevumuz var"
    assert normalize("Haftaya çarşamba, Deniz Ekinci; kaş-kirpik.") == "haftaya çarşamba deniz ekinci kaş kirpik"


def test_apostrophe_joins_suffix():
    assert normalize("Hande Doğan'ın") == normalize("hande doğanın") == "hande doğanın"
    assert normalize("12’ye") == "12ye"


@pytest.mark.parametrize("written, spoken", [
    ("3'te", "üçte"),
    ("15:00'e", "on beşe"),
    ("15:00'e", "onbeşe"),
    ("15'e", "on beşe"),
    ("15:00'e", "15.00'e"),
    ("12'ye", "on ikiye"),
    ("10'da", "onda"),
    ("13:00", "on üç"),
    ("1.250 TL", "bin iki yüz elli lira"),
    ("1250 ₺", "bin iki yüz elli lira"),
    ("son 3 ayda", "son üç ayda"),
    ("Son 7 günde", "son yedi günde"),
    ("60", "altmış"),
    ("90 gün", "doksan gün"),
])
def test_number_equivalences(written, spoken):
    assert normalize(written) == normalize(spoken)


def test_time_with_minutes_is_two_numbers():
    assert normalize("15:30") == normalize("on beş otuz") == "15 30"


def test_number_words():
    assert words_to_number(["bin", "iki", "yüz", "elli"]) == 1250
    assert words_to_number(["yüz"]) == 100
    assert words_to_number(["iki", "bin", "beş", "yüz"]) == 2500
    assert words_to_number(["yüz", "yirmi", "üç"]) == 123
    assert words_to_numbers(["on", "beş", "otuz"]) == [15, 30]
    assert words_to_numbers(["bir", "iki", "üç"]) == [1, 2, 3]
    assert words_to_numbers(["yirmi", "on"]) == [20, 10]
    assert split_number_word("onbeşe") == (["on", "beş"], "e")
    assert split_number_word("altmış") == (["altmış"], "")


@pytest.mark.parametrize("word", ["onay", "birlikte", "ikindi", "bugün", "dolu", "yarın", "otel"])
def test_ordinary_words_are_not_numbers(word):
    assert split_number_word(word) is None
    assert normalize(word) == word


def test_circumflex_ignored():
    assert normalize("Bu ay net kârımız ne?") == normalize("bu ay net karımız ne")


# ---------------------------------------------------------------- WER / CER

def test_edit_distance():
    assert edit_distance("kitten", "sitting") == 3
    assert edit_distance(["a", "b", "c"], ["a", "c"]) == 1
    assert edit_distance([], ["a"]) == 1


def test_wer_and_cer():
    ref = "Yarın kaç randevumuz var?"
    assert wer(ref, "yarın kaç randevumuz var") == 0
    assert cer(ref, "Yarın kaç randevumuz var.") == 0
    assert wer(ref, "yarın kaç randevu var") == pytest.approx(1 / 4)
    assert wer(ref, "") == 1
    assert cer("abc", "abd") == pytest.approx(1 / 3)
    assert wer("Bugün 1.250 TL malzeme aldım", "bugün bin iki yüz elli lira malzeme aldım") == 0


def test_corpus_rates_are_pooled_not_averaged():
    counts = [error_counts("yarın kaç randevu var", "yarın kaç randevum var"), error_counts("balyaj", "balyaj")]
    rates = corpus_rates(counts)
    assert rates["ref_words"] == 5 and rates["wer"] == pytest.approx(1 / 5)  # 1 edit / 5 words, not mean(1/4, 0)
    assert rates["exact_sentences"] == 1 and rates["sentences"] == 2
    assert corpus_rates([])["wer"] is None


# ---------------------------------------------------------------- sentence list

def test_twenty_sentences_with_unique_ids(rows):
    assert [r["id"] for r in rows] == [f"V{i:02d}" for i in range(1, 21)]
    assert set(rows[0]) == {"id", "text", "linked_id", "category", "notes"}
    assert all(r["text"].strip() for r in rows)


def test_sentences_link_to_main_set_not_holdout(rows):
    linked = linked_samples(rows)
    holdout_ids = {s["id"] for s in runner.load_dataset(runner.DATASET_HOLDOUT)}
    assert len(linked) == 20
    assert not any(r["linked_id"].startswith("H-") or r["linked_id"] in holdout_ids for r in rows)
    assert len({r["linked_id"] for r in rows}) == 20


def test_spoken_text_is_fixed(rows):
    for r in rows:
        assert not PLACEHOLDER.search(r["text"]) and "{" not in r["text"], r["id"]


def test_category_spread(rows):
    cats = [r["category"] for r in rows]
    assert set(cats) == set(CATEGORIES)
    assert 2 <= sum("gündelik" in r["notes"] for r in rows) <= 3


def test_every_customer_placeholder_is_bound_to_a_fixed_name(rows):
    linked = linked_samples(rows)
    for r in rows:
        used = {p for p in placeholders_in(linked[r["id"]]) if p.startswith("fx.")}
        bound = set(bindings.CUSTOMER.get(r["id"], {}))
        if r["id"] in bindings.CANCEL:
            bound |= set(cancel_placeholders(bindings.CANCEL[r["id"]]["fixture"]))
        assert used <= bound, (r["id"], used - bound)
        for name in bindings.CUSTOMER.get(r["id"], {}).values():
            assert name in r["text"], r["id"]
        if r["id"] in bindings.CANCEL:
            assert bindings.CANCEL[r["id"]]["customer"] in r["text"] and "yarınki" in r["text"]


def test_build_sample_keeps_linked_expectations(rows):
    linked = linked_samples(rows)
    row = next(r for r in rows if r["id"] == "V01")
    sample = build_sample(row, linked["V01"], bindings.CUSTOMER["V01"], "ece sevim için yarın on beşe randevu")
    values = {**date_values(date(2026, 12, 16)), **{k: "x" for k in FIXTURE_KEYS}}
    resolved = resolve(sample, values)
    assert resolved["prompt"] == "ece sevim için yarın on beşe randevu"
    params = resolved["expected"]["params"]["create_appointment"]
    assert params["customer_name"] == "Ece Sevim" and params["appointment_date"] == "2026-12-17"
    assert resolved["role"] == "OWNER" and resolved["precondition"]["slot_free"]["time"] == "15:00"
    # a transcript can never inject a placeholder
    assert build_sample(row, linked["V01"], {}, "{fx.unknown.name}")["prompt"] == "(fx.unknown.name)"


def test_recording_guide_lists_every_sentence(rows):
    guide = (REPO / "docs" / "eval" / "voice" / "recording-guide.md").read_text(encoding="utf-8")
    for r in rows:
        assert f"| {r['id']} | {r['text']} |" in guide
    assert "OpenAI'a gönderilir" in guide and "V01.m4a" in guide


def test_recordings_are_git_ignored():
    lines = (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
    for entry in ("backend/evals/voice/audio/", "*.m4a", "*.wav", "*.webm", "*.mp3"):
        assert entry in lines


# ---------------------------------------------------------------- audio

def m4a_bytes(seconds: float, timescale: int = 44100) -> bytes:
    ftyp = (24).to_bytes(4, "big") + b"ftypM4A " + b"\0\0\0\0" + b"M4A isom"
    body = bytes([0, 0, 0, 0]) + b"\0" * 8 + timescale.to_bytes(4, "big") + int(seconds * timescale).to_bytes(4, "big")
    body += b"\0" * 80
    mvhd = (8 + len(body)).to_bytes(4, "big") + b"mvhd" + body
    moov = (8 + len(mvhd)).to_bytes(4, "big") + b"moov" + mvhd
    return ftyp + moov


def test_mp4_duration():
    assert mp4_duration_seconds(m4a_bytes(3.5)) == pytest.approx(3.5)
    assert mp4_duration_seconds(b"not audio") is None


def test_audio_inventory_reports_missing(tmp_path, rows):
    (tmp_path / "V01.m4a").write_bytes(m4a_bytes(2.0))
    (tmp_path / "V02.wav").write_bytes(b"RIFF")  # wrong name: counts as missing
    inv = audio_inventory(rows[:3], tmp_path)
    assert [p["id"] for p in inv["present"]] == ["V01"] and inv["present"][0]["looks_mp4"]
    assert inv["missing"] == ["V02", "V03"]


def test_transcription_price():
    price = load_price()
    assert price["per_minute"]["gpt-transcribe"] == pytest.approx(0.0045)
    assert transcription_cost(price, "gpt-transcribe", 60) == pytest.approx(0.0045)
    assert transcription_cost(price, "other", 60) is None


class FakeTranscriber:
    def __init__(self, text):
        self.text, self.calls = text, []

    def transcribe(self, data, filename, content_type):
        self.calls.append((filename, content_type))
        return self.text


def test_transcribe_one_uses_the_app_voice_service(tmp_path, rows, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key")
    (tmp_path / "V05.m4a").write_bytes(m4a_bytes(1.5))
    fake = FakeTranscriber("  Yarın kaç randevumuz  var? ")
    vr = VoiceRunner(audio_dir=tmp_path, transcriber=fake, pricing={}, usd_try=0, reset=False, with_docs=False)
    out = vr.transcribe_one(next(r for r in rows if r["id"] == "V05"))
    assert fake.calls == [("kayit.m4a", "audio/m4a")]  # the app's file name and type for an m4a
    assert out["transcript"] == "Yarın kaç randevumuz var?" and out["error"] is None
    assert out["word_edits"] == 0 and out["duration_s"] == pytest.approx(1.5)
    assert "audio" not in out and len(out["sha256"]) == 64


def test_transcribe_one_records_the_app_error(tmp_path, rows, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-key")
    (tmp_path / "V05.m4a").write_bytes(b"RIFF....WAVEfmt ")  # a wav renamed to m4a: the app refuses it
    vr = VoiceRunner(audio_dir=tmp_path, transcriber=FakeTranscriber("x"), pricing={}, usd_try=0,
                     reset=False, with_docs=False)
    out = vr.transcribe_one(next(r for r in rows if r["id"] == "V05"))
    assert out["transcript"] is None and out["error"].startswith("415")


# ---------------------------------------------------------------- summary

def rec(vid, cond, rep, passed):
    return {"voice_id": vid, "condition": cond, "repeat": rep, "grade": {"passed": passed}, "cost_usd": 0.001}


def test_summary_voice_drop_and_pairs(rows):
    two = rows[:2]
    asr = [{"id": "V01", "transcript": "x", "error": None, "duration_s": 3.0, "cost_usd": 0.0002,
            **error_counts(two[0]["text"], two[0]["text"])},
           {"id": "V02", "transcript": "y", "error": None, "duration_s": 3.0, "cost_usd": 0.0002,
            **error_counts(two[1]["text"], "yarından sonra öğlen on ikiye gizem karaca randevu aç")}]
    records = []
    for rep in (1, 2, 3):
        records += [rec("V01", "text", rep, True), rec("V01", "voice", rep, True),
                    rec("V02", "text", rep, True), rec("V02", "voice", rep, rep == 1)]
    result = {"records": records, "asr": asr, "skipped": {"V03": "ses dosyası yok"}}
    s = summarize(result, rows[:3])
    assert s["end_to_end"]["text"]["rate"] == 1.0
    assert s["end_to_end"]["voice"]["k"] == 4 and s["end_to_end"]["voice"]["n"] == 6
    assert s["end_to_end"]["voice_drop"] == pytest.approx(1 / 3)
    assert s["end_to_end"]["paired"] == {"both": 4, "text_only": 2, "voice_only": 0, "neither": 0}
    assert s["asr"]["wer"] > 0 and s["asr"]["exact_sentences"] == 1
    assert s["cost_usd"]["transcription"] == pytest.approx(0.0004)
    v2 = next(p for p in s["per_sentence"] if p["id"] == "V02")
    assert (v2["text_passed"], v2["voice_passed"], v2["repeats"]) == (3, 1, 3)
    meta = {"run_date": "2026-12-22", "transcribe_model": "gpt-transcribe", "transcribe_language": "tr",
            "eval_version": "1.0", "model_requested": "gpt-4o-mini", "repeats": 3, "git_commit": "abc1234",
            "git_branch": "b", "git_dirty": False, "sentences": 3, "measured": 2, "cleanup": None}
    md = markdown(meta, s)
    assert "Ses kaynaklı düşüş" in md and "33.3 puan" in md
    assert "V03: ses dosyası yok" in md and "| V02 |" in md


def test_missing_transcript_counts_as_voice_failure(rows):
    records = [rec("V01", "text", 1, True),
               {"voice_id": "V01", "condition": "voice", "repeat": 1, "no_transcript": True,
                "grade": {"passed": False, "primary_error": "NO_TRANSCRIPT"}, "cost_usd": 0.0}]
    asr = [{"id": "V01", "transcript": None, "error": "422: Konuşma anlaşılamadı", "duration_s": 1.0,
            "cost_usd": 0.0001}]
    s = summarize({"records": records, "asr": asr, "skipped": {}}, rows[:1])
    assert s["end_to_end"]["voice"]["k"] == 0 and s["asr"]["transcription_errors"] == 1
    assert s["asr"]["wer"] is None
