"""
teacher_profile.py — Learn what THIS teacher prefers.  (New in version 3.)

Two sources, both optional:
  1. Setup: 10 short practice lessons (about 1 minute each, skippable). Each shows
     a synthetic class, an assignment, and the twin's suggested changes. The
     teacher answers "Agree" or "I'd change it" (which changes to drop or add,
     and an optional note).
  2. Everyday use: in tab 4, which suggested changes the teacher ticks or unticks.

How it is used — and how it is NOT used:
  * It never changes a prediction. The rules in assignments.py stay the same.
  * The app shows, next to each suggestion, how often this teacher accepted that
    kind of change before.
  * The teacher's notes and clear habits ("usually drops group work") are given to
    the AI as examples when it rewrites an assignment. This is "examples in the
    prompt", not retraining the AI.

Caution: the system copies the teacher's judgment. A new teacher's choices may
not yet be well calibrated, so preferences are shown, never applied silently.

Stored in teacher_profile.json on this computer (no student data in it).
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from assignments import Assignment

PROFILE_FILE = Path("teacher_profile.json")          # used when no teacher name is typed (as before)
PROFILE_DIR = Path("teacher_profiles")               # one file per teacher name
HABIT_MIN = 3          # a "habit" needs at least this many decisions about one kind of change
HABIT_SHARE = 0.75     # ...and the same answer at least this often

# 10 practice situations: (title, assignment, class profile, seed). Mixed subjects on purpose.
SETUP_LESSONS = [
    ("Equations, public class", Assignment("Equations worksheet", skills=["linear_equations"], difficulty=3,
                                            steps=3), "public", 101),
    ("Equations, second public class", Assignment("Equations worksheet", skills=["linear_equations"], difficulty=3,
                                              steps=3), "public", 102),
    ("Graphing homework online", Assignment("Graphing lines online homework", skills=["graphing_lines"],
                                            difficulty=3, steps=2, homework=True, requires_internet=True),
     "public", 103),
    ("Systems word problems", Assignment("Systems word problems", skills=["systems", "linear_equations"],
                                         difficulty=4, reading_load=4, steps=4, group_work=True), "public", 104),
    ("Integer warm-up, independent school", Assignment("Integer warm-up", skills=["integers"], difficulty=1, steps=1),
     "independent", 105),
    ("Exponents practice", Assignment("Exponents practice", skills=["exponents"], difficulty=3, steps=2,
                                      vocab_load=2), "public", 106),
    ("Engineering: bridge load lab", Assignment("Bridge load lab", subject="engineering", difficulty=3, steps=4,
                                                reading_load=3, vocab_load=4, math_demand=4), "public", 107),
    ("Computer science: loops", Assignment("Loops practice", subject="computer_science", difficulty=3, steps=3,
                                           vocab_load=4, math_demand=3), "public", 108),
    ("History: primary sources", Assignment("Primary source analysis", subject="history", difficulty=4, steps=3,
                                            reading_load=4, vocab_load=4), "public", 109),
    ("Science: lab report", Assignment("Lab report", subject="science", difficulty=3, steps=4, reading_load=3,
                                       vocab_load=3, math_demand=3, homework=True), "public", 110),
]


def _file(teacher: str) -> Path:
    """Each teacher's preferences live in their own file, so teachers sharing the app never mix."""
    name = "".join(c.lower() if c.isalnum() else "_" for c in teacher.strip()).strip("_")
    return PROFILE_DIR / f"{name}.json" if name else PROFILE_FILE


def load(teacher: str = "") -> dict:
    path = _file(teacher)
    if path.exists():
        try:
            d = json.loads(path.read_text())
            d.setdefault("setup", {})
            d.setdefault("choices", [])
            d.setdefault("skipped_setup", False)
            d["_teacher"] = teacher.strip()
            return d
        except json.JSONDecodeError:
            pass
    return {"setup": {}, "choices": [], "skipped_setup": False, "_teacher": teacher.strip()}


