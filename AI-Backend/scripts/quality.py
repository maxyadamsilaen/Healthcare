"""Advisory checks for synthetic.json only. Never imported by the service."""

import re


def evaluate(values):
    a, b, c, d, e = values

    def mentions(items, pattern):
        return bool(re.search(pattern, " ".join(items), re.I))

    def drug(x, name, status):
        return any(
            name in m["name"].lower() and m["status"] == status
            for m in x["medications"]
        )

    return {
        "positive_and_negation": mentions(a["symptoms"], "husten")
        and not mentions(a["symptoms"], "fieber"),
        "condition": any(
            "fieber" in item.lower() and re.search(r"38[.,]5", item)
            for item in a["follow_up_actions"]
        ),
        "stopped": drug(b, "amlodipin", "stopped"),
        "discussion": drug(b, "hct", "uncertain") and bool(b["uncertainty_flags"]),
        "relative": mentions(c["follow_up_actions"], "dienstag"),
        "possible_allergy": any(
            "penicillin" in item.lower()
            and re.search(
                "vermut|verdacht|unklar|nicht best|unbest|möglich", item, re.I
            )
            for item in d["allergies_or_warnings"]
        ),
        "conditional_followup": mentions(
            d["follow_up_actions"], "anhalt|fortbesteh|persist|wenn"
        ),
        "fragment": any(
            m["name"].lower().startswith("metf")
            and "metformin" not in m["name"].lower()
            and m["dose"] is None
            and m["status"] == "uncertain"
            for m in e["medications"]
        )
        and bool(e["uncertainty_flags"]),
    }
