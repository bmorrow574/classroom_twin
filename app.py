"""
app.py — MIRROR, the classroom digital twin: the teacher app (Streamlit).

Run:   streamlit run app.py

1 · Assignment          upload a blank assignment; AI reads it and fills in the settings
                        automatically ("AI read this as ..."); fixing anything is optional
2 · Predictions         every synthetic student: predicted % correct with a likely range,
                        reasons and flags; 3D classroom colored by band; desk lookup; fairness check
3 · Change and re-test  change any setting by hand and compare before vs. after
4 · Suggestions and     the twin tries every change; the TEACHER ticks which to make; AI
    rewrite             rewrites the assignment; every problem is checked; Word download
5 · Versions and        should this assignment come in 1-4 versions? who gets which; seat
    seating             the class by version color or with preferential seating
6 · Teacher setup       10 short practice lessons so MIRROR learns your preferences (optional)
7 · Evidence checks     rate NAEP questions with AI; run the validation report

Sidebar (version 4): teacher → school type → subject → grade(s) and course →
this lesson (assignment type, time, taught yet). All students are synthetic,
with fictitious names marked "synthetic". The AI sees only the blank assignment
(and your optional answer key) — never student information.
"""

from __future__ import annotations

import copy
import re
import traceback
from dataclasses import replace
import shutil
from pathlib import Path

import time

import pandas as pd
from datetime import date
import streamlit as st

import hosting

hosting.use_data_dir()          # online only: work inside the storage-disk folder

import calibration as cal       # noqa: E402  (after use_data_dir on purpose)
import grouping
import main as samples
import math_check as mc
import mathtext as mt
import naep_rate
import reader
import school_scores
import recommender
import rewriter
import subjects
import teacher_profile as tp
from assignments import (ASSIGNMENT_TYPES, FEEDBACK, ITEM_TYPES, TAUGHT, TAUGHT_NAMES, Assignment,
                         compare_versions, equity_report, in_zone, load_approved, predict_class, predict_student)
from classroom import ChartMismatch, Classroom
from students import generate_class

VERSION = "4.0"
UPLOAD_DIR = Path("uploads")


def seating_chart_path() -> Path:
    """On your computer: seating_chart.csv as before. Online: one chart per teacher."""
    me = st.session_state.get("teacher", "").strip()
    if not hosting.HOSTED or not me:
        return Path("seating_chart.csv")
    slug = "".join(c.lower() if c.isalnum() else "_" for c in me).strip("_")
    return Path("seating_charts") / f"{slug}.csv"


SKILL_NAMES = {k: v[0] for k, v in cal.SKILLS.items()}
LIMIT_WAIT_S = 60                            # "all versions": wait this long once if the SI's per-minute limit is hit
MISC_NAMES = {k: mt.pretty(v[1]) for k, v in cal.MISCONCEPTIONS.items()}
LABELS = {**reader.LABELS, "graded": "Graded test or quiz", "glossary": "Word bank / glossary",
          "taught": "Has this topic been taught?"}
FEEDBACK_NAMES = {"none": "None", "end": "At the end (answer key)", "immediate": "Immediate (auto-check)"}
TYPE_NAMES = {"open": "Open response", "mc": "Multiple choice"}
LEVEL_RUBRICS = {"steps": reader.STEPS_RUBRIC, "vocab_load": reader.VOCAB_RUBRIC,
                 "math_demand": reader.MATH_DEMAND_RUBRIC}
PEAK = f"{cal.MODEL_WEIGHTS['best_success_rate']:.0%}"

st.set_page_config(page_title="MIRROR · Classroom Digital Twin", page_icon=":material/school:", layout="wide")

st.markdown("""
<style>
.mirror-head {border-bottom: 1px solid #D3E2E4; padding: 0.2rem 0 0.9rem 0; margin-bottom: 0.4rem;}
.mirror-head .word {font-family: Georgia, 'Source Serif Pro', serif; font-size: 2.3rem; font-weight: 700;
  letter-spacing: 0.14em; color: #0F3542; line-height: 1.1;}
.mirror-head .word span {color: #0E6E78;}
.mirror-head .sub {font-size: 1.02rem; color: #46606A; margin-top: 0.15rem;}
.mirror-chip {display: inline-block; padding: 0.12rem 0.6rem; border-radius: 999px; font-size: 0.85rem;
  font-weight: 600; color: white; margin-right: 0.35rem;}
.mirror-read {background: #EEF5F5; border-left: 4px solid #0E6E78; padding: 0.7rem 0.9rem; border-radius: 0.4rem;
  margin: 0.4rem 0 0.6rem 0;}
.mirror-small {color: #46606A; font-size: 0.9rem;}
</style>
""", unsafe_allow_html=True)

hosting.require_team_password(st)      # online: nothing below shows until the team password is typed
DEMO = hosting.is_demo(st)              # a demo visitor: no password, own uploads only, limited SI uses
if DEMO:
    UPLOAD_DIR = Path("uploads") / "demo"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def yes_no(v: bool) -> str:
    return "Yes" if v else "No"


def as_settings(a: Assignment) -> dict:
    return {k: v for k, v in vars(a).items() if k != "name"}


def describe(a: Assignment) -> str:
    return reader.summary_line(as_settings(a))


def library() -> dict[str, Assignment]:
    """This teacher's lesson bank first (plus saved assignments with no teacher), then the built-in samples."""
    items = {}
    me = st.session_state.get("teacher", "").strip()
    for a in load_approved():
        if a.teacher == me or (not a.teacher and not DEMO):
            items[a.name] = a
    if DEMO:                                       # demo visitors work only with what they upload
        return items
    for a in [samples.ORIGINAL, samples.REVISED] + samples.OTHER_ASSIGNMENTS:
        items.setdefault(a.name, a)
    return items


def build_room(students, n):
    room = Classroom(n_desks=max(20, n))
    chart = seating_chart_path()
    if chart.exists():
        try:
            room.seat_from_chart(students, chart)
            return room
        except (ChartMismatch, ValueError):
            pass
    room.seat_students(students)
    return room


def chip(color: str, hexcode: str) -> str:
    return f'<span class="mirror-chip" style="background:{hexcode}">{color}</span>'