def save(profile: dict) -> None:
    path = _file(profile.get("_teacher", ""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(profile, indent=2))


def _decision(offered: list[dict], chosen_labels: list[str], extra: list[dict]) -> list[dict]:
    """offered/extra: [{change, setting}] → [{setting, change, accepted}]"""
    out = [dict(setting=o["setting"], change=o["change"], accepted=o["change"] in chosen_labels) for o in offered]
    out += [dict(setting=o["setting"], change=o["change"], accepted=True) for o in extra
            if o["change"] not in {x["change"] for x in offered}]
    return out


def record_setup(profile: dict, lesson: int, offered: list[dict], kept: list[str], added: list[dict],
                 note: str = "") -> dict:
    profile["setup"][str(lesson)] = dict(date=dt.date.today().isoformat(),
                                         decisions=_decision(offered, kept, added), note=note.strip())
    save(profile)
    return profile


def record_choice(profile: dict, assignment: str, offered: list[dict], chosen: list[str], added: list[dict],
                  note: str = "") -> dict:
    profile["choices"].append(dict(date=dt.datetime.now().isoformat(timespec="seconds"), assignment=assignment,
                                   decisions=_decision(offered, chosen, added), note=note.strip()))
    profile["choices"] = profile["choices"][-200:]
    save(profile)
    return profile


def _all_decisions(profile: dict) -> list[dict]:
    out = [d for les in profile["setup"].values() for d in les["decisions"]]
    return out + [d for c in profile["choices"] for d in c["decisions"]]


def kind(setting: str) -> str:
    """Group related settings: all misconception changes count as one kind."""
    return "misconception" if setting.startswith("misconception:") else setting


KIND_NAMES = {"scaffolded": "scaffolding", "worked_examples": "worked examples", "feedback": "feedback changes",
              "misconception": "misconception problems", "difficulty": "difficulty changes",
              "steps": "shorter problems", "reading_load": "simpler wording", "vocab_load": "defining terms",
              "math_demand": "lowering the math load", "group_work": "group-work changes",
              "homework": "moving homework into class", "requires_internet": "paper versions"}


def acceptance(profile: dict) -> dict[str, tuple[int, int]]:
    """{kind: (times accepted, times offered)}"""
    out: dict[str, list[int]] = {}
    for d in _all_decisions(profile):
        k = kind(d["setting"])
        a, n = out.get(k, [0, 0])
        out[k] = [a + bool(d["accepted"]), n + 1]
    return {k: (a, n) for k, (a, n) in out.items()}


def history_note(profile: dict, setting: str) -> str:
    a, n = acceptance(profile).get(kind(setting), (0, 0))
    return f"You accepted this kind of change {a} of {n} time(s) before." if n else ""


def notes_for_prompt(profile: dict) -> list[str]:
    """Short lines given to the AI when it rewrites (examples in the prompt)."""
    lines = []
    for k, (a, n) in acceptance(profile).items():
        if n >= HABIT_MIN and a / n >= HABIT_SHARE:
            lines.append(f"This teacher usually wants {KIND_NAMES.get(k, k)} ({a} of {n}).")
        elif n >= HABIT_MIN and (n - a) / n >= HABIT_SHARE:
            lines.append(f"This teacher usually does NOT want {KIND_NAMES.get(k, k)} ({n - a} of {n} declined).")
    notes = [les["note"] for les in profile["setup"].values() if les.get("note")]
    notes += [c["note"] for c in profile["choices"] if c.get("note")]
    lines += [f'Teacher note: "{n}"' for n in notes[-6:]]
    return lines


def setup_done(profile: dict) -> int:
    return len(profile["setup"])


def topic_key(topic: str) -> str:
    """'Solving Two-Step linear equations.' and 'solving two step linear equations' are the same topic."""
    return " ".join("".join(c if c.isalnum() else " " for c in topic.lower()).split())


def unique_topics(topics: list[str]) -> list[str]:
    """One spelling per topic (the hyphenated, lower-case one if there is a choice), in alphabetical order."""
    best: dict[str, str] = {}
    for t in topics:
        k = topic_key(t)
        if k and (k not in best or (-t.count("-"), sum(map(str.isupper, t))) <
                  (-best[k].count("-"), sum(map(str.isupper, best[k])))):
            best[k] = t
    return sorted(best.values(), key=str.lower)


def remove_topics(teacher: str, topics: list[str]) -> None:
    """Take topics (every spelling of them) off the teacher's "Already taught" list. Saved assignments keep theirs."""
    prof, gone = load(teacher), {topic_key(t) for t in topics}
    prof["prior_topics"] = [t for t in prof.get("prior_topics", []) if topic_key(t) not in gone]
    prof["prior_durations"] = {t: d for t, d in prof.get("prior_durations", {}).items() if topic_key(t) not in gone}
    save(prof)


def bank_topics(profile: dict, topics: list[str], assignment: str) -> None:
    """Topics the teacher CONFIRMED for an assignment (new Dec 17). They are added to the teacher's
    'Already taught' choices and kept in a topic bank with the assignment and date. Nothing the SI
    suggests is saved here unless the teacher confirmed it."""
    today = dt.date.today().isoformat()
    bank = profile.setdefault("topic_bank", [])
    for t in topics:
        t = t.strip()
        if t and not any(b["topic"].lower() == t.lower() and b["assignment"] == assignment for b in bank):
            bank.append({"topic": t, "assignment": assignment, "confirmed_on": today})
    known = profile.get("prior_topics", [])
    have = {topic_key(t) for t in known}                 # keep the spelling the teacher already has
    profile["prior_topics"] = unique_topics([*known, *(t.strip() for t in topics if topic_key(t) not in have)])
