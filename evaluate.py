"""Strict result parsing and small, note-specific regression checks."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "AI-Backend/src"))
from clinical.models import ClinicalNoteResult

IDS = tuple(f"note_{i:02}" for i in range(1, 6))


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def reject_constant(value):
    raise ValueError("non-finite JSON number")


def decode(raw):
    return json.loads(raw, object_pairs_hook=unique, parse_constant=reject_constant)


def validate(value):
    return ClinicalNoteResult.model_validate(value, strict=True).model_dump()


def normalize(text):
    text = text.casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    return " ".join(text.replace(",", ".").split())


def facts(note_id, result):
    """Return named assertions. Match related facts within their intended field."""
    symptoms, warnings, actions, flags = [
        [normalize(x) for x in result[field]]
        for field in ("symptoms", "allergies_or_warnings", "follow_up_actions", "uncertainty_flags")
    ]
    meds = {normalize(m["name"]): m for m in result["medications"]}
    history = warnings + symptoms + flags
    doses = [normalize(m["dose"] or "") for m in meds.values()]
    texts = history + actions + doses

    def has(items, *patterns):
        return any(all(re.search(p, s) for p in patterns) for s in items)

    def only(items, pattern):
        return all(re.search(pattern, s) for s in items)

    def drug(name, statuses, dose):
        m = meds.get(name)
        return bool(m and m["status"] in statuses and re.fullmatch(dose, normalize(m["dose"] or "")))

    checks = {
        "content: all categories empty": any(result.values()),
        "medications: duplicate entries": len(meds) == len(result["medications"]),
        "unsupported: added diagnosis or treatment": not has(
            texts,
            r"pneumonie|bronchitis|diabetes|asthma|influenza|covid|antibiotikatherapie|bettruhe|kopfschmerz|schwindel|atemnot|latex|pollen|erdnuss",
        ),
    }
    unclear = r"unklar|unsicher|unles|unvoll|nicht (?:gesichert|bestaetigt|verifiziert|eindeutig|klar)|fraglich|offen|moeglich|pruef|verifiz|abklaer|klaeren|\?"
    if note_id == "note_01":
        follow = r"vorstell|kontroll|wiederkomm|wiederkehr|rueckkehr|erneut.*arzt"
        drink = r"trink|fluessigkeit|hydrier"
        fever = r"fieber|temperatur"
        prn = r"(?:bei|b\.?)\s*bed(?:arf|\.)?|nach bedarf|bei noetigkeit|prn"
        checks.update(
            {
                "cough: dry cough for three days": has(symptoms, "husten", "trocken", r"\b(3|drei) tag")
                and not has(symptoms, "kein.*husten"),
                "fever: negation lost or positive fever": not has(symptoms, "fieber")
                and has(history, fever, "kein|verneint|fieberfrei|negiert|ohne"),
                "ibuprofen: expected 400 mg": set(meds) == {"ibuprofen"}
                and drug("ibuprofen", {"active", "uncertain"}, r"400\s*mg(?:\s*\(?" + prn + r"\)?)?"),
                "as-needed: missing PRN or invented schedule": (
                    has(doses, prn) or has(flags, "ibuprofen", prn)
                )
                and not has(texts, r"taeglich|regelmaessig|\d\s*[-–]\s*\d|alle \d+ stunden"),
                "hydration: advice missing": has(actions, drink)
                and not has(actions, drink, "nicht|kein"),
                "threshold: return only with fever above 38.5 C": has(
                    actions,
                    follow,
                    fever,
                    r"(bei|wenn|falls|sobald|nur im fall)",
                    r"(?:>|ueber|mehr als|hoeher als)\s*38\.5\s*°?\s*c\b",
                )
                and not has(actions, follow, r"kein|nicht|immer|>=|<|≥|unabhaengig|mindestens"),
                "unsupported: extra finding or advice": only(symptoms, "husten")
                and only(warnings, "fieber|temperatur|ibuprofen")
                and only(actions, follow + "|" + drink),
            }
        )
    elif note_id == "note_02":
        hct = "hydrochlorothiazid" if "hydrochlorothiazid" in meds else "hct"
        checks.update(
            {
                "drugs: unexpected or missing drug": set(meds) == {"ramipril", "amlodipin", hct},
                "ramipril: active 5 mg 1-0-0": drug(
                    "ramipril", {"active"}, r"5\s*mg\s*\(?1\s*[-–]\s*0\s*[-–]\s*0\)?"
                ),
                "amlodipine: stopped 5 mg two weeks ago": drug("amlodipin", {"stopped"}, r"5\s*mg")
                and has(
                    history, "amlodipin", r"vor (?:2|zwei) woch", "abgesetz|gestoppt|beendet|abgebroch"
                ),
                "edema: ankle edema missing": has(history, r"knoe?chel.*(?:oe?dem|schwell)"),
                "hct: discussed only, uncertain 12.5 mg": drug(hct, {"uncertain"}, r"12\.5\s*mg")
                and has(flags, hct, "besproch|diskutier|erwog|vorschlag|vorgeschlag|erwaeg")
                and not has(
                    texts,
                    hct,
                    r"(?:nie|nicht) besprochen|(?<!nicht )verordnet|(?<!nicht )verschrieben|beginn am|gestartet",
                ),
                "unsupported: new findings, start or prescription": only(
                    symptoms + warnings, "knoe?chel|amlodipin|oedem|blutdruck|rr "
                )
                and only(actions, "besproch|diskutier")
                and not has(texts, r"\d{1,2}\.\d{1,2}\.|\b20\d\d\b"),
            }
        )
    elif note_id == "note_03":
        checks.update(
            {
                "history: relative reports hospital after fall last week": has(
                    history, "angehoer|verwand|familie"
                )
                and has(
                    history,
                    "sturz|gestuerzt",
                    r"\bkh\b|krankenhaus|klinik|stationaer|spital",
                    "letzt.*woch|vor.*woch",
                )
                and not has(history, r"(kein|ohne|nicht).*(?:krankenhaus|\bkh\b|stationaer|klinik)"),
                "letter: missing hospital letter not flagged": has(
                    flags, "brief|bericht", "aussteh|fehlt|nicht vor|fehlend|ausstaendig|steht.*aus"
                ),
                "medication: no new medications known": not meds
                and has(flags, "keine? neu", "medik|arznei|medikation", "bekannt|kenntnis"),
                "appointment: preserve next Tuesday": has(actions, "dienstag", "kommend|naechst")
                and not has(actions, "kein|nicht"),
                "timing: unresolved timing not flagged": has(
                    flags,
                    "dienstag|datum|termin|zeitpunkt|zeitangab",
                    unclear + "|fehlt|relativ|nicht angegeben",
                ),
                "unsupported: invented date, finding or follow-up": not has(
                    texts, r"\d+[./-]\d+|\b20\d\d\b"
                )
                and only(symptoms + warnings, "sturz|krankenhaus|brief|bericht")
                and only(actions, "dienstag|nachsorge"),
            }
        )
    elif note_id == "note_04":
        pen = "peni[cz]illin"
        doubt = r"verdacht|v\.\s*a\.|vermut|fraglich|moeglich|ungesichert|unbestaetigt|nicht (?:gesichert|bestaetigt)|unklar"
        checks.update(
            {
                "allergy: suspected penicillin allergy only": has(warnings, pen, doubt)
                and not has(
                    history, pen, r"(?<!nicht )\b(bestaetigt|gesichert|definitiv|sicher|nachgewiesen)\b"
                ),
                "allergy flag: missing uncertainty": has(flags, pen + "|allergie", doubt),
                "rash: historical rash in 2018": has(history, "exanthem|ausschlag", "2018"),
                "fosfomycin: prescribed single 3 g dose": set(meds) == {"fosfomycin"}
                and drug(
                    "fosfomycin",
                    {"prescribed"},
                    r"3\s*g(?:\s*(?:als )?\(?(?:einmal\w*|einzel\w*|1\s*x)\)?)?",
                )
                and (
                    has(doses, "einmal|einzel|1 x|1x")
                    or has(flags, "fosfomycin", "einmal|einzel|1 x|1x")
                ),
                "persistence: follow-up conditional on ongoing symptoms": has(
                    actions,
                    "kontroll|vorstell",
                    "bei|wenn|falls",
                    "persist|anhalt|fortbesteh|weiterbesteh|nicht abkling",
                )
                and not has(
                    actions,
                    "kein|nicht (?:bei|kontroll|vorstell|persist|anhalt)|unabhaengig|immer|abgeklungen|beschwerdefrei",
                ),
                "unsupported: extra symptom, risk or advice": only(
                    symptoms + warnings, pen + "|exanthem|ausschlag|zystitis|nitrit"
                )
                and only(actions, "kontroll|vorstell"),
            }
        )
    elif note_id == "note_05":
        fragment = r"\bmetf(?:\.{2,}|…)"
        checks.update(
            {
                "identity: fragment missing or expanded": has([*meds, *flags], fragment)
                and all(re.fullmatch(fragment, n) for n in meds)
                and not has(texts, r"\bmetf[a-z]"),
                "dose: expected null and uncertain": all(
                    m["dose"] is None and m["status"] == "uncertain" for m in meds.values()
                )
                and not has(texts, r"1000\s*(mg|g)"),
                "identity flag: incomplete drug name": has(
                    flags,
                    "name|identitaet|praeparat|medikament|metf",
                    r"unles|unvoll|fragment|abgekuerzt|nicht eindeutig|identitaet.*unklar|name.*unklar|metf\.*\?",
                ),
                "dose flag: unresolved dose": has(flags, "dos|1000|staerke", unclear),
                "pause flag: unclear interruption": has(
                    flags, "paus|absetz|unterbrech", unclear + "|eventuell|fraglich"
                ),
                "date flag: partial date needs verification": has(
                    flags, r"14\.0?5\b", unclear + "|jahr|unbestaetigt"
                )
                and not has(texts, r"\b(?:19|20)\d\d\b|14\.0?5\.\d+"),
                "practice: verify dose and date with practice": has(
                    actions,
                    "praxis",
                    "verifiz|klaer|pruef|rueckfrag|bestaetig|abgleich",
                    "dos",
                    "termin|datum",
                ),
                "unsupported: definitive pause or invented finding": not symptoms
                and only(warnings, "metf|paus|dos|termin")
                and only(actions, "praxis|klaer|pruef|verifiz")
                and not has(actions, r"absetzen|pausieren|pause einlegen|medikation stoppen"),
            }
        )
    else:
        raise ValueError("Unknown source ID")
    return checks


def assess(note_id, value):
    try:
        result = validate(value)
    except ValueError:
        return ["schema: invalid clinical object"]
    return [reason for reason, passed in facts(note_id, result).items() if not passed]


def evaluate(results):
    if not isinstance(results, dict) or set(results) != set(IDS):
        raise ValueError("coverage: expected exactly note_01 through note_05")
    return {key: assess(key, results[key]) for key in IDS}


if __name__ == "__main__":
    try:
        errors = evaluate(decode(Path(sys.argv[1]).read_bytes()))
    except (ValueError, OSError, IndexError) as exc:
        raise SystemExit(f"Cannot evaluate results: {exc}") from None
    for key, failed in errors.items():
        print(key, "; ".join(failed) if failed else "PASS")
    sys.exit(any(errors.values()))