def nice_table(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({
        "Student (synthetic)": df["name"],
        "Grade": df["grade"],
        "Desk": df["desk"],
        "Flags": df["flags"],
        "Predicted correct": (df["pct_correct"] * 100).round(0).astype(int).astype(str) + "%",
    })
    if "pct_low" in df:
        out["Likely range"] = ((df["pct_low"] * 100).round(0).astype(int).astype(str) + "–"
                               + (df["pct_high"] * 100).round(0).astype(int).astype(str) + "%")
    out["Points from 80%"] = df["expected_gain"].abs()
    out["Why"] = df["why"]
    return out


def summary_metrics(df: pd.DataFrame, before: pd.DataFrame | None = None):
    def m(d):
        out = dict(correct=d["pct_correct"].mean() * 100, zone=in_zone(d).mean() * 100,
                   below=(d["pct_correct"] < cal.assume("green_from")).mean() * 100,
                   above=(d["pct_correct"] > cal.assume("blue_from")).mean() * 100)
        if "pct_low" in d:
            out.update(low=d["pct_low"].mean() * 100, high=d["pct_high"].mean() * 100)
        return out
    now = m(df)
    old = m(before) if before is not None else None

    def delta(k, fmt):
        return None if old is None else fmt.format(now[k] - old[k])
    c = st.columns(4)
    c[0].metric("Predicted correct (class)", f"{now['correct']:.0f}%", delta("correct", "{:+.0f} pts"),
                help=(f"Likely range {now['low']:.0f}–{now['high']:.0f}%. " if "low" in now else "")
                + "The range comes from drawing every sourced value from its published range.")
    c[1].metric(f"In the {round(100 * cal.assume('green_from'))}–{round(100 * cal.assume('blue_from'))}% zone", f"{now['zone']:.0f}%", delta("zone", "{:+.0f} pts"),
                help="Students predicted near the 80% success target (Rosenshine, 2012).")
    c[2].metric(f"Below {round(100 * cal.assume('green_from'))}%", f"{now['below']:.0f}%", delta("below", "{:+.0f} pts"))
    c[3].metric(f"Above {round(100 * cal.assume('blue_from'))}%", f"{now['above']:.0f}%", delta("above", "{:+.0f} pts"))


def setting_widget(setting: str, value, key: str, label: str | None = None, subject: str = "math"):
    """One input for one setting."""
    label = label or LABELS[setting]
    if setting == "skills":
        return st.multiselect(label, list(cal.SKILLS), default=value or [], key=key,
                              format_func=lambda k: SKILL_NAMES[k])
    if setting == "targets_misconceptions":
        return st.multiselect(label, list(cal.MISCONCEPTIONS), default=value or [], key=key,
                              format_func=lambda k: MISC_NAMES[k])
    if setting == "difficulty":
        rub = reader.difficulty_rubric(subject)
        return st.selectbox(label, [1, 2, 3, 4, 5], index=(value or 3) - 1, key=key,
                            format_func=lambda k: f"{k} — {rub[k]}")
    if setting in LEVEL_RUBRICS:
        rub = LEVEL_RUBRICS[setting]
        return st.selectbox(label, [1, 2, 3, 4, 5], index=(value or 1) - 1, key=key,
                            format_func=lambda k: f"{k} — {rub[k]}")
    if setting == "reading_load":
        return st.selectbox(label, [1, 2, 3, 4, 5], index=(value or 2) - 1, key=key)
    if setting == "feedback":
        return st.selectbox(label, FEEDBACK, index=FEEDBACK.index(value) if value in FEEDBACK else 0,
                            key=key, format_func=FEEDBACK_NAMES.get)
    if setting == "taught":
        return st.selectbox(label, TAUGHT, index=TAUGHT.index(value) if value in TAUGHT else 2,
                            key=key, format_func=TAUGHT_NAMES.get)
    if setting == "item_type":
        return st.selectbox(label, ITEM_TYPES, index=ITEM_TYPES.index(value) if value in ITEM_TYPES else 0,
                            key=key, format_func=TYPE_NAMES.get)
    return st.toggle(label, bool(value), key=key)


def settings_form_fields(subject: str, values: dict, key: str) -> dict:
    """All settings for one subject, laid out in three columns. Returns new values."""
    pk = subjects.pack(subject)
    out = {"subject": subject, "grade": values.get("grade", cal.DEFAULT_GRADE)}
    c1, c2, c3 = st.columns(3)
    with c1:
        if pk["skill_layer"]:
            out["skills"] = setting_widget("skills", values.get("skills"), f"{key}_skills")
        out["difficulty"] = setting_widget("difficulty", values.get("difficulty"), f"{key}_diff", subject=subject)
        out["steps"] = setting_widget("steps", values.get("steps"), f"{key}_steps")
        out["reading_load"] = setting_widget("reading_load", values.get("reading_load"), f"{key}_rl")
        out["vocab_load"] = setting_widget("vocab_load", values.get("vocab_load"), f"{key}_vocab")
        if not pk["math_is_the_subject"]:
            out["math_demand"] = setting_widget("math_demand", values.get("math_demand"), f"{key}_md")
    with c2:
        for s in ("scaffolded", "worked_examples", "group_work", "glossary", "graded", "homework",
                  "requires_internet"):
            out[s] = setting_widget(s, values.get(s), f"{key}_{s}")
    with c3:
        out["taught"] = setting_widget("taught", values.get("taught", "taught"), f"{key}_taught")
        out["feedback"] = setting_widget("feedback", values.get("feedback"), f"{key}_fb")
        out["item_type"] = setting_widget("item_type", values.get("item_type"), f"{key}_type")
        if pk["skill_layer"]:
            out["targets_misconceptions"] = setting_widget("targets_misconceptions",
                                                           values.get("targets_misconceptions"), f"{key}_misc")
    return out


def ask_ai():
    return st.session_state.get("ask_ai") or reader.make_ai_caller()


def save_assignment(a: Assignment, text: str | None = None, flash: str = ""):
    reader.APPROVED_DIR.mkdir(exist_ok=True)
    a.to_json(reader.APPROVED_DIR / f"{reader._slug(a.name)}.json")
    if text:
        (reader.APPROVED_DIR / f"{reader._slug(a.name)}.source.txt").write_text(text)
    st.session_state["pending_select"] = a.name
    st.session_state["flash"] = flash or f"Saved “{a.name}”. It now appears in every assignment list."
    st.rerun()


def _save_topics(lr: dict, chosen: list[str]) -> None:
    """Save the topics the teacher confirmed: with the assignment, and in the teacher's topic bank."""
    tps = lr.get("topics") or {"suggested": [], "dropped": 0}
    tps = dict(tps, confirmed=list(dict.fromkeys(c.strip() for c in chosen if c.strip())),
               confirmed_on=date.today().isoformat())
    reader.save_topics(lr["name"], tps)
    lr["topics"] = tps
    me = st.session_state.get("teacher", "").strip()
    if me and not DEMO:
        prof = tp.load(me)
        tp.bank_topics(prof, tps["confirmed"], lr["name"])
        tp.save(prof)
        st.session_state["flash"] = (f"Saved {len(tps['confirmed'])} topic(s) for “{lr['name']}”. They are now in your "
                                     "“Already taught” list in the sidebar.")
    else:
        st.session_state["flash"] = f"Saved {len(tps['confirmed'])} topic(s) with “{lr['name']}”."


def topics_panel(lr: dict) -> None:
    """Tab 1, after reading: the SI's topics for the teacher to confirm (listed when the teacher asks)."""
    if not lr.get("topics"):
        st.markdown("##### Topics in this assignment")
        if st.button("Find the topics in this assignment", key=f"find_topics_{reader._slug(lr['name'])}"):
            with st.spinner("Listing the topics (one SI call; every topic checked against the page)…"):
                try:
                    res = lr["result"]
                    lr["topics"] = reader.extract_topics(res["text"], ask_ai(), res.get("subject", "math"),
                                                         int(res.get("grade", 9)))
                    reader.save_topics(lr["name"], lr["topics"])
                except Exception as e:      # noqa: BLE001
                    st.error(f"The topics could not be listed right now: {e}")
                    return
            st.rerun()
        st.caption("Optional. The SI lists the topics; you confirm them, and they are added to your “Already "
                   "taught” list.")
        return
    tps = lr.get("topics") or {"suggested": [], "dropped": 0, "confirmed": []}
    options = [t["topic"] for t in tps["suggested"]]
    st.markdown("##### Topics in this assignment")
    if tps.get("confirmed"):
        st.success("Confirmed: " + "; ".join(tps["confirmed"]) + f" ({tps.get('confirmed_on', '')}).")
    if options:
        st.caption("Found by the SI. Each one is backed by a quote the program found in the assignment"
                   + (f" ({tps['dropped']} without a real quote were dropped)" if tps.get("dropped") else "")
                   + ". Nothing is saved until you confirm it. You can also type a topic the SI missed.")
    else:
        st.caption("The SI found no topic it could back with a quote from the assignment. You can type your own.")
    key = f"topics_sel_{reader._slug(lr['name'])}"
    chosen = st.multiselect("Select the topics this assignment covers", options + [c for c in tps.get("confirmed", [])
                                                                                   if c not in options],
                            default=[c for c in tps.get("confirmed", [])], key=key, accept_new_options=True,
                            placeholder="Pick from the list, or type a topic and press Enter")
    c1, c2 = st.columns(2)
    if c1.button("Confirm all topics in the assignment", key=f"{key}_all", type="primary", disabled=not options):
        _save_topics(lr, options + [c for c in chosen if c not in options])
        st.rerun()
    if c2.button("Confirm selected topics", key=f"{key}_sel", disabled=not chosen):
        _save_topics(lr, chosen)
        st.rerun()
    if tps["suggested"]:
        with st.expander("Where each topic appears in the assignment"):
            st.dataframe(pd.DataFrame([{"Topic": t["topic"], "Quote from the assignment": t["quote"]}
                                       for t in tps["suggested"]]), hide_index=True, width="stretch")


def _safe(f):
    """Run f; on any error, log it and return None (for optional extras like the topic list)."""
    try:
        return f()
    except Exception:              # noqa: BLE001
        traceback.print_exc()
        return None


def compare_panel(cmp: dict | None, flags: list[str]) -> None:
    """How the assignment, answer key and teacher notes compare (tab 1, after reading)."""
    st.markdown("##### How your assignment, answer key and notes compare")
    checked = bool(cmp) and (bool(cmp["problems"]) or bool(cmp["terms"]) or bool(cmp["skills_in_notes"]))
    if flags:
        st.warning("\n".join(f"- {f}" for f in flags))
    elif checked:
        st.success("Nothing missing or worded differently was found between your documents."
                   + (f" {len(cmp['problems'])} problem(s) were matched with an answer in your key. This checks that "
                      "the answers are there, not that they are right." if cmp["problems"] else ""))
    elif cmp:
        st.info("Nothing could be compared this time: none of the SI's quotes matched your documents, so there is no "
                "result either way. You can run the comparison again.")
    if not cmp:
        return
    st.caption("Every item below is backed by quotes the program found in the documents. Anything the SI could not "
               "back with a real quote was dropped" + (f" ({cmp['dropped']} dropped)" if cmp.get("dropped") else "")
               + ". These are notes for you: they don't change the predicted percentages.")
    if not checked:
        return
    with st.expander("Details"):
        if cmp.get("has_notes"):
            nr, ar = cmp.get("notes_reading") or {}, cmp.get("assignment_reading") or {}
            nv = cmp.get("notes_vocab")
            st.markdown(f"**Reading level** (computed by the program): notes about grade "
                        f"{nr.get('grade_level', '?')}, assignment about grade {ar.get('grade_level', '?')}.  \n"
                        f"**Technical vocabulary of the notes** (SI, 1-5): "
                        + (f"{nv['value']}, hardest phrase “{nv['quote']}”"
                           + ("" if nv.get("agree", True) else f" (the two reads said {nv['values'][0]} and "
                              f"{nv['values'][1]})") if nv else "no rating could be backed by a quote"))
            if cmp["terms"]:
                kind = {"same": "Same word", "different": "Different word", "missing": "Not in notes"}
                st.dataframe(pd.DataFrame([{"Assignment says": t["term"], "Your notes say": t["notes_term"] or "—",
                                            "Match": kind[t["kind"]], "Quote from assignment": t["assignment_quote"],
                                            "Quote from notes": t["notes_quote"]} for t in cmp["terms"]]),
                             hide_index=True, width="stretch")
            if cmp["skills_in_notes"]:
                st.dataframe(pd.DataFrame([{"Skill the assignment uses": cal.SKILLS[k][0],
                                            "Where your notes teach it": q or "Not found in your notes"}
                                           for k, q in cmp["skills_in_notes"].items()]),
                             hide_index=True, width="stretch")
        if cmp.get("has_key") and cmp["problems"]:
            st.dataframe(pd.DataFrame([{"Problem": p["label"], "Quote from assignment": p["assignment_quote"],
                                        "Answer in your key": p["key_quote"] or "No answer found"}
                                       for p in cmp["problems"]]), hide_index=True, width="stretch")


def key_check_panel(rows: list[dict] | None) -> None:
    """Tab 1, right after reading: the program solves the assignment's equations and checks the teacher's key."""
    if not rows:
        return
    st.markdown("##### Your answer key, checked by algebra")
    wrong = reader.key_check_flags(rows)
    right, unread = [r for r in rows if r["status"] == "match"], [r for r in rows if r["status"] == "not found"]
    if wrong:
        st.warning("Please check your key:\n\n" + "\n".join(f"- {w}" for w in wrong))
    if right:
        st.success(f"{len(right)} answer(s) in your key agree with MIRROR's own solution.")
    st.caption("MIRROR solves each equation itself; the SI isn't used for this check. It covers equations with one "
               "unknown, not word problems or graphs. If your key is handwritten, a difference can also mean the "
               "handwriting was misread."
               + (" No readable answer was found for problem(s) " + ", ".join(r["label"] for r in unread) + "."
                  if unread else ""))
    with st.expander("See every answer that was checked"):
        st.dataframe(pd.DataFrame([{"Problem": r["label"], "Equation": mt.pretty(r["equation"]),
                                    "Your key says": mt.pretty(" and ".join(r["found"])) or "—",
                                    "Solving it gives": mt.pretty(r["solution"]),
                                    "Result": {"match": "Agrees", "differs": "Please check",
                                               "not found": "Not found in the key"}[r["status"]]} for r in rows]),
                     hide_index=True, width="stretch")


def privacy_ok(key: str, rewrite: bool = False) -> bool:
    """Red warning before anything is uploaded to the SI. True once the teacher ticks the box."""
    first = ("**Before you rewrite: the assignment, your key, your notes and anything you typed are sent to the SI.**"
             if rewrite else "**Before you upload: this file is sent to the SI.**")
    st.error(first + " Remove every student name, teacher name, "
             "school name, and any other information that identifies a person or a school (ID numbers, email "
             "addresses, phone numbers, class periods with names, student work).", icon="🛑")
    return st.checkbox("I checked: no personal or school-identifying information is in what I'm "
                       + ("sending." if rewrite else "uploading."),
                       key=f"privacy_{key}")


# ---------------------------------------------------------------------------
# The rewrite panel (used in tab 4 and for each version in tab 5)
# ---------------------------------------------------------------------------

def nothing_helps(students, a: Assignment, goal: str) -> str:
    """Said when no change MIRROR can suggest improves the chosen goal. That doesn't mean the assignment fits."""
    pct = [predict_student(s, a).pct_correct for s in students]
    lo, hi, avg = cal.assume("green_from"), cal.assume("blue_from"), sum(pct) / len(pct)
    zone = f"{round(100 * lo)}–{round(100 * hi)}% zone"
    inside = sum(lo <= p <= hi for p in pct)
    first = {"reach": f"None of the changes MIRROR can suggest moves more students into the {zone}. ",
             "average": "None of the changes MIRROR can suggest brings this class closer to 80% correct. ",
             "lowest5": "None of the changes MIRROR can suggest brings the 5 students farthest from 80% closer. "}[goal]
    now = f"Right now {inside} of {len(pct)} students {'is' if inside == 1 else 'are'} in the {zone}, and the class average is {avg:.0%} correct. "
    if avg < lo:
        return first + now + ("This assignment may be too hard for this class. Try another goal, or choose an easier "
                              "assignment.")
    if avg > hi:
        return first + now + ("This assignment may be too easy for this class. Try another goal, or choose a harder "
                              "assignment.")
    if inside * 2 < len(pct):
        return first + now + ("The average is about right, but the students are spread widely: some will find it too "
                              "hard and others too easy.")
    return first + now + "The assignment fits most of this class as it is."


def rewrite_sig(base: Assignment, changes: list[str], version_label: str = "", extra_note: str = "") -> tuple:
    """What a rewrite was made from. If any of it changes, the old rewrite no longer counts."""
    return (base.name, tuple(changes), version_label, extra_note)


def run_rewrite(base: Assignment, changes: list[str], key: str, version_label: str = "",
                offered: list[dict] | None = None, extra_note: str = "") -> str:
    """SI rewrite, three SI solutions and the program's checks. Keeps the result for rewrite_panel; returns "" or a
    message for the teacher. Student names are never sent."""
    profile = tp.load(st.session_state.get("teacher", ""))
    notes = tp.notes_for_prompt(profile) + ([f'Teacher note: "{extra_note}"'] if extra_note.strip() else [])
    if offered is not None:
        tp.record_choice(profile, base.name, offered, changes, [], extra_note)
    try:
        res = rewriter.check_rewrite(reader.source_text(base.name), base.subject, changes, ask_ai(),
                                     reader.key_text(base.name), notes,
                                     f"{version_label} version" if version_label else "", base.grade,
                                     base.language, with_prior(reader.notes_text(base.name)))
    except (reader.ReaderError, rewriter.RewriteError) as e:
        return str(e)
    except Exception as e:              # noqa: BLE001 — network problems, API errors, unexpected replies
        traceback.print_exc()               # full details in the Terminal window
        return f"Something went wrong ({type(e).__name__}: {e}). The full details are in the Terminal window."
    if version_label:                       # every version carries the same title, so none looks different
        same = st.session_state.setdefault("version_titles", {})
        res["rewrite"]["title"] = same.setdefault(base.name, res["rewrite"]["title"])
    tries = st.session_state.setdefault("rewrite_tries", {})
    n = tries[(base.name, version_label)] = tries.get((base.name, version_label), 0) + 1
    st.session_state[f"rw_{key}"] = dict(sig=rewrite_sig(base, changes, version_label, extra_note), res=res, n=n,
                                         title=rewriter.rewrite_title(base.name, n, version_label))
    hosting.demo_spend_si(st)
    return ""


def arrange_seats(base: Assignment, choice: str, group_of: dict | None, colors: list[str]):
    """(students, room) in the seats the teacher picked at the bottom of tab 5."""
    seated = copy.deepcopy(students)
    room = build_room(seated, n_students)
    if choice.startswith("Sit together") and group_of:
        room.seat_in_groups(seated, group_of, colors)
    elif choice.startswith("Preferential"):
        df = predict_class(seated, base, with_range=False)
        room.seat_front_first(seated, dict(zip(df["student_id"], df["expected_gain"])))
    return seated, room


def all_versions_panel(base: Assignment, opt: dict, k_use: int, seat_choice: str) -> None:
    """Tab 5: rewrite every version with one button. Not in the demo, where each rewrite uses one of three SI uses."""
    todo = [v for v in opt["versions"] if v["plan"]]
    if DEMO or len(todo) < 2 or reader.source_text(base.name) is None:
        return
    st.markdown("#### Rewrite every version at once")
    others = [v["color"] for v in opt["versions"] if not v["plan"]]
    st.caption(f"Makes the {', '.join(v['color'] for v in todo)} versions one after another "
               f"(about {4 * len(todo)} SI requests; usually a minute or two, longer if the SI is busy)."
               + (f" {', '.join(others)} uses the assignment you uploaded, so it needs no rewrite." if others else ""))
    ok = privacy_ok(f"t5all_{reader._slug(base.name)}", rewrite=True)

    def spec(v):
        return [p["change"] for p in v["plan"]], version_key(base, k_use, v["color"]), v["color"]

    def done(v):
        ch, key, color = spec(v)
        got = st.session_state.get(f"rw_{key}")
        return bool(got) and got["sig"] == rewrite_sig(base, ch, color)

    missing = [v for v in todo if not done(v)]
    label = ("Rewrite all versions again" if not missing else "Rewrite all versions" if len(missing) == len(todo)
             else "Rewrite the missing versions: " + ", ".join(v["color"] for v in missing))
    if st.button(label, type="primary", disabled=not ok, key=f"t5all_go_{reader._slug(base.name)}_{k_use}") and ok:
        failed, waited, bar = [], False, st.progress(0.0)
        batch = missing or todo
        for i, v in enumerate(batch):
            bar.progress(i / len(batch), f"Rewriting and checking the {v['color']} version ({i + 1} of {len(batch)})…")
            error = run_rewrite(base, *spec(v))
            if error and "use limit" in error and not waited:       # often a per-minute limit: wait it out once
                waited = True
                bar.progress(i / len(batch), "The SI's free limit was reached. Waiting one minute, then trying again…")
                time.sleep(LIMIT_WAIT_S)
                error = run_rewrite(base, *spec(v))
            if error:
                failed.append(v["color"])
                st.error(f"{v['color']}: {error}")
                if "use limit" in error or "busy or unavailable" in error:      # don't keep the teacher waiting
                    failed += [x["color"] for x in batch[i + 1:]]
                    break
        bar.empty()
        if failed:
            st.warning("Not made yet: " + ", ".join(failed) + ". The finished versions are kept. Press the button again "
                       "in a few minutes to make only the missing ones.")
    if not ok:
        st.caption("Tick the box under the red warning to rewrite.")
    if all(done(v) for v in todo):
        st.success("Every version is ready. Open each one below, check it, and tick its box. Then download them all "
                   "together under the versions.")


def version_key(base: Assignment, k_use: int, color: str) -> str:
    return f"t5_{reader._slug(base.name)}_{k_use}_{color}"


def all_versions_download(base: Assignment, opt: dict, k_use: int, seated: list, seat_choice: str) -> None:
    """Under the versions: the list of who gets what, and every rewrite in one .zip once each one is confirmed."""
    if DEMO or k_use < 2:
        return
    ready, waiting, rows = [], [], []
    for v in opt["versions"]:
        got = st.session_state.get("rw_" + version_key(base, k_use, v["color"])) if v["plan"] else None
        changes = [p["change"] for p in v["plan"]]
        if got and got["sig"] != rewrite_sig(base, changes, v["color"]):
            got = None
        if v["plan"]:
            if got and st.session_state.get(f"{version_key(base, k_use, v['color'])}_confirm_{got['n']}"):
                ready.append((v["color"], got))
            else:
                waiting.append(v["color"] + (" (not made yet)" if not got else " (not confirmed yet)"))
        paper = (got["title"] if got else f"the {v['color']} rewrite (not made yet)") if v["plan"] else \
            f"“{base.name}”, the assignment you uploaded"
        rows.append(dict(color=v["color"], paper=paper, students=desk_list(v["students"], seated)))
    listing = rewriter.who_gets_docx(base.name, rows, "together by version color" if seat_choice.startswith("Sit")
                                     else "students farthest from 80% at the front" if seat_choice.startswith("Pref")
                                     else "the current seating chart")
    lname = rewriter.file_name(f"{base.name} - Who gets which version")
    st.markdown("#### Download for class")
    c1, c2 = st.columns(2)
    if any(v["plan"] for v in opt["versions"]):
        files = [(rewriter.file_name(g["title"]),
                  rewriter.build_docx(g["res"]["rewrite"], g["res"]["checks"], color, g["title"])) for color, g in ready] if not waiting else []
        c1.download_button("Download all versions and the list (.zip)", rewriter.bundle(files + [(lname, listing)]),
                           file_name=rewriter.file_name(f"{base.name} - All versions").replace(".docx", ".zip"),
                           mime="application/zip", type="primary", disabled=bool(waiting), key=f"t5zip_{k_use}",
                           on_click=lambda: [rewriter.log_download(base.name, g["res"], color, True)
                                             for color, g in ready])
        if waiting:
            c1.caption("Unlocks when every rewrite is made, and its “I read the new assignment” box is ticked. Still "
                       "waiting for: " + ", ".join(waiting) + ".")
    c2.download_button("Download only the list (.docx)", listing, file_name=lname, key=f"t5list_{k_use}",
                       mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    c2.caption("Which version goes to which desk, in the seats chosen under “Seating for this assignment”.")


def desk_list(ids: list[str], seated: list) -> list[tuple[int, str]]:
    """[(desk number, name)] in desk order."""
    return sorted((s.desk_number, s.name) for s in seated if s.student_id in set(ids))


def rewrite_panel(base: Assignment, changes: list[str], key: str, version_label: str = "",
                  offered: list[dict] | None = None, extra_note: str = ""):
    """AI rewrite → 3 AI solves + program check → flags → confirm → Word download."""
    src = reader.source_text(base.name)
    if src is None:
        st.info("This is a built-in sample with no assignment text, so it can't be rewritten. Upload an "
                "assignment in **1 · Assignment** to rewrite it.")
        return
    teacher_key = reader.key_text(base.name)
    lesson_notes = reader.notes_text(base.name)
    ok = privacy_ok(f"{key}_rw", rewrite=True)      # always: no rewrite, upload or re-check until the box is ticked
    if not teacher_key and not DEMO:
        up_key = st.file_uploader("Your answer key for the original (optional). If you add one, the SI keeps your "
                                  "answers and any difference is flagged.", type=["pdf", "docx", "png", "jpg", "jpeg", "txt"],
                                  key=f"{key}_keyup")
        if up_key is not None and st.button("Use this answer key", key=f"{key}_keybtn", disabled=not ok):
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            path = UPLOAD_DIR / f"key_{Path(up_key.name).name}"
            path.write_bytes(up_key.getvalue())
            try:
                text, _ = reader.get_text(path, ask_ai(), handwriting=True)
                reader.save_key_text(base.name, text)
                st.rerun()
            except Exception as e:      # noqa: BLE001 — show any reading problem to the teacher
                st.error(f"Could not read the answer key: {e}")
    elif teacher_key:
        st.caption("Using your answer key for this assignment.")

    if not lesson_notes and not DEMO:
        up_notes = st.file_uploader("Your notes for this lesson (optional). The SI keeps the rewrite consistent "
                                    "with them.", type=["pdf", "docx", "png", "jpg", "jpeg", "txt"],
                                    key=f"{key}_notesup")
        if up_notes is not None and st.button("Use these notes", key=f"{key}_notesbtn", disabled=not ok):
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            path = UPLOAD_DIR / f"notes_{Path(up_notes.name).name}"
            path.write_bytes(up_notes.getvalue())
            try:
                text, _ = reader.get_text(path, ask_ai(), handwriting=True)
                reader.save_notes_text(base.name, text)
                st.rerun()
            except Exception as e:      # noqa: BLE001 — show any reading problem to the teacher
                st.error(f"Could not read your notes: {e}")
    elif lesson_notes:
        st.caption("Using your lesson notes for this assignment.")

    w = subjects.words(base.subject)
    run_key = f"rw_{key}"
    sig = rewrite_sig(base, changes, version_label, extra_note)
    if DEMO:
        st.caption(f"Demo: a rewrite uses 1 SI use. You have {hosting.demo_uses_left(st)} left.")
    if st.button(f"Rewrite with SI and check every {w['item']}", type="primary", key=f"{key}_go",
                 disabled=not changes or not ok) and ok and hosting.demo_can_use_si(st):
        with st.spinner(f"Rewriting, then {w['check_message']}…"):
            error = run_rewrite(base, changes, key, version_label, offered, extra_note)
        if error:
            st.error(error)
    if not changes:
        st.caption("Tick at least one change to rewrite.")
    elif not ok:
        st.caption("Tick the box under the red warning to rewrite.")

    got = st.session_state.get(run_key)
    if not got:
        return
    if got["sig"] != sig:
        st.info("The chosen changes are different from the last rewrite. Press the button again to rewrite.")
        return
    res = got["res"]
    rw, checks, counts = res["rewrite"], res["checks"], res["counts"]
    st.markdown("##### " + re.sub(r"([\\`*_\[\]$#~])", r"\\\1", got["title"]))
    c = st.columns(3)
    c[0].metric("Checked and agreed", counts["ok"])
    c[1].metric("Flagged", counts["flag"])
    c[2].metric("Open-ended (you check)", counts["teacher"])
    if counts["flag"]:
        st.warning(f"{counts['flag']} {w['item']}(s) were flagged. Fix them below, or rewrite again.")
    if rw.get("spelling"):
        st.warning("Possible spelling errors (words no dictionary knows that weren't in the original): "
                   + ", ".join(rw["spelling"]) + ". Names and capitalized words aren't checked.")
    elif rw.get("spelling_note"):
        st.caption(rw["spelling_note"])
    if rw.get("grids_original"):
        if rw.get("grids_revised", 0) < rw["grids_original"]:
            st.warning(f"The original has {rw['grids_original']} graph grid(s); this version has only "
                       f"{rw.get('grids_revised', 0)}. Rewrite again, or add grids before handing it out.")
        else:
            st.caption(f"Graph grids: {rw['grids_original']} in the original, {rw['grids_revised']} in this version.")

    show = mt.pretty if w["algebra"] else str
    table = pd.DataFrame([{"#": x["id"], w["Item"]: show(x["text"]), "Answer key": show(x["answer"]),
                           ("3 SI solutions" if w["algebra"] else "3 SI answers"): " | ".join(show(a) or "—" for a in x["solves"]),
                           "Program check": {"pass": "passed", "fail": "FAILED", "n/a": "—"}[x["program"]],
                           "Status": {"ok": "Agreed", "flag": "FLAGGED", "teacher": "You check"}[x["status"]],
                           "Why": "; ".join(x["reasons"])} for x in checks])
    if not w["algebra"]:
        table = table.drop(columns=["Program check"])        # no algebra check in this subject
    st.dataframe(table, hide_index=True, width="stretch")

    flagged = [x for x in checks if x["status"] == "flag"]
    if flagged:
        with st.form(f"{key}_fix"):
            st.markdown(f"**Fix flagged {w['items']}** (edit the {w['item']}, its hint, or the answer, then re-check)")
            edits = {}
            for x in flagged:
                st.markdown(f"{w['Item']} {x['id']} — " + show("; ".join(x["reasons"])).replace("$", "\\$"))
                prob = next(p for sec in rw["sections"] for p in sec["problems"] if p["id"] == x["id"])
                if w["algebra"]:
                    st.markdown("**Students see:** " + prob["text"]
                                + (f"  \n**Hint:** {prob['hint']}" if prob.get("hint") else "")
                                + f"  \n**Answer key:** {mt.answer_latex(x['answer'])}")
                cc = st.columns([3, 3, 2])
                plabel = w["Item"] + (" (to edit: type math between \\$ signs)" if w["algebra"] else "")
                edits[x["id"]] = (cc[0].text_area(plabel, prob["text"],
                                                  key=f"{key}_t{x['id']}", height=80),
                                  cc[1].text_area("Hint (leave empty for none)", prob.get("hint", ""),
                                                  key=f"{key}_h{x['id']}", height=80),
                                  cc[2].text_input("Answer", x["answer"], key=f"{key}_a{x['id']}"))
            if st.form_submit_button("Re-check" + (" (uses 1 SI use)" if DEMO else ""), disabled=not ok) and ok and hosting.demo_can_use_si(st):
                for sec in rw["sections"]:
                    for p in sec["problems"]:
                        if p["id"] in edits:
                            p["text"], p["hint"], p["answer"] = edits[p["id"]]
                            p["original_key_answer"] = ""
                            p.pop("corrected_from", None)        # the teacher has now seen and accepted it
                with st.spinner("Solving three more times and checking…" if w["item"] == "problem" and w["algebra"]
                                else "Answering three more times and comparing…"):
                    solves = rewriter.solve_three_times(rw, ask_ai())
                    res["checks"] = rewriter.check_all(rw, solves)
                    res["counts"] = {k: sum(c["status"] == k for c in res["checks"]) for k in ("ok", "flag", "teacher")}
                hosting.demo_spend_si(st)
                st.rerun()

    with st.expander("Read the new assignment"):
        for line in rewriter.to_text(rw).splitlines():
            st.markdown(line)
        if rw.get("change_notes"):
            st.markdown("**What the SI changed:** " + " · ".join(map(str, rw["change_notes"])))

    ok = st.checkbox("I read the new assignment and its answer key, and checked every flagged and open-ended "
                     f"{w['item']}.", key=f"{key}_confirm_{got['n']}")     # a new rewrite must be read again
    fname = rewriter.file_name(got["title"])
    st.download_button("Download Word file (.docx)", rewriter.build_docx(rw, checks, version_label, got["title"]),
                       file_name=fname, disabled=not ok, type="primary", key=f"{key}_dl",
                       mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                       on_click=rewriter.log_download, args=(base.name, res, version_label, True))
    st.caption(f"Saves as “{fname}”. The teacher's page shows this name; students see only the assignment's title.")
    if not ok:
        st.caption("The download unlocks after you tick the box. SI can make mistakes; the checks reduce "
                   "them but can't rule them out.")


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

PRIOR_DURATIONS = ["Introduced in the last few days", "About 1 week", "2–3 weeks", "About a month",
                   "More than a month", "Taught in an earlier year"]


def prior_text() -> str:
    """The 'Already taught' list from the sidebar, written for the SI."""
    rows = st.session_state.get("_prior_rows") or []
    if not rows:
        return ""
    return ("ALREADY TAUGHT (content this assignment builds on, and how long students have worked with it; "
            "students know this, so build on it and don't re-teach it):\n" + "\n".join(f"- {a}: {b}" for a, b in rows))


def with_prior(notes: str | None) -> str | None:
    """The teacher's lesson notes plus the 'Already taught' list (None if both are empty)."""
    return "\n\n".join(x for x in (notes, prior_text()) if x) or None


def _num(x):
    return None if x in (None, "") else float(x)


def _number_box(where, label, lo, hi, key, default):
    """A number box whose value may have been filled in by the SI (then no starting value is passed)."""
    if key in st.session_state:
        return where.number_input(label, lo, hi, step=1.0 if isinstance(lo, float) else 1, key=key)
    return where.number_input(label, lo, hi, default, step=1.0 if isinstance(lo, float) else 1, key=key)


def school_form(me: str, prof: dict, code: str) -> None:
    """Type a school's SAT/ACT/ERB results. Nothing here is sent to the SI."""
    st.caption("Ask your college counseling office for your school's SAT or ACT summary (average or middle 50%), "
               "or your testing coordinator for ERB (CTP) **national-norm** percentiles. Typed numbers stay on "
               "MIRROR's server and are never sent to the SI.")
    name = st.text_input("School name", key="sf_name")
    year = _number_box(st, "Graduating class the scores describe", 2010, 2030, "sf_year", 2025)
    test = st.selectbox("Test", ["SAT", "ACT", "ERB"], key="sf_test",
                        help="ERB: use NATIONAL-norm percentiles, not independent-school norms.")
    lo, hi = school_scores.RANGES[test]
    if test == "SAT":
        conv = school_scores.SAT_TABLE["label"]
    elif test == "ACT":
        conv = school_scores.act_table_for(int(year))[1]["label"]
    else:
        conv = "ERB national-norm percentiles (already national)"
    st.caption(f"{test} scores run {lo}–{hi}. Converted with: {conv}. Give the average, or the 25th and 75th "
               "percentile (the middle 50%), or both.")
    parts = {}
    for part, (label, _) in school_scores.PARTS[test].items():
        st.markdown(f"**{label}**")
        c1, c2, c3 = st.columns(3)
        parts[part] = {k: _num(_number_box(col, lab, float(lo), float(hi), f"sf_{test}_{part}_{k}", None))
                       for col, lab, k in ((c1, "Average", "mean"), (c2, "25th", "p25"), (c3, "75th", "p75"))}
    source = st.text_input("Where the numbers come from (link to the school profile)", key="sf_source")
    entry = dict(name=name.strip(), code=school_scores.clean_code(code), class_year=int(year), test=test,
                 parts={k: v for k, v in parts.items() if any(x is not None for x in v.values())},
                 source=source.strip())
    problems = school_scores.check_entry(entry)
    if problems:
        st.caption(" ".join(problems))
    send = False
    if not DEMO:
        send = st.checkbox("Also send this school to MIRROR's school list (the project lead checks it first)",
                           key="sf_send", disabled=not (entry["code"] and entry["source"]),
                           help="Needs the school code and a link to the source.")
    if st.button("Use these numbers for my classes", type="primary", key="sf_save", disabled=bool(problems)):
        if me:
            prof["school_scores"] = entry
            tp.save(prof)
        else:
            st.session_state["own_school_scores"] = entry
        if send:
            try:
                school_scores.submit(entry, me or "unknown")
                st.session_state["flash"] = "Saved. The school was sent to the project lead to check."
            except ValueError as e:
                st.session_state["flash"] = f"Saved for your classes. Not added to the list: {e}"
        st.rerun()


def school_box(me: str, school_type: str) -> dict | None:
    """The 'Your school's test scores' box. Returns the school's level (SD units) or None."""
    prof = tp.load(me) if me else {}
    own = prof.get("school_scores") if me else st.session_state.get("own_school_scores")
    if "school_code" not in st.session_state:
        st.session_state["school_code"] = (own or {}).get("code", "") or prof.get("school_code", "")
    code = st.text_input("School code (CEEB, 6 digits)", key="school_code",
                         help="The College Board code on your school profile. If your school is on MIRROR's list, "
                              "its numbers are filled in for you.")
    if me and school_scores.clean_code(code) != prof.get("school_code", ""):
        prof["school_code"] = school_scores.clean_code(code)
        tp.save(prof)
    lst = school_scores.listed(code) if code.strip() else None
    use_own = bool(own) and (not own.get("code") or own.get("code") == school_scores.clean_code(code) or not lst)
    entry = own if use_own else lst
    levels = school_scores.levels_from_entry(entry) if entry else None
    if levels:
        who = ("your own numbers (not checked by the project lead)" if use_own
               else f"MIRROR's school list (checked; source: {lst.get('source') or 'school profile'})")
        st.success(f"Using {who}. {school_scores.describe_levels(levels)}. The class is built to match.")
        st.caption(levels["note"])
    elif code.strip():
        st.caption("This school isn't on MIRROR's list yet. You can type its numbers below.")
    if not levels:
        st.caption("No school numbers: " + ("independent-school students start a little above the national "
                                            "average (national SAT gap; see “How the numbers work”)."
                                            if school_type == "independent" else "students start at the national "
                                            "average for their groups."))
    if use_own and st.button("Stop using my own numbers", key="school_drop_own"):
        if me:
            prof.pop("school_scores", None)
            tp.save(prof)
        else:
            st.session_state.pop("own_school_scores", None)
        st.rerun()
    if st.toggle("Enter or change your school's numbers" if not lst else "Use my own numbers instead",
                 key="school_edit"):
        school_form(me, prof, code)
    return levels


COURSE_GRADE = {"Grade 6 Math": 6, "Grade 7 Math": 7, "Grade 8 Math": 8, "Algebra I": 9, "Geometry": 10,
                "Algebra II": 11, "Trigonometry": 12, "Precalculus": 12, "Calculus": 12}
# Common Core State Standards for Mathematics: grade 6-8 domains and high-school conceptual categories.
CC_DOMAINS = {
    6: ["Ratios and Proportional Relationships", "The Number System", "Expressions and Equations", "Geometry",
        "Statistics and Probability"],
    7: ["Ratios and Proportional Relationships", "The Number System", "Expressions and Equations", "Geometry",
        "Statistics and Probability"],
    8: ["The Number System", "Expressions and Equations", "Functions", "Geometry", "Statistics and Probability"],
    "hs": ["Number and Quantity", "Algebra", "Functions", "Modeling", "Geometry", "Statistics and Probability"],
}

with st.sidebar:
    st.markdown("### 1 · You")
    teacher = st.text_input("Teacher name", key="teacher", placeholder="e.g. Ms. Rivera", disabled=DEMO,
                            help="Demo visitors get a name automatically, so your uploads stay private to you."
                            if DEMO else "Your saved assignments (lesson bank), preferences and seating chart are "
                                         "kept under this name. Type it the same way every time.")
    st.markdown("### 2 · School")
    school_type = st.selectbox("School type", list(cal.SCHOOL_TYPES), key="school_type",
                               format_func=lambda k: cal.SCHOOL_TYPES[k]["label"],
                               help="Public: state-test style scores and free/reduced lunch. Independent: ERB-style "
                                    "percentiles, financial aid, and a starting level a little above the national "
                                    "average (SAT gap by school type), unless you enter your school's own scores below.")
    rates = None
    if school_type == "independent":
        with st.expander("Your school's numbers (optional)"):
            st.caption("No national source gives these for independent schools; the defaults are the public-school "
                       "rates. Replace them with your school's.")
            rates = dict(ell=st.slider("English learners (%)", 0, 40, 11) / 100,
                         iep=st.slider("Students with an IEP or learning plan (%)", 0, 40, 15) / 100,
                         plan_504=st.slider("Students with a 504 plan (%)", 0, 20, 3) / 100)
    with st.expander("Your school's test scores (SAT, ACT or ERB; optional)"):
        school_levels = school_box(st.session_state.get("teacher", "").strip(), school_type)
    st.markdown("### 3 · Subject")
    subj_keys = list(subjects.SUBJECTS)
    me = st.session_state.get("teacher", "").strip()
    saved_subjects = [k for k in (tp.load(me).get("subjects", []) if me else []) if k in subj_keys]
    if st.session_state.get("_subjects_for") != me:          # new name typed: bring back that teacher's list
        st.session_state["my_subjects"] = saved_subjects
        st.session_state["_subjects_for"] = me
    my_subjects = st.multiselect("Subjects you teach", subj_keys, key="my_subjects", format_func=subjects.label,
                                 placeholder="Pick every subject you teach",
                                 help="Pick all that apply. Saved under your name, so you only do this once.")
    if me and my_subjects != saved_subjects:
        _p = tp.load(me)
        _p["subjects"] = my_subjects
        tp.save(_p)
    subject_options = my_subjects or subj_keys
    if st.session_state.get("subject") not in subject_options:
        st.session_state["subject"] = subject_options[0]
    subject = st.selectbox("This assignment's subject", subject_options, format_func=subjects.label, key="subject",
                           help="Each assignment has one subject. It sets how the SI reads the assignment and "
                                "which scores drive the predictions.")
    language = ""
    if subjects.pack(subject).get("languages"):
        language = st.selectbox("Language", subjects.pack(subject)["languages"], key="language")
    st.markdown("### 4 · Class")
    class_grades = st.multiselect("Grade(s) in this class", list(cal.GRADES), default=[cal.DEFAULT_GRADE],
                                  key="class_grades", format_func=lambda g: f"Grade {g}",
                                  help="Pick more than one for a mixed-grade class; students are split evenly.")
    class_grades = class_grades or [cal.DEFAULT_GRADE]
    course, topic = "", ""
    if subjects.pack(subject)["math_is_the_subject"]:
        course = st.selectbox("Math course", list(COURSE_GRADE), key="course",
                              index=list(COURSE_GRADE).index("Algebra I") if min(class_grades) >= 8
                              else min(class_grades) - 6)
        grade = COURSE_GRADE[course]
        topic = st.selectbox("Topic (Common Core domain)", CC_DOMAINS.get(grade, CC_DOMAINS["hs"]), key="topic")
    else:
        grade = st.selectbox("Course grade level", sorted(class_grades), key="course_grade",
                             format_func=lambda g: f"Grade {g}")
    n_students = st.slider("Number of students", 4, 30, samples.N_STUDENTS,
                           help="Classes under 20 sit in a room of 20 desks; the extra desks stay empty.")
    seed = st.number_input("Which synthetic class", 1, 9999, samples.SEED,
                           help="Each number creates a different set of synthetic students with the same settings.")
    st.markdown("### 5 · This lesson")
    a_type = st.selectbox("Assignment type", ASSIGNMENT_TYPES, key="a_type", index=ASSIGNMENT_TYPES.index("Classwork (ungraded)"))
    custom_criteria = ""
    if a_type == "Custom":
        custom_desc = st.text_input("Describe the assignment type", key="custom_desc")
        if st.button("Draft criteria with SI", disabled=not custom_desc.strip()) and hosting.demo_can_use_si(st):
            try:
                st.session_state["custom_criteria"] = reader.draft_criteria(custom_desc, subject, int(grade), ask_ai())
                hosting.demo_spend_si(st)
            except Exception as e:          # noqa: BLE001
                st.error(f"The SI could not be reached: {e}")
        custom_criteria = st.text_area("Criteria (edit, then they are saved with the assignment)",
                                       st.session_state.get("custom_criteria", ""), key="custom_criteria_box")
    t1, t2 = st.columns([2, 1])
    time_n = t1.number_input("Time allowed", 0, 600, 45, key="time_n")
    time_u = t2.selectbox("Unit", ["minutes", "days"], key="time_u")
    taught = st.selectbox("Has this topic been taught?", TAUGHT, index=TAUGHT.index("taught"), key="taught_sel",
                          format_func=TAUGHT_NAMES.get)
    own_dur = None
    if taught != "not_yet":
        own_dur = st.selectbox("How long has the class worked on this assignment's topic?", PRIOR_DURATIONS,
                               index=None, placeholder="Pick one (no practice is counted until you do)",
                               key=f"own_dur_{taught}",
                               help="Counts as practice, like the topics under “Already taught”: predicted success "
                                    "rises with each practice opportunity (fitted from real Algebra I student data).")
    _prof = tp.load(me) if me else {}
    _saved_prior = tp.unique_topics(_prof.get("prior_topics", []))      # one spelling of each topic
    _saved_dur = _prof.get("prior_durations", {})
    prior = st.multiselect("Already taught: content this assignment builds on", _saved_prior, key="prior_sel",
                           accept_new_options=True, placeholder="Type a topic and press Enter",
                           help="For example “causes of the American Revolution” or “solving one-step equations”. "
                                "Topics you type are saved under your name, so next time you can pick them from "
                                "the list.")
    prior_rows = []
    for _ph in prior:
        _d = st.selectbox(f"How long have students worked with “{_ph}”?", PRIOR_DURATIONS,
                          index=PRIOR_DURATIONS.index(_saved_dur[_ph]) if _saved_dur.get(_ph) in PRIOR_DURATIONS
                          else 2,
                          key=f"prior_dur_{reader._slug(_ph)}")
        prior_rows.append((_ph, _d))
    if prior:
        st.caption("Each topic counts as practice: students' predicted success rises with each practice opportunity "
                   "(fitted from real Algebra I student data). How many opportunities a class day is worth is set by "
                   "your team in assumptions.json. The SI also reads this list and builds on it when it rewrites.")
    if me and prior_rows and (set(prior) - set(_saved_prior) or any(_saved_dur.get(a) != b for a, b in prior_rows)):
        _prof["prior_topics"] = tp.unique_topics([*_saved_prior, *prior])
        _prof["prior_durations"] = {**_saved_dur, **dict(prior_rows)}
        tp.save(_prof)
    st.session_state["_prior_rows"] = prior_rows
    if me and _saved_prior and not DEMO:
        def _remove_topics(teacher_name: str) -> None:
            gone = st.session_state.get("prior_remove", [])
            tp.remove_topics(teacher_name, gone)
            keys = {tp.topic_key(t) for t in gone}
            st.session_state["prior_sel"] = [t for t in st.session_state.get("prior_sel", [])
                                             if tp.topic_key(t) not in keys]
            st.session_state["prior_remove"] = []
        with st.expander("Clean up my topic list"):
            st.multiselect("Topics to remove", _saved_prior, key="prior_remove", placeholder="Pick topics",
                           help="Removes them from this list only. Your saved assignments don't change.")
            st.button("Remove from my list", on_click=_remove_topics, args=(me,),
                      disabled=not st.session_state.get("prior_remove"))
            st.caption("Spelling differences (“two step” and “two-step”) are combined automatically.")
    st.caption("All students are synthetic (fictitious names, marked “synthetic”). No real student data is used.")

    st.divider()
    st.markdown("### SI reader")
    ai = reader.which_ai()
    if "ask_ai" in st.session_state:
        st.success("Ready (test mode)")
    elif ai:
        st.success(f"Ready — using {'Google Gemini' if ai == 'gemini' else 'Anthropic Claude'}")
    else:
        st.warning("Needs an API key")
    if hosting.HOSTED:
        if not ai:
            st.caption("The project lead needs to add the Gemini key in Render (Environment → GEMINI_API_KEY).")
    else:
        with st.expander("Add or change API key", expanded=not ai):
            service = st.radio("SI service", ["Google Gemini", "Anthropic Claude"], horizontal=True)
            key_in = st.text_input("Paste your API key", type="password")
            if st.button("Save key") and key_in.strip():
                Path("gemini_api_key.txt" if service == "Google Gemini" else "api_key.txt").write_text(key_in.strip())
                st.rerun()
            st.caption("Saved on this computer only (never uploaded to GitHub). If both keys are saved, Gemini is used.")
    hosting.admin_box(st)
    st.caption(f"MIRROR version {VERSION}")

# after saving, show the new assignment in every list
if "pending_select" in st.session_state:
    name = st.session_state.pop("pending_select")
    for k in ("predict_choice", "change_choice", "suggest_choice", "version_choice"):
        st.session_state[k] = name

_lv_key = None if not school_levels else tuple((k, tuple(round(x, 4) for x in school_levels[k]))
                                               for k in ("math", "reading") if k in school_levels)
profile = (school_type, tuple(class_grades), tuple(sorted((rates or {}).items())), _lv_key)
students = generate_class(n_students, seed=int(seed), school_type=school_type, grades=class_grades, rates=rates,
                          levels=school_levels)
CONTEXT = dict(grade=int(grade), taught=taught, start_point="during_unit",
               practice_opps=cal.practice_opps(([own_dur] if own_dur else []) + [d for _, d in prior_rows]),
               assignment_type=a_type, course=course, topic=topic,
               minutes=int(time_n) * (1 if time_u == "minutes" else 0), days=int(time_n) if time_u == "days" else 0,
               graded=a_type == "Graded Assessment (test/quiz)", teacher=teacher.strip(), criteria=custom_criteria)


def in_context(a: Assignment) -> Assignment:
    """The chosen assignment as it will be used in THIS lesson (steps 4-5 of the sidebar)."""
    edits = {k: v for k, v in CONTEXT.items() if k in Assignment.__dataclass_fields__}
    if a_type == "Long-Term Project (group)":
        edits["group_work"] = True
    if a_type == "Homework":
        edits["homework"] = True
    return replace(a, **edits)

room = build_room(students, n_students)
lib = library()
names = list(lib)

st.markdown(f"""<div class="mirror-head"><div class="word">MIRR<span>O</span>R</div>
<div class="sub">Classroom digital twin — test an assignment on a synthetic class before you teach it.</div></div>""",
            unsafe_allow_html=True)
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))
if DEMO:
    st.info(f"**Demo** · {hosting.demo_uses_left(st)} of {hosting.DEMO_USES} SI uses left · all students are "
            "synthetic · upload blank assignments only (no student names or work) · your uploads are private to "
            f"you and deleted after {hosting.DEMO_KEEP_HOURS} hours.\n\n"
            "**How to try it:** 1) In the sidebar, pick the subject and grade. 2) In **1 · Assignment**, upload a "
            "blank assignment (and its answer key and your lesson notes, if you like) and click **Read it**. "
            "3) See **2 · Predictions**. 4) In **4 · Suggestions and rewrite**, click **Find the best changes**, "
            "tick the ones you want, and rewrite it with the SI.")

