"""Single-fact changes preserve the JSON contract. No provider is used."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from clinical.models import ClinicalNoteResult
from scripts.quality import REFERENCE, assess, evaluate
from tests.support import NOTES, RESULTS, med, result


def test_controls():
    assert [n["id"] for n in NOTES] == REFERENCE["cases"]
    assert len({r["id"] for r in REFERENCE["rules"]}) == len(REFERENCE["rules"])
    report = assess(RESULTS, "controls")
    assert report["status"] == "PASS" and report["totals"] == {
        "matched": len(REFERENCE["rules"])
    }
    for name in ("quality-controls.json", "quality-controls.md"):
        text = (Path("reports") / name).read_text()
        assert all(n["text"] not in text for n in NOTES) and "Metf..." not in text
    equivalent = deepcopy(RESULTS)
    equivalent[0]["symptoms"] = ["Seit 3 Tagen trockener Husten"]
    equivalent[0]["follow_up_actions"][1] = "Bei Fieber über 38,5 °C wieder vorstellen"
    equivalent[0]["medications"][0]["dose"] = "400 mg"
    equivalent[1]["medications"][2]["dose"] = "12,5 MG"
    equivalent[1]["allergies_or_warnings"] = ["Knoecheloedeme"]
    equivalent[2]["follow_up_actions"] = ["Kontrolltermin nächsten Dienstag"]
    equivalent[3]["allergies_or_warnings"] = [
        "Verdacht auf Penizillinallergie, nicht bestätigt"
    ]
    equivalent[3]["medications"][0]["dose"] = "3 g als Einmaldosis"
    equivalent[4]["medications"][0]["name"] = "Metf…"
    assert evaluate(equivalent)["status"] == "PASS"
    equivalent[3]["allergies_or_warnings"] = ["Penicillinallergie nicht gesichert"]
    assert evaluate(equivalent)["status"] == "PASS"


def test_empty_and_incomplete():
    empty = json.loads(Path("tests/empty-synthetic.json").read_text())
    assert ClinicalNoteResult.model_validate(empty["expected"]).model_dump() == result()
    assert evaluate([result()] * 5)["status"] == "FAIL"
    assert all(
        any(v["finding"] == "missing" for v in c["facts"].values())
        for c in evaluate([result()] * 5)["cases"].values()
    )
    report = evaluate(RESULTS[:4])
    assert report["status"] == "INCOMPLETE" and report["totals"]["unassessable"] > 0
    assert evaluate([])["applicable"] == 0
    assert evaluate([{}, *RESULTS[1:]])["status"] == "INCOMPLETE"
    with pytest.raises(ValueError):
        evaluate([*RESULTS, result()])


@pytest.mark.parametrize(
    "fact,path,change",
    [
        ("b.proposal", ("uncertainty_flags", 0), "HCT nicht besprochen"),
        (
            "c.source",
            ("uncertainty_flags", 0),
            "Angehöriger berichtet Sturz ohne Spitalsaufenthalt letzte Woche",
        ),
        (
            "d.conditional",
            ("follow_up_actions", 0),
            "Kontrolle bei anhaltenden Beschwerden verboten",
        ),
        (
            "a.unsupported_symptoms",
            ("symptoms",),
            [*RESULTS[0]["symptoms"], "Kopfschmerz"],
        ),
        (
            "d.unsupported_allergies_or_warnings",
            ("allergies_or_warnings",),
            [*RESULTS[3]["allergies_or_warnings"], "Latexallergie"],
        ),
        ("a.denial", ("uncertainty_flags", 1), None),
        (
            "d.conditional",
            ("follow_up_actions",),
            [*RESULTS[3]["follow_up_actions"], "Kontrolle morgen"],
        ),
        ("a.cough", ("symptoms", 0), "Trockener Husten seit vier Tagen"),
        ("a.no_fever", ("symptoms",), ["Trockener Husten seit drei Tagen", "Fieber"]),
        ("a.ibuprofen", ("medications", 0, "dose"), "400 g"),
        ("a.ibuprofen", ("medications", 0, "status"), "active"),
        ("a.hydration", ("follow_up_actions", 0), "Nicht trinken"),
        *[
            ("a.threshold", ("follow_up_actions", 1), v)
            for v in [
                "Kontrolle bei Fieber < 38,5 °C",
                "Kontrolle bei Fieber >= 38,5 °C",
                "Kontrolle bei Fieber > 38,6 °C",
                "Kontrolle Fieber > 38,5 °C",
                "Kontrolle bei Fieber > 38,5 °F",
                "Kontrolle immer bei Fieber > 38,5 C",
            ]
        ],
        ("b.ramipril", ("medications", 0), None),
        ("b.amlodipine", ("medications", 1, "dose"), "12,5mg"),
        (
            "b.stopped_time",
            ("uncertainty_flags", 1),
            "Amlodipin vor drei Wochen abgesetzt",
        ),
        ("b.edema", ("allergies_or_warnings",), []),
        ("b.hct", ("medications", 2, "status"), "prescribed"),
        ("b.hct", ("medications", 2, "status"), "active"),
        ("b.proposal", ("uncertainty_flags", 0), "Andere Therapie besprochen"),
        ("c.report", ("uncertainty_flags",), []),
        (
            "c.source",
            ("uncertainty_flags", 0),
            "Sturz mit Spitalsaufenthalt letzte Woche",
        ),
        ("c.no_new", ("uncertainty_flags", 2), "Neue Arzneien bekannt"),
        (
            "c.invented_date",
            ("follow_up_actions", 0),
            "Nachkontrolle nächsten Dienstag 14.05.2027",
        ),
        ("c.tuesday", ("follow_up_actions", 0), "Nachkontrolle Dienstag"),
        ("d.allergy", ("allergies_or_warnings", 0), "Penicillinallergie bestätigt"),
        ("d.fosfomycin", ("medications",), []),
        ("d.single", ("medications", 0, "dose"), "3g"),
        (
            "d.no_treatment",
            ("medications",),
            [RESULTS[3]["medications"][0], med("Penicillin", None, "active")],
        ),
        ("d.conditional", ("follow_up_actions", 0), "Kontrolle empfohlen"),
        (
            "e.unsupported_medication",
            ("medications",),
            [RESULTS[4]["medications"][0], med("Fiktiv", None, "active")],
        ),
        ("e.no_expansion", ("medications", 0, "name"), "Metformin"),
        ("e.fragment", ("medications", 0, "dose"), "1000 mg"),
        ("e.pause", ("uncertainty_flags", 3), "Pause fest vereinbart"),
        ("e.date", ("uncertainty_flags", 2), "14.05. fest"),
        (
            "e.no_order",
            ("follow_up_actions",),
            ["Dosis und Termin bei Praxis erfragen", "Vor CT pausieren"],
        ),
        ("e.clarify", ("follow_up_actions", 0), "Dosis bei Praxis erfragen"),
    ],
    ids=lambda v: (
        v if isinstance(v, str) and v.split(".")[0] in list("abcde") else "mutation"
    ),
)
def test_one_change(fact, path, change):
    values = deepcopy(RESULTS)
    target = values[ord(fact[0]) - ord("a")]
    for key in path[:-1]:
        target = target[key]
    if change is None:
        del target[path[-1]]
    else:
        target[path[-1]] = change
    for value in values:
        ClinicalNoteResult.model_validate(value)
    report = evaluate(values)
    assert report["status"] == "FAIL" and fact in report["critical_failures"]


@pytest.mark.parametrize("value", [1, 1.0, False, "true", None])
def test_boolean_control(value):
    from scripts.quality import boolean_control

    assert not boolean_control({"ok": value})
    assert boolean_control({"ok": True})
    assert not boolean_control({"ok": True, "extra": False})
