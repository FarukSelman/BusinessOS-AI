"""Grader-human agreement script: label parsing, Cohen's kappa and the committed CSV. No LLM."""
import pytest

from scripts.manual_review_agreement import DEFAULT, agreement, grader_label, human_label, load, main


def test_grader_label():
    assert grader_label("sonuç=answer (beklenen answer); GEÇTİ") == "G"
    assert grader_label("sonuç=answer (beklenen action); KALDI NO_ACTION,MISSING_TOOL") == "K"
    with pytest.raises(ValueError):
        grader_label("sonuç=answer")


def test_human_label():
    assert human_label(" g ") == "G" and human_label("K") == "K"
    with pytest.raises(ValueError):
        human_label("")


def test_kappa_known_values():
    perfect = agreement([("G", "G"), ("K", "K")])
    assert perfect["observed"] == 1 and perfect["kappa"] == pytest.approx(1)
    # textbook case: 20 GG, 5 GK, 10 KG, 15 KK -> po 0.7, pe 0.5, kappa 0.4
    pairs = [("G", "G")] * 20 + [("G", "K")] * 5 + [("K", "G")] * 10 + [("K", "K")] * 15
    a = agreement(pairs)
    assert a["observed"] == pytest.approx(0.7) and a["expected"] == pytest.approx(0.5)
    assert a["kappa"] == pytest.approx(0.4)
    assert a["matrix"] == {"G/G": 20, "G/K": 5, "K/G": 10, "K/K": 15}


def test_committed_review_csv():
    rows = load(DEFAULT)
    a = agreement([(grader_label(r["puanlayici_karari"]), human_label(r["insan_karari"])) for r in rows])
    assert a["n"] == 60 and a["agree"] == 58
    assert a["matrix"] == {"G/G": 46, "G/K": 0, "K/G": 2, "K/K": 12}
    assert a["kappa"] == pytest.approx(0.902, abs=0.001)


def test_main_prints_disagreements(capsys):
    assert main([str(DEFAULT)]) == 0
    out = capsys.readouterr().out
    assert "58/60" in out and "HAT-02 tekrar 2" in out and "RND-ERT-02 tekrar 3" in out