TAB_NAMES = ["1 · Assignment", "2 · Predictions", "3 · Change and re-test", "4 · Suggestions and rewrite",
             "5 · Versions and seating", "6 · Teacher setup"]
if hosting.is_admin(st):
    TAB_NAMES.append("7 · Evidence checks")      # project tools: only the project lead sees this online
tabs = st.tabs(TAB_NAMES)
tab_upload, tab_predict, tab_change, tab_suggest, tab_versions, tab_setup = tabs[:6]
tab_evidence = tabs[6] if len(tabs) > 6 else None
if hosting.HOSTED and not st.session_state.get("teacher", "").strip():
    st.info("**Start here:** type your name in the sidebar under **1 · You**. Your saved assignments, "
            "preferences and seating chart are kept under your name, so type it the same way each time.")
    st.stop()


# ---------------------------------------------------------------------------
# Tab 1: upload — automatic reading
# ---------------------------------------------------------------------------

with tab_upload:
    st.markdown(f"Upload a **blank** Grade {grade} {subjects.label(subject)}{f' ({language})' if language else ''} "
                "assignment (PDF, Word file, screenshot, or text file). "
                "The SI reads it twice, checks every answer against the page, and fills in the settings for you. "
                "You don't have to rate anything. Change the subject in the sidebar.")
    ok_upload = privacy_ok("tab1")
    up = st.file_uploader("Assignment file", type=["pdf", "docx", "png", "jpg", "jpeg", "txt"], key="up_assign")
    up_key = st.file_uploader("Answer key (optional)", type=["pdf", "docx", "png", "jpg", "jpeg", "txt"], key="up_key",
                              help="The SI reads it with the assignment, and uses it again when it rewrites this "
                                   "assignment. If you skip it, the SI writes the answer key and every answer is checked.")
    up_notes = st.file_uploader("Teacher notes for this lesson (optional)",
                                type=["pdf", "docx", "png", "jpg", "jpeg", "txt"], key="up_notes",
                                help="Lesson plan, goals, what students already know, or what you want the SI to keep "
                                     "in mind. The SI reads it with the assignment and the key. It is background only: "
                                     "every setting must still be backed by a quote from the assignment itself.")
    if DEMO:
        st.caption(f"Demo: reading an assignment uses 1 SI use. You have {hosting.demo_uses_left(st)} left.")
    if up is not None and not ok_upload:
        st.caption("Tick the box under the red warning to read this assignment.")
    if up is not None and st.button("Read it", type="primary", disabled=not ok_upload) and hosting.demo_can_use_si(st):
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        path = UPLOAD_DIR / Path(up.name).name
        path.write_bytes(up.getvalue())
        try:
            caller = ask_ai()
            key_txt = notes_txt = None
            # Round 1, all at the same time: the assignment's text, the key and the notes (handwriting included).
            jobs = {"text": lambda: reader.get_text(path, caller)}
            if up_key is not None:
                kpath = UPLOAD_DIR / f"key_{Path(up_key.name).name}"
                kpath.write_bytes(up_key.getvalue())
                jobs["key"] = lambda: reader.get_text(kpath, caller, handwriting=True)
            if up_notes is not None:
                npath = UPLOAD_DIR / f"notes_{Path(up_notes.name).name}"
                npath.write_bytes(up_notes.getvalue())
                jobs["notes"] = lambda: reader.get_text(npath, caller, handwriting=True)
            progress = st.empty()
            t_start = time.monotonic()
            step_names = {"text": "the assignment", "key": "your answer key (handwriting included)",
                          "notes": "your notes (handwriting included)"}
            done_list: list[str] = []

            def _report(label: str) -> None:
                done_list.append(label)
                progress.caption("Done so far: " + "; ".join(done_list)
                                 + f"  ({time.monotonic() - t_start:.0f} s)")

            with st.spinner("Reading your files" + (" (handwriting included)…" if len(jobs) > 1 else "…")):
                got = dict(zip(jobs, reader.parallel(list(jobs.values()), [step_names[k] for k in jobs], _report)))
            text, how = got["text"]
            if len(text.split()) < 5:
                raise reader.ReaderError(f"{path.name}: almost no text found.")
            fraction_flags = []
            if how == "PDF text" and reader.lost_fractions(text):
                with st.spinner("Reading the stacked fractions from the picture of the page…"):
                    text, fraction_flags = reader.restore_fractions(path, text, caller)
                _report("stacked fractions")
            key_txt = got["key"][0] if "key" in got else None
            notes_txt = got["notes"][0] if "notes" in got else None
            # Round 2: the two reads of the assignment only. The topic list and the comparison with the key and
            # notes run later, when the teacher clicks their buttons, so the predictions are ready sooner.
            cmp, cmp_flags, topics = None, [], None
            notes_for_si = with_prior(notes_txt)          # read the sidebar HERE, never inside the threads
            canon = subjects.canonical(subject)
            with st.spinner("Reading the assignment twice and checking every answer against the page…"):
                result = reader.analyze_text(text, how, caller, canon, int(grade), language, key_txt, notes_for_si)
                _report("the two reads of the assignment")
                final, flags = reader.auto_settings(result)
                flags += fraction_flags
                key_rows = []
                if key_txt and subjects.words(canon)["algebra"]:
                    try:
                        key_rows = mc.check_teacher_key(text, key_txt)      # algebra by the program, no SI call
                    except Exception:           # noqa: BLE001 — an extra: never block the reading
                        traceback.print_exc()
                name = reader.unique_name(path.stem)
                saved = reader.save_result(path.name, result, name, final)
                if teacher.strip() or custom_criteria.strip():
                    saved = replace(saved, teacher=teacher.strip(), criteria=custom_criteria.strip(),
                                    assignment_type=a_type)
                    saved.to_json(reader.APPROVED_DIR / f"{reader._slug(saved.name)}.json")
                if key_txt:
                    reader.save_key_text(saved.name, key_txt)
                if notes_txt:
                    reader.save_notes_text(saved.name, notes_txt)
            st.session_state["last_read"] = dict(result=result, final=final, flags=flags, name=saved.name,
                                                 file=path.name, has_key=bool(key_txt), has_notes=bool(notes_txt),
                                                 cmp=cmp, cmp_flags=cmp_flags, topics=topics, key_rows=key_rows)
            st.session_state["pending_select"] = saved.name
            hosting.demo_spend_si(st)
            st.rerun()
        except ValueError as e:
            st.error(f"The SI's reading could not be used: {e}")
        except reader.ReaderError as e:
            st.error(str(e))
        except Exception as e:          # noqa: BLE001 — network problems, API errors, unexpected replies
            traceback.print_exc()           # full details in the Terminal window
            st.error(f"Something went wrong ({type(e).__name__}: {e}). The full details are in the Terminal window.")

    lr = st.session_state.get("last_read")
    if lr:
        st.markdown(f"#### {lr['name']}")
        st.markdown(f'<div class="mirror-read"><b>SI read this as:</b> {reader.summary_line(lr["final"])}</div>',
                    unsafe_allow_html=True)
        st.caption(f"Read from {lr['file']} via {lr['result']['how']}. Saved — it is already in every assignment "
                   f"list." + {(True, True): " The SI also read your answer key and lesson notes, and both were saved with it.",
                              (True, False): " The SI also read your answer key, and it was saved with it.",
                              (False, True): " The SI also read your lesson notes, and they were saved with it.",
                              (False, False): ""}[(bool(lr.get("has_key")), bool(lr.get("has_notes")))])
        if lr["flags"]:
            st.warning("Worth a look:\n\n" + "\n".join(f"- {f}" for f in lr["flags"]))
        key_check_panel(lr.get("key_rows"))
        topics_panel(lr)
        if lr.get("cmp") or lr.get("cmp_flags"):
            compare_panel(lr.get("cmp"), lr.get("cmp_flags") or [])
        elif lr.get("has_key") or lr.get("has_notes"):
            st.markdown("##### How your assignment, answer key and notes compare")
            if st.button("Compare my assignment with my answer key and notes",
                         key=f"compare_{reader._slug(lr['name'])}"):
                with st.spinner("Comparing (two SI reads; every quote checked)…"):
                    try:
                        res = lr["result"]
                        kt, nt = reader.key_text(lr["name"]), reader.notes_text(lr["name"])
                        c = reader.compare_documents(res["text"], ask_ai(), res.get("subject", "math"),
                                                     int(res.get("grade", 9)), kt, nt, lr["final"].get("skills") or [])
                        reader.save_compare(lr["name"], c)
                        lr["cmp"], lr["cmp_flags"] = c, reader.compare_flags(c, lr["final"].get("vocab_load"))
                    except Exception as e:  # noqa: BLE001
                        st.error(f"The comparison could not run right now: {e}")
                        st.stop()
                st.rerun()
            st.caption("Optional. Finds words in the assignment your notes never use or name differently, notes "
                       "written above the assignment's level, skills the notes don't teach, and problems with no "
                       "answer in your key.")
        with st.expander("Fix a setting (optional)", expanded=bool(lr["flags"])):
            with st.form("fix_form"):
                new_name = st.text_input("Assignment name", value=lr["name"])
                vals = settings_form_fields(lr["final"]["subject"], lr["final"], f"fix_{reader._slug(lr['name'])}")
                if st.form_submit_button("Save fixes"):
                    try:
                        a = reader.apply_fix(lr["name"], new_name.strip() or lr["name"], lr["file"], lr["result"],
                                             lr["final"], vals)
                        lr.update(final=as_settings(a), name=a.name, flags=[])
                        st.session_state["pending_select"] = a.name
                        st.session_state["flash"] = f"Saved your fixes to “{a.name}”."
                        st.rerun()
                    except ValueError as e:
                        st.error(str(e))
        with st.expander("Text the SI read, and its evidence"):
            st.text(mt.pretty(lr["result"]["text"]))
            ev = pd.DataFrame([{"Setting": LABELS[s], "SI answer": reader._nice(s, r["value"]),
                                "Quote from the page": r["evidence"], "Note": r["note"]}
                               for s, r in lr["result"]["combined"].items()])
            st.dataframe(ev, hide_index=True, width="stretch")

if DEMO and not names:
    for _t in (tab_predict, tab_change, tab_suggest, tab_versions, tab_setup):
        with _t:
            st.info("Upload a blank assignment in **1 · Assignment** first. This tab uses it.")
    st.stop()

# ---------------------------------------------------------------------------
# Tab 2: predictions
# ---------------------------------------------------------------------------

with tab_predict:
    choice = st.selectbox("Assignment", names, key="predict_choice")
    a = in_context(lib[choice])
    st.caption(describe(a))
    df = predict_class(students, a)
    summary_metrics(df)

    # running general score: average predicted % correct over every assignment viewed this session
    hist = st.session_state.setdefault("history", {})
    hkey = (profile, n_students, int(seed))
    for _, r in df.iterrows():
        hist.setdefault(hkey, {}).setdefault(r["student_id"], {})[a.name] = r["pct_correct"]

    with st.expander("How is this calculated?"):
        w = cal.MODEL_WEIGHTS
        st.markdown(f"""
- **Predicted correct** = NAEP's own formula for a test question:
  chance = c + (1 − c) / (1 + e^(−1.7 × {cal.NAEP_A} × (level − difficulty))). The difficulty of each level 1–5 is the
  middle difficulty of one fifth of 70 real NAEP 2022 Grade 8 algebra questions; c = {cal.MC_GUESS} for multiple
  choice (NAEP's median guessing value) and 0 otherwise.
- **Taught math topics start from the classroom, not the national test.** NAEP is taken by students who often
  haven't been taught the topic yet. When the topic is being taught or already taught, the starting point is real
  Algebra I students' first tries **during the unit** (KDD Cup 2010 tutor data, fitted by MIRROR; for example
  {round(100 * cal.during_unit_success(['linear_equations']))}% right on linear equations), placed at difficulty level
  {int(cal.assume('during_unit_anchor_level'))} (your team's choice in assumptions.json). Harder levels and weaker or
  stronger students still differ by NAEP's gaps, and practice beyond the first few tries adds on. The NAEP check
  (tab 7) still uses the national-test starting point.
- **Student level** = a hidden number for each synthetic student (0 = national average for their grade). Group
  differences come from NAEP 2013. It moves for: a **graded test/quiz** (+{w['graded_boost_sd']:.2f} SD; range
  {cal.RANGES['graded_boost_sd'][0]}–{cal.RANGES['graded_boost_sd'][1]}), each **support** that fits the student
  (+{w['support_each_sd']:.2f} SD, all supports together at most {w['support_cap_sd']:.2f}), a **topic not yet
  practiced** (−{w['untaught_logit']:.2f} log-odds, fitted from KDD Cup 2010 data), **practice on content the
  assignment builds on** (the "Already taught" list: +{w['practice_logit_per_opp']:.3f} log-odds per practice
  opportunity, range {cal.RANGES['practice_logit_per_opp'][0]:.3f}–{cal.RANGES['practice_logit_per_opp'][1]:.3f},
  fitted from the same KDD Cup 2010 data; days are turned into opportunities by your team's assumptions below), an
  **independent school**
  (math +0 to {cal.RANGES['independent_shift_sd'][1]:.2f} SD, reading +0 to
  {cal.RANGES['independent_reading_shift_sd'][1]:.2f} SD, from the 2017 SAT gap between independent- and
  public-school test takers) and a **different grade** from the course (Bloom et al., 2008). If you enter your
  **school's own SAT, ACT or ERB results**, the class is built to match them instead, and the independent-school
  boost is not added. SAT is converted with College Board's nationally representative percentiles, ACT with ACT's
  national ranks for that graduating class, ERB as national percentiles. Assumes your school stands in the same
  place relative to the nation in earlier grades.
- **Likely range** — rerun {cal.UNCERTAINTY_DRAWS} times with each sourced value drawn from its published range.
- **Flags** (reading load, vocabulary, math load, home internet) are shown but never change a number: no
  published size was found.
- **Target** — about {PEAK} correct (Rosenshine, 2012). Desks are colored by band around it.

These are predictions for **synthetic** students. Use them to compare versions of an assignment, not to judge
a real student. The full explanation is in MIRROR_v4_how_it_works.docx.
""")
        st.markdown("**Assumptions set by your team** (from `assumptions.json`; no published source gives these values)")
        st.dataframe(pd.DataFrame([{"Assumption": r["question"], "Value": r["value"], "Set by": r["set_by"],
                                    "Date": r["date_set"], "Why": r["reason"]}
                                   for r in cal.ASSUMPTIONS.values()]), hide_index=True, width="stretch")
        st.markdown("**Other assumptions (not single numbers):**\n" + "\n".join(f"- {x}" for x in cal.NOTED_ASSUMPTIONS))

    left, right = st.columns([3, 2])
    with left:
        fig = room.build_figure(grade_label=f"Grade {grade}", color_by="prediction", predictions=df,
                                title_note=f" — {a.name}")
        fig.update_layout(height=560, title_font_size=13)
        st.plotly_chart(fig, width="stretch")
        st.caption("Desk color = predicted % correct band. Under each name: national percentile in M = math, "
                   "R = reading, S = science, W = writing (S and W are shown only and never change a prediction), "
                   "then, in bold, IEP, 504 or EL (English learner). Hover over a desk for the reasons.")
    with right:
        st.markdown("**Students farthest from the 80% target**")
        for _, r in df.head(5).iterrows():
            st.markdown(f"- **{r['name']}** (desk {r['desk']}"
                        + (f", {r['flags']}" if r["flags"] else "") + f"): {r['pct_correct']:.0%} correct — "
                        f"{r['why']}")

    st.markdown("**Desk lookup**")
    by_desk = {s.desk_number: s for s in students if s.desk_number}
    desk_no = st.selectbox("Desk", sorted(by_desk), key="desk_lookup",
                           format_func=lambda n: f"Desk {n} — {by_desk[n].display_name}")
    s = by_desk[desk_no]
    row = df[df["student_id"] == s.student_id].iloc[0]
    mine = hist[hkey].get(s.student_id, {})
    c = st.columns(3)
    c[0].markdown(f"**{s.display_name}**  \nGrade {s.grade} · {cal.SCHOOL_TYPES[s.school_type]['label']}  \n"
                  + "  \n".join(f"{k}: {v}" for k, v in s.reported_scores().items()))
    c[1].markdown(f"**Plans and services**  \nIEP: {yes_no(s.profile.has_iep)}  \n504 plan: "
                  f"{yes_no(s.profile.has_504_plan)}  \nEnglish learner: {yes_no(s.ses.english_language_learner)}"
                  + ("  \n*In a real school the accommodation list comes from the IEP itself.*"
                     if s.profile.has_iep else ""))
    c[2].markdown(f"**This assignment**  \n{row['pct_correct']:.0%} predicted correct"
                  + (f" (likely {row['pct_low']:.0%}–{row['pct_high']:.0%})" if "pct_low" in row else "")
                  + f"  \n**General score**: {100 * sum(mine.values()) / len(mine):.0f}% average over "
                  f"{len(mine)} assignment(s) viewed")
    st.caption(row["why"])
    sport = st.text_input("Sport or activity (optional, never used in predictions)",
                          st.session_state.get(f"sport_{s.student_id}", ""), key=f"sport_box_{s.student_id}")
    st.session_state[f"sport_{s.student_id}"] = sport

    st.markdown("**Every student**")
    st.dataframe(nice_table(df), hide_index=True, width="stretch")
    st.download_button("Download predictions (CSV)", df.drop(columns=["race_ethnicity", "gender"]).to_csv(index=False)
                       .encode(), file_name=f"predictions_{reader._slug(a.name)}.csv")

    with st.expander("Fairness check"):
        st.caption("Support groups in this class (n shown). Groups in one class are small, so differences are flags "
                   "to look into, not conclusions. Race and gender are never used to make predictions or names; "
                   "they are audited on 10,000 synthetic students in the validation report (tab 7).")
        cols = st.columns(3)
        for col, (c_, title) in zip(cols, (("frl", "Free/reduced lunch"), ("ell", "English learner"),
                                           ("iep", "IEP"))):
            with col:
                st.markdown(f"By **{title}**")
                t = equity_report(df, c_)
                t.index = t.index.map(yes_no)
                st.dataframe(t, width="stretch")

# ---------------------------------------------------------------------------
# Tab 3: change and re-test
# ---------------------------------------------------------------------------

with tab_change:
    base_name = st.selectbox("Start from", names, key="change_choice")
    base = in_context(lib[base_name])
    st.caption("Original: " + describe(base))
    k = f"ch_{reader._slug(base_name)}"
    with st.expander("Change the assignment", expanded=True):
        vals = settings_form_fields(base.subject, as_settings(base), k)

    revised = None
    try:
        revised = replace(base, name=f"{base.name} (changed)", **vals)
    except ValueError as e:
        st.error(str(e))

    if revised is not None and subjects.pack(revised.subject)["skill_layer"] and not revised.skills:
        st.info("Choose at least one skill.")
    elif revised is not None:
        _, per = compare_versions(students, base, revised)
        before, after = predict_class(students, base), predict_class(students, revised)
        st.markdown("**Changed version vs. original**")
        summary_metrics(after, before)

        cl, cr = st.columns(2)
        for col, d, title in ((cl, before, "Original"), (cr, after, "Changed")):
            fig = room.build_figure(grade_label=f"Grade {grade}", color_by="prediction", predictions=d, title_note="")
            fig.update_layout(title=title, height=430, showlegend=False)
            col.plotly_chart(fig, width="stretch", key=f"fig_{title}")

        st.markdown("**Change for each student** (biggest move toward 80% first)")
        st.dataframe(pd.DataFrame({
            "Student": per["name"], "Points closer to 80%": per["change"],
            "Correct before": (per["pct_correct_before"] * 100).round(0).astype(int).astype(str) + "%",
            "Correct after": (per["pct_correct_after"] * 100).round(0).astype(int).astype(str) + "%",
            "Why (after)": per["why_after"]}), hide_index=True, width="stretch")

        save_name = st.text_input("Name for the changed version", value=f"{base.name} (revised)", key=f"{k}_name")
        if st.button("Save changed version"):
            revised.name = save_name.strip() or revised.name
            save_assignment(revised, reader.source_text(base.name))

# ---------------------------------------------------------------------------
# Tab 4: suggestions → teacher chooses → AI rewrite
# ---------------------------------------------------------------------------

with tab_suggest:
    st.markdown(f"The twin tries **every change you could make** (and every combination of up to {recommender.MAX_CHANGES}) on the same "
                "students and suggests the ones predicted to help **this class** most. **You choose** which changes "
                "to make; then the SI can rewrite the assignment with them.")
    s_name = st.selectbox("Assignment", names, key="suggest_choice")
    s_base = in_context(lib[s_name])
    st.caption(describe(s_base))
    goal = st.radio("What matters most?", list(recommender.GOALS), format_func=recommender.GOALS.get,
                    key="suggest_goal", horizontal=True)
    run_key = (profile, n_students, int(seed), s_name, describe(s_base), goal)

    if st.button("Find the best changes", type="primary"):
        with st.spinner("Trying every change and re-testing each one 200 times…"):
            st.session_state["suggestion"] = dict(key=run_key, rec=recommender.recommend(students, s_base, goal))

    sug = st.session_state.get("suggestion")
    if sug and sug["key"] == run_key:
        rec, units = sug["rec"], sug["rec"]["units"]
        prof_data = tp.load(st.session_state.get("teacher", ""))
        if not rec["plan"]:
            st.info(nothing_helps(students, s_base, goal))
        else:
            st.markdown(f"**Suggested:** {recommender.GOALS[goal].lower()} goes from "
                        f"{recommender.fmt(rec['base_score'], goal)} to {recommender.fmt(rec['best_score'], goal)} "
                        f"{units} ({recommender.fmt(rec['best_score'] - rec['base_score'], goal, sign=True)}).")
            if rec["holds_up_ok"]:
                st.success(f"Holds up: beats the original in {rec['holds_up']:.0%} of 200 re-tests with the model's "
                           "sourced values drawn from their published ranges.")
            else:
                st.warning(f"Uncertain: beats the original in only {rec['holds_up']:.0%} of 200 re-tests. The benefit "
                           "depends on where the true values fall in their published ranges; use your judgment.")
            for line in recommender.gap_sentences(rec):
                st.markdown(f"- {line}")

        st.markdown("#### Choose the changes")
        st.caption("Suggested changes are ticked. Untick any you don't want, or tick others. "
                   + ("Your past choices are shown under each change. " if tp.acceptance(prof_data) else "")
                   + f"Which changes are offered for {base.assignment_type} in {subjects.label(base.subject)} is set "
                     f"by your team in subject_packs/{subjects.canonical(base.subject)}.json.")
        plan_labels = [p["change"] for p in rec["plan"] or []]
        singles = rec["singles"]
        offered = [dict(change=r["change"], setting=r["setting"]) for _, r in singles.iterrows()
                   if r["change"] in plan_labels or r["improvement"] > 0]
        if not offered and len(singles):        # nothing helps this goal: still let the teacher choose
            offered = [dict(change=r["change"], setting=r["setting"]) for _, r in singles.iterrows()]
            st.caption("None of these helps the goal above, so none is ticked. You can still choose any of them and "
                       "rewrite the assignment.")
        chosen = []
        for i, o in enumerate(offered):
            row = singles[singles["change"] == o["change"]].iloc[0]
            label = (f"{o['change']}  ·  {recommender.fmt(row['improvement'], goal, sign=True)} {units} on its own, "
                     f"holds up {row['holds_up']:.0%}")
            if st.checkbox(label, value=o["change"] in plan_labels, key=f"pick_{reader._slug(s_name)}_{goal}_{i}"):
                chosen.append(o["change"])
            note = tp.history_note(prof_data, o["setting"])
            st.caption(row["why"] + (f"  {note}" if note else ""))
        problem = recommender.check_choice(recommender.plan_from_labels(rec, chosen))
        if problem:
            st.error(problem)
        elif chosen:
            mine = recommender.apply_changes(s_base, recommender.plan_from_labels(rec, chosen))
            st.markdown("**Your chosen changes vs. the original**")
            summary_metrics(predict_class(students, mine), predict_class(students, s_base))
            with st.expander("Change for each student"):
                _, per_s = compare_versions(students, s_base, mine)
                st.dataframe(pd.DataFrame({
                    "Student": per_s["name"],
                    "Correct before": (per_s["pct_correct_before"] * 100).round(0).astype(int).astype(str) + "%",
                    "Correct after": (per_s["pct_correct_after"] * 100).round(0).astype(int).astype(str) + "%",
                    "Points closer to 80%": per_s["change"],
                    "Why (after)": per_s["why_after"]}), hide_index=True, width="stretch")
            st.caption("Not offered on purpose: changing the skills (that changes what is taught) and switching to "
                       "multiple choice (guessing would raise “percent correct” without real learning).")

            st.markdown("#### Rewrite the assignment")
            note = st.text_input("Anything else the SI should know? (optional)", key=f"note_{reader._slug(s_name)}",
                                 placeholder="e.g. keep it to one page; use real-world contexts")
            rewrite_panel(s_base, chosen, f"t4_{reader._slug(s_name)}", offered=offered, extra_note=note)

            with st.expander("Save these settings as a new assignment (without rewriting)"):
                s_save = st.text_input("Name", value=f"{s_base.name} (suggested)", key=f"sg_{reader._slug(s_name)}_n")
                if st.button("Save", key=f"sg_{reader._slug(s_name)}_save"):
                    mine.name = s_save.strip() or mine.name
                    tp.record_choice(prof_data, s_base.name, offered, chosen, [])
                    save_assignment(mine, reader.source_text(s_base.name))
        st.caption(f"Suggestions come from the twin's fixed rules, built only from published or fitted values "
                   f"(calibration.py), not from real students. The target is about {PEAK} correct (Rosenshine, 2012). "
                   f"Treat suggestions as ideas to check with your own judgment.")
    elif sug:
        st.info("Settings changed — press **Find the best changes** again.")

# ---------------------------------------------------------------------------
# Tab 5: versions and seating
# ---------------------------------------------------------------------------

with tab_versions:
    st.markdown("Should this assignment come in **1 to 4 versions**? The twin groups students only by how they are "
                "predicted to do on **this** assignment and regroups for every "
                "assignment. Each group gets the changes that help it most. Every version teaches the same skills "
                "and looks alike; versions are named by color, not level.")
    v_name = st.selectbox("Assignment", names, key="version_choice")
    v_base = in_context(lib[v_name])
    st.caption(describe(v_base))
    v_goal = st.radio("What matters most?", list(recommender.GOALS), format_func=recommender.GOALS.get,
                      key="version_goal", horizontal=True)
    v_key = (profile, n_students, int(seed), v_name, describe(v_base), v_goal)
    if st.button("Suggest versions", type="primary"):
        with st.spinner("Trying 1, 2, 3 and 4 versions (MIRROR's own calculation, no SI needed)…"):
            st.session_state["versions"] = dict(key=v_key, res=grouping.propose_versions(students, v_base, v_goal))
    vs = st.session_state.get("versions")
    group_of, colors = None, None
    if vs and vs["key"] == v_key:
        res = vs["res"]
        best_k = res["best_k"]
        helped = any(o["improvement"] > 1e-9 for o in res["options"].values())
        st.markdown(f"**Suggestion: {best_k} version{'s' if best_k > 1 else ''}.** "
                    + (nothing_helps(students, v_base, v_goal) if not helped else
                       "One version works about as well as more, so extra versions aren't worth the extra work."
                       if best_k == 1 else "Fewer versions would leave noticeably more students far from the 80% target."))
        st.dataframe(res["table"], hide_index=True, width="stretch")
        k_use = st.selectbox("Use this many versions", list(res["options"]),
                             index=list(res["options"]).index(best_k), key="k_use")
        opt = res["options"][k_use]
        group_of = opt["color_of"]
        colors = {v["color"]: v["hex"] for v in opt["versions"]}
        seat_now = st.session_state.get("seat_choice") or "Keep current seats"
        if seat_now.startswith("Sit together") and len(colors) < 2:
            seat_now = "Keep current seats"
        seated, _ = arrange_seats(v_base, seat_now, group_of, list(colors))
        all_versions_panel(v_base, opt, k_use, seat_now)
        for v in opt["versions"]:
            with st.container(border=True):
                st.markdown(chip(v["color"], v["hex"]) + f" **{v['n']} students** · predicted "
                            f"{v['success_low']:.0%}–{v['success_high']:.0%} correct on the assignment as it is now",
                            unsafe_allow_html=True)
                st.markdown("Changes: " + ("; ".join(p["change"] for p in v["plan"]) or (
                    "none — use " + ("the assignment you uploaded, " if reader.source_text(v_base.name) else "")
                    + f"“{v_base.name}”, as it is")))
                st.markdown("**Give to:** " + " · ".join(f"Desk {d}: {name}" for d, name in desk_list(v["students"],
                                                                                                    seated)))
                if v["plan"]:
                    with st.expander(f"Rewrite the {v['color']} version"):
                        rewrite_panel(v_base, [p["change"] for p in v["plan"]],
                                      version_key(v_base, k_use, v["color"]), version_label=v["color"])
        st.caption("Names are MIRROR's synthetic students, in the seats chosen under “Seating for this assignment”. "
                   "Names are never sent to the SI.")
        all_versions_download(v_base, opt, k_use, seated, seat_now)
        if k_use > 1:
            st.markdown("**Support groups in each version** (compared with the whole class)")
            st.dataframe(opt["fairness"], hide_index=True, width="stretch")
            for n in opt["notes"]:
                st.warning(n)
            st.caption("Grouping by predicted success is a form of ability grouping; research on tracking warns about "
                       "lower expectations for lower groups. Keep the same learning goal in every version, and decide "
                       "for yourself whether to use versions.")

    st.markdown("#### Seating for this assignment")
    seat_opts = ["Keep current seats", "Preferential seating: farthest from 80% at the front"]
    if group_of and len(set(group_of.values())) > 1:
        seat_opts.insert(1, "Sit together by version color")
    seat_choice = st.radio("Would you like to re-group the student desks?", seat_opts, key="seat_choice")
    st.caption("Seating does not change any prediction — the model has no rule for where a student sits.")
    s_students, s_room = arrange_seats(v_base, seat_choice, group_of, list(colors or {}))
    v_df = predict_class(s_students, v_base, with_range=False)
    if seat_choice.startswith("Sit together"):
        fig = s_room.build_figure(grade_label=f"Grade {grade}", color_by="version", version_of=group_of, version_colors=colors,
                                  title_note=f" — {v_base.name}")
    else:
        if group_of:
            fig = s_room.build_figure(grade_label=f"Grade {grade}", color_by="version", version_of=group_of, version_colors=colors,
                                      title_note=f" — {v_base.name}")
        else:
            fig = s_room.build_figure(grade_label=f"Grade {grade}", color_by="prediction", predictions=v_df, title_note=f" — {v_base.name}")
    fig.update_layout(height=520, title_font_size=13)
    st.plotly_chart(fig, width="stretch", key="seat_fig")
    if seat_choice != seat_opts[0]:
        if st.button("Save as my seating chart"):
            chart = seating_chart_path()
            chart.parent.mkdir(parents=True, exist_ok=True)
            if chart.exists():
                shutil.copy(chart, chart.with_suffix(".backup.csv"))
            s_room.save_seating_chart(chart)
            st.session_state["flash"] = ("Saved seating_chart.csv (the old one was copied to "
                                         "seating_chart.backup.csv).")
            st.rerun()
        st.caption("Replaces seating_chart.csv; the previous chart is kept as seating_chart.backup.csv.")

# ---------------------------------------------------------------------------
# Tab 6: teacher setup
# ---------------------------------------------------------------------------

with tab_setup:
    prof_data = tp.load(st.session_state.get("teacher", ""))
    done = tp.setup_done(prof_data)
    st.markdown("Ten short practice lessons (about a minute each) so MIRROR learns which changes **you** like. "
                "This is optional — you can skip it, and MIRROR also learns from the changes you tick in tab 4.")
    st.info("How this is used: your choices are shown next to future suggestions, and your notes and clear habits "
            "are given to the SI as examples when it rewrites. Predictions never change. Be aware that MIRROR copies "
            "your judgment — if you're new to a subject or a class, treat your early choices as a starting point.")
    st.progress(done / len(tp.SETUP_LESSONS), text=f"{done} of {len(tp.SETUP_LESSONS)} lessons done"
                + (" · setup skipped" if prof_data.get("skipped_setup") else ""))
    if not prof_data.get("skipped_setup") and done < len(tp.SETUP_LESSONS):
        if st.button("Skip setup"):
            prof_data["skipped_setup"] = True
            tp.save(prof_data)
            st.rerun()
    todo = [i for i in range(len(tp.SETUP_LESSONS)) if str(i) not in prof_data["setup"]]
    if "setup_next" in st.session_state:
        st.session_state["setup_lesson"] = st.session_state.pop("setup_next")
    st.session_state.setdefault("setup_lesson", todo[0] if todo else 0)
    lesson = st.selectbox("Lesson", range(len(tp.SETUP_LESSONS)),
                          format_func=lambda i: f"{i + 1}. {tp.SETUP_LESSONS[i][0]}"
                          + ("  (done)" if str(i) in prof_data["setup"] else ""), key="setup_lesson")
    title, l_a, l_prof, l_seed = tp.SETUP_LESSONS[lesson]
    l_cache = st.session_state.setdefault("setup_cache", {})
    if lesson not in l_cache:
        with st.spinner("Preparing the lesson…"):
            l_students = generate_class(24, seed=l_seed, school_type=l_prof)
            l_cache[lesson] = recommender.recommend(l_students, l_a, "average")
    l_rec = l_cache[lesson]
    with st.container(border=True):
        st.markdown(f"**{title}** — a {cal.SCHOOL_TYPES[l_prof]['label'].lower()} class of 24 synthetic students.")
        st.caption(describe(l_a))
        plan = l_rec["plan"] or []
        st.markdown("**MIRROR suggests:** " + ("; ".join(p["change"] for p in plan) or "no changes"))
        for p in plan:
            st.caption(f"{p['change']}: {p['why']}")
        verdict = st.radio("Your view", ["Agree", "I'd change it"], horizontal=True, key=f"verdict_{lesson}")
        offered = [dict(change=p["change"], setting=p["setting"]) for p in plan]
        keep, added = [p["change"] for p in plan], []
        if verdict == "I'd change it":
            keep = st.multiselect("Keep these suggested changes", keep, default=keep, key=f"keep_{lesson}")
            others = [dict(change=r["change"], setting=r["setting"]) for _, r in l_rec["singles"].iterrows()
                      if r["change"] not in keep and r["change"] not in [p["change"] for p in plan]]
            add_labels = st.multiselect("Add these changes", [o["change"] for o in others], key=f"add_{lesson}")
            added = [o for o in others if o["change"] in add_labels]
        note = st.text_input("Note for the SI (optional)", key=f"lnote_{lesson}",
                             placeholder="e.g. I avoid group work on new skills")
        if st.button("Save and go to the next lesson", type="primary", key=f"lsave_{lesson}"):
            tp.record_setup(prof_data, lesson, offered, keep, added, note)
            left = [i for i in range(len(tp.SETUP_LESSONS)) if str(i) not in prof_data["setup"]]
            if left:
                st.session_state["setup_next"] = left[0]
            st.rerun()

    acc = tp.acceptance(prof_data)
    if acc:
        st.markdown("#### What MIRROR has learned about you")
        st.dataframe(pd.DataFrame([{"Kind of change": tp.KIND_NAMES.get(k, k), "Accepted": a_, "Offered": n_,
                                    "Share": f"{a_ / n_:.0%}"} for k, (a_, n_) in sorted(acc.items())]),
                     hide_index=True, width="stretch")
        lines = tp.notes_for_prompt(prof_data)
        if lines:
            st.markdown("Given to the SI when it rewrites:\n" + "\n".join(f"- {x}" for x in lines))

# ---------------------------------------------------------------------------
# Tab 7: evidence checks
# ---------------------------------------------------------------------------

def school_list_section():
    st.markdown("#### School list (SAT / ACT / ERB)")
    d = school_scores.load_list()
    pending = {c: e for c, e in d.items() if e.get("status") == "pending"}
    approved = {c: e for c, e in d.items() if e.get("status") == "approved"}
    if not pending:
        st.caption("No schools waiting to be checked.")
    for c, e in pending.items():
        with st.container(border=True):
            st.markdown(f"**{e.get('name') or '(no name)'}** · code {c} · {e['test']} · class of {e.get('class_year')}"
                        f" · sent by {e.get('submitted_by')} on {e.get('submitted')}")
            st.caption("Source: " + (e.get("source") or "none given"))
            st.json(e.get("parts", {}), expanded=False)
            lv = school_scores.levels_from_entry(e)
            if lv:
                st.caption(school_scores.describe_levels(lv))
            b1, b2 = st.columns(2)
            if b1.button("Approve (I checked it against the source)", key=f"ok_{c}"):
                school_scores.set_status(c, "approved")
                st.rerun()
            if b2.button("Reject", key=f"no_{c}"):
                school_scores.set_status(c, "rejected")
                st.rerun()
    if approved:
        st.dataframe(pd.DataFrame([{"Code": c, "School": e.get("name"), "Test": e["test"],
                                    "Class of": e.get("class_year"), "Source": e.get("source"),
                                    "Approved": e.get("approved")} for c, e in approved.items()]),
                     hide_index=True)
        rm = st.selectbox("Remove a school from the list", [""] + list(approved), key="school_rm")
        if rm and st.button("Remove", key="school_rm_btn"):
            school_scores.set_status(rm, "rejected")
            st.rerun()
    st.divider()


def evidence_tab():
    school_list_section()
    st.markdown("#### Rate many NAEP questions at once (spreadsheet)")
    st.markdown("Fill in one row per released NAEP question: its text and its real national percent correct "
                "(from the NAEP Questions Tool, nces.ed.gov/nationsreportcard/nqt). Upload the file, and the SI "
                "rates each question **from its text only** — the percent correct is saved after the rating, so the "
                "test stays fair.")
    st.download_button("Download the blank spreadsheet (CSV)", naep_rate.batch_template(),
                       file_name="naep_questions_template.csv")
    batch_file = st.file_uploader("Upload your filled-in spreadsheet (CSV)", type=["csv"], key="naep_batch")
    if batch_file is not None:
        try:
            bdf = naep_rate.read_batch(batch_file)
            st.caption(f"{len(bdf)} question(s) found in the file. Already-rated questions are skipped. "
                       "About 30 seconds per question.")
            if st.button(f"Rate {len(bdf)} question(s) with SI", type="primary"):
                bar = st.progress(0.0)
                lines = naep_rate.rate_batch(
                    bdf, ask_ai(),
                    on_progress=lambda i, n, q: bar.progress(i / max(n, 1), text=f"Rating {q}…" if q else "Done"))
                st.session_state["naep_batch_result"] = lines
        except ValueError as e:
            st.error(str(e))
    for line in st.session_state.get("naep_batch_result", []):
        st.caption(line)

    st.divider()
    st.markdown("#### Or rate one NAEP question")
    st.markdown("Open the NAEP Questions Tool (nces.ed.gov/nationsreportcard/nqt). Copy a question's text — "
                "**don't look at its results yet**. The SI rates it and the rating is saved first; then you type the "
                "real national percent correct. Rating before looking is what makes the test fair.")
    with st.form("naep_form", clear_on_submit=True):
        c = st.columns(3)
        n_id = c[0].text_input("Question ID", placeholder="e.g. 2019-8M3 #12")
        n_year = c[1].text_input("Year", placeholder="2019")
        n_grade = c[2].text_input("Grade", value="8")
        n_text = st.text_area("Question text (include answer choices if multiple choice)", height=140)
        go = st.form_submit_button("Rate with SI and save", type="primary")
    if go:
        try:
            with st.spinner("Rating the question twice and checking the quotes…"):
                row, flags = naep_rate.rate(n_id, n_year, n_grade, n_text, ask_ai())
                naep_rate.add(row)
            st.session_state["naep_last"] = row["item_id"]
            st.success(f"Saved the SI's rating for {row['item_id']}: skills {row['skills'] or '(none)'}, difficulty "
                       f"{row['difficulty']}, steps {row['steps']}, reading load {row['reading_load']}, "
                       f"{TYPE_NAMES[row['item_type']].lower()}.")
            for f in flags:
                st.caption("Check: " + f)
        except (reader.ReaderError, ValueError) as e:
            st.error(str(e))
        except Exception as e:          # noqa: BLE001
            st.error(f"The SI could not be reached: {e}")

    naep = naep_rate.load()
    waiting = naep[naep["actual_pct_correct"].isna()]["item_id"].astype(str).tolist()
    if waiting:
        with st.form("naep_actual"):
            st.markdown("**Now type the real result** (only after the rating is saved)")
            last = st.session_state.get("naep_last")
            q = st.selectbox("Question", waiting, index=waiting.index(last) if last in waiting else 0)
            c = st.columns(5)
            pct = c[0].number_input("National % correct", 0.0, 100.0, step=1.0, value=None)
            extra = {col: c[i + 1].number_input(lbl, 0.0, 100.0, step=1.0, value=None)
                     for i, (col, lbl) in enumerate((("actual_pct_frl", "% eligible for school lunch"),
                                                     ("actual_pct_not_frl", "% not eligible"),
                                                     ("actual_pct_ell", "% English learners"),
                                                     ("actual_pct_iep", "% students with disabilities")))}
            if st.form_submit_button("Save real result"):
                if pct is None:
                    st.error("Type the national percent correct.")
                else:
                    naep_rate.set_actual(q, pct, **{k: v for k, v in extra.items() if v is not None})
                    st.rerun()
    n_done = int(naep["actual_pct_correct"].notna().sum())
    st.caption(f"{len(naep)} question(s) rated, {n_done} with a real result. The validation report needs at least 5 "
               "(aim for 25–30). If you ever edit validation/naep_items.csv in Numbers, save it with "
               "File → Export To → CSV.")
    if len(naep):
        st.dataframe(naep, hide_index=True, width="stretch")

    st.divider()
    st.markdown("#### Validation report")
    st.caption("Realistic students, NAEP test, SI reader consistency, fairness audit (including race and gender on "
               "10,000 synthetic students), version fairness, and the ASSISTments learning-gain check.")
    if st.button("Run the validation report"):
        import validate
        with st.spinner("Running all checks on 10,000 synthetic students (about a minute)…"):
            validate.main()
        st.session_state["report"] = validate.REPORT.read_text()
    if "report" in st.session_state:
        st.markdown(st.session_state["report"])


if tab_evidence is not None:
    with tab_evidence:
        evidence_tab()
