"""
app.py — MIRROR, the classroom digital twin: the teacher app (Streamlit).

Run:   streamlit run app.py

1 · Assignment          upload a blank assignment; AI reads it and fills in the settings
                        automatically ("AI read this as ..."); fixing anything is optional
2 · Predictions         every synthetic student: predicted % correct, chance of finishing,
                        expected gain with a range, reasons; 3D classroom; fairness check
3 · Change and re-test  change any setting by hand and compare before vs. after
4 · Suggestions and     the twin tries every change; the TEACHER ticks which to make; AI
    rewrite             rewrites the assignment; every problem is checked; Word download
5 · Versions and        should this assignment come in 1-4 versions? who gets which; seat
    seating             the class by version color or with preferential seating
6 · Teacher setup       10 short practice lessons so MIRROR learns your preferences (optional)
7 · Evidence checks     rate NAEP questions with AI; run the validation report

All students are synthetic. The AI sees only the blank assignment (and your
optional answer key) — never student information.
"""

from __future__ import annotations

import copy
import shutil
from pathlib import Path

import pandas as pd
import streamlit as st

import calibration as cal
import grouping
import main as samples
import naep_rate
import reader
import recommender
import rewriter
import subjects
import teacher_profile as tp
from assignments import (FEEDBACK, ITEM_TYPES, Assignment, compare_versions, equity_report, load_approved,
                         predict_class)
from classroom import ChartMismatch, Classroom
from students import generate_class

VERSION = "3.0"
UPLOAD_DIR = Path("uploads")
SEATING_CHART = Path("seating_chart.csv")
SKILL_NAMES = {k: v[0] for k, v in cal.SKILLS.items()}
MISC_NAMES = {k: v[1] for k, v in cal.MISCONCEPTIONS.items()}
LABELS = reader.LABELS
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
    """Saved assignments first, then the built-in samples."""
    items = {}
    for a in load_approved():
        items[a.name] = a
    for a in [samples.ORIGINAL, samples.REVISED] + samples.OTHER_ASSIGNMENTS:
        items.setdefault(a.name, a)
    return items


def build_room(students, n):
    room = Classroom(n_desks=max(20, n))
    if SEATING_CHART.exists():
        try:
            room.seat_from_chart(students, SEATING_CHART)
            return room
        except (ChartMismatch, ValueError):
            pass
    room.seat_students(students)
    return room


def chip(color: str, hexcode: str) -> str:
    return f'<span class="mirror-chip" style="background:{hexcode}">{color}</span>'


def nice_table(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame({
        "Student": df["student_id"],
        "Desk": df["desk"],
        "Starting level": df["current_score"],
        "Predicted correct": (df["pct_correct"] * 100).round(0).astype(int).astype(str) + "%",
        "Chance of finishing": (df["completion_prob"] * 100).round(0).astype(int).astype(str) + "%",
        "Expected gain (pts)": df["expected_gain"],
    })
    if "gain_low" in df:
        out["Range"] = df["gain_low"].round(1).astype(str) + " – " + df["gain_high"].round(1).astype(str)
    out["Why"] = df["why"]
    return out


def summary_metrics(df: pd.DataFrame, before: pd.DataFrame | None = None):
    def m(d):
        out = dict(correct=d["pct_correct"].mean() * 100, gain=d["expected_gain"].mean(),
                   benefit=(d["expected_gain"] >= 1.0).mean() * 100, finish=d["completion_prob"].mean() * 100)
        if "gain_low" in d:
            out.update(low=d["gain_low"].mean(), high=d["gain_high"].mean())
        return out
    now = m(df)
    old = m(before) if before is not None else None

    def delta(k, fmt):
        return None if old is None else fmt.format(now[k] - old[k])
    c = st.columns(4)
    c[0].metric("Predicted correct (class)", f"{now['correct']:.0f}%", delta("correct", "{:+.0f} pts"))
    c[1].metric("Average expected gain", f"{now['gain']:.2f} pts", delta("gain", "{:+.2f}"),
                help=(f"Likely range {now['low']:.1f}–{now['high']:.1f} points. " if "low" in now else "")
                + "Gains rest on assumptions in calibration.py; the range shows how much they could vary.")
    c[2].metric("Students gaining ≥ 1 pt", f"{now['benefit']:.0f}%", delta("benefit", "{:+.0f} pts"))
    c[3].metric("Chance of finishing (avg)", f"{now['finish']:.0f}%", delta("finish", "{:+.0f} pts"))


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
    if setting == "item_type":
        return st.selectbox(label, ITEM_TYPES, index=ITEM_TYPES.index(value) if value in ITEM_TYPES else 0,
                            key=key, format_func=TYPE_NAMES.get)
    return st.toggle(label, bool(value), key=key)


def settings_form_fields(subject: str, values: dict, key: str) -> dict:
    """All settings for one subject, laid out in three columns. Returns new values."""
    pk = subjects.pack(subject)
    out = {"subject": subject}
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
        for s in ("scaffolded", "worked_examples", "group_work", "homework", "requires_internet"):
            out[s] = setting_widget(s, values.get(s), f"{key}_{s}")
    with c3:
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


# ---------------------------------------------------------------------------
# The rewrite panel (used in tab 4 and for each version in tab 5)
# ---------------------------------------------------------------------------

def rewrite_panel(base: Assignment, changes: list[str], key: str, version_label: str = "",
                  offered: list[dict] | None = None, extra_note: str = ""):
    """AI rewrite → 3 AI solves + program check → flags → confirm → Word download."""
    src = reader.source_text(base.name)
    if src is None:
        st.info("This is a built-in sample with no assignment text, so it can't be rewritten. Upload an "
                "assignment in **1 · Assignment** to rewrite it.")
        return
    teacher_key = reader.key_text(base.name)
    if not teacher_key:
        up_key = st.file_uploader("Your answer key for the original (optional). If you add one, the AI keeps your "
                                  "answers and any difference is flagged.", type=["pdf", "png", "jpg", "jpeg", "txt"],
                                  key=f"{key}_keyup")
        if up_key is not None and st.button("Use this answer key", key=f"{key}_keybtn"):
            UPLOAD_DIR.mkdir(exist_ok=True)
            path = UPLOAD_DIR / f"key_{Path(up_key.name).name}"
            path.write_bytes(up_key.getvalue())
            try:
                text, _ = reader.get_text(path, ask_ai())
                reader.save_key_text(base.name, text)
                st.rerun()
            except Exception as e:      # noqa: BLE001 — show any reading problem to the teacher
                st.error(f"Could not read the answer key: {e}")
    else:
        st.caption("Using your answer key for this assignment.")

    run_key = f"rw_{key}"
    sig = (base.name, tuple(changes), version_label, extra_note)
    if st.button("Rewrite with AI and check every problem", type="primary", key=f"{key}_go",
                 disabled=not changes):
        profile = tp.load()
        notes = tp.notes_for_prompt(profile) + ([f'Teacher note: "{extra_note}"'] if extra_note.strip() else [])
        if offered is not None:
            tp.record_choice(profile, base.name, offered, changes, [], extra_note)
        try:
            with st.spinner("Rewriting, then solving every problem three times and checking the math…"):
                res = rewriter.check_rewrite(src, base.subject, changes, ask_ai(), teacher_key, notes,
                                             f"{version_label} version" if version_label else "")
            st.session_state[run_key] = dict(sig=sig, res=res)
        except (reader.ReaderError, rewriter.RewriteError) as e:
            st.error(str(e))
        except Exception as e:          # noqa: BLE001 — network problems, API errors
            st.error(f"The AI could not be reached: {e}")
    if not changes:
        st.caption("Tick at least one change to rewrite.")

    got = st.session_state.get(run_key)
    if not got:
        return
    if got["sig"] != sig:
        st.info("The chosen changes are different from the last rewrite. Press the button again to rewrite.")
        return
    res = got["res"]
    rw, checks, counts = res["rewrite"], res["checks"], res["counts"]
    c = st.columns(3)
    c[0].metric("Checked and agreed", counts["ok"])
    c[1].metric("Flagged", counts["flag"])
    c[2].metric("Open-ended (you check)", counts["teacher"])
    if counts["flag"]:
        st.warning(f"{counts['flag']} problem(s) were flagged. Fix them below, or rewrite again.")

    table = pd.DataFrame([{"#": x["id"], "Problem": x["text"], "Answer key": x["answer"],
                           "3 AI solutions": " | ".join(a or "—" for a in x["solves"]),
                           "Program check": {"pass": "passed", "fail": "FAILED", "n/a": "—"}[x["program"]],
                           "Status": {"ok": "Agreed", "flag": "FLAGGED", "teacher": "You check"}[x["status"]],
                           "Why": "; ".join(x["reasons"])} for x in checks])
    st.dataframe(table, hide_index=True, width="stretch")

    flagged = [x for x in checks if x["status"] == "flag"]
    if flagged:
        with st.form(f"{key}_fix"):
            st.markdown("**Fix flagged problems** (edit the problem or the answer, then re-check)")
            edits = {}
            for x in flagged:
                st.markdown(f"Problem {x['id']} — " + "; ".join(x["reasons"]))
                cc = st.columns([3, 2])
                edits[x["id"]] = (cc[0].text_area("Problem", x["text"], key=f"{key}_t{x['id']}", height=80),
                                  cc[1].text_input("Answer", x["answer"], key=f"{key}_a{x['id']}"))
            if st.form_submit_button("Re-check"):
                for sec in rw["sections"]:
                    for p in sec["problems"]:
                        if p["id"] in edits:
                            p["text"], p["answer"] = edits[p["id"]]
                            p["original_key_answer"] = ""
                with st.spinner("Solving three more times and checking…"):
                    solves = rewriter.solve_three_times(rw, ask_ai())
                    res["checks"] = rewriter.check_all(rw, solves)
                    res["counts"] = {k: sum(c["status"] == k for c in res["checks"]) for k in ("ok", "flag", "teacher")}
                st.rerun()

    with st.expander("Read the new assignment"):
        st.text(rewriter.to_text(rw))
        if rw.get("change_notes"):
            st.markdown("**What the AI changed:** " + " · ".join(map(str, rw["change_notes"])))

    ok = st.checkbox("I read the new assignment and its answer key, and checked every flagged and open-ended "
                     "problem.", key=f"{key}_confirm")
    fname = f"{reader._slug(base.name)}{'_' + version_label.lower() if version_label else ''}_revised.docx"
    st.download_button("Download Word file (.docx)", rewriter.build_docx(rw, checks, version_label),
                       file_name=fname, disabled=not ok, type="primary", key=f"{key}_dl",
                       mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                       on_click=rewriter.log_download, args=(base.name, res, version_label, True))
    if not ok:
        st.caption("The download unlocks after you tick the box. AI can make math mistakes; the checks reduce "
                   "them but can't rule them out.")


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

with st.sidebar:
    st.markdown("### Your subject")
    subj_keys = list(subjects.SUBJECTS)
    subject = st.selectbox("Subject you teach", subj_keys, format_func=subjects.label, key="subject",
                           help="Sets how the AI reads new assignments. Algebra 1 also tracks skill-by-skill "
                                "knowledge and misconceptions; other subjects use the general layer (difficulty, "
                                "reading, technical vocabulary, math demand, supports).")
    st.markdown("### Your class")
    profile = st.selectbox("Kind of class", list(cal.CLASS_PROFILES),
                           format_func=lambda p: p.replace("_", "-").capitalize())
    n_students = st.slider("Number of students", 20, 30, samples.N_STUDENTS)
    seed = st.number_input("Which made-up class", 1, 9999, samples.SEED,
                           help="Each number creates a different set of made-up students with the same settings. "
                                "Keep the same number to see the same students every time.")
    st.caption(f"{cal.GRADE_LABEL}. All students are synthetic (made up). No real student data is used.")

    st.divider()
    st.markdown("### AI reader")
    ai = reader.which_ai()
    if "ask_ai" in st.session_state:
        st.success("Ready (test mode)")
    elif ai:
        st.success(f"Ready — using {'Google Gemini' if ai == 'gemini' else 'Anthropic Claude'}")
    else:
        st.warning("Needs an API key")
    with st.expander("Add or change API key", expanded=not ai):
        service = st.radio("AI service", ["Google Gemini", "Anthropic Claude"], horizontal=True)
        key_in = st.text_input("Paste your API key", type="password")
        if st.button("Save key") and key_in.strip():
            Path("gemini_api_key.txt" if service == "Google Gemini" else "api_key.txt").write_text(key_in.strip())
            st.rerun()
        st.caption("Saved on this computer only (never uploaded to GitHub). If both keys are saved, Gemini is used.")
    st.caption(f"MIRROR version {VERSION}")

# after saving, show the new assignment in every list
if "pending_select" in st.session_state:
    name = st.session_state.pop("pending_select")
    for k in ("predict_choice", "change_choice", "suggest_choice", "version_choice"):
        st.session_state[k] = name

students = generate_class(n_students, seed=int(seed), profile=profile)
room = build_room(students, n_students)
lib = library()
names = list(lib)

st.markdown(f"""<div class="mirror-head"><div class="word">MIRR<span>O</span>R</div>
<div class="sub">Classroom digital twin — test an assignment on a synthetic class before you teach it.</div></div>""",
            unsafe_allow_html=True)
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))

tabs = st.tabs(["1 · Assignment", "2 · Predictions", "3 · Change and re-test", "4 · Suggestions and rewrite",
                "5 · Versions and seating", "6 · Teacher setup", "7 · Evidence checks"])
tab_upload, tab_predict, tab_change, tab_suggest, tab_versions, tab_setup, tab_evidence = tabs

# ---------------------------------------------------------------------------
# Tab 1: upload — automatic reading
# ---------------------------------------------------------------------------

with tab_upload:
    st.markdown(f"Upload a **blank** {subjects.label(subject)} assignment (PDF, screenshot, or text file). "
                "The AI reads it twice, checks every answer against the page, and fills in the settings for you. "
                "You don't have to rate anything. Change the subject in the sidebar.")
    up = st.file_uploader("Assignment file", type=["pdf", "png", "jpg", "jpeg", "txt"], key="up_assign")
    up_key = st.file_uploader("Answer key (optional)", type=["pdf", "png", "jpg", "jpeg", "txt"], key="up_key",
                              help="Used later when the AI rewrites this assignment. If you skip it, the AI writes "
                                   "the answer key and every answer is checked.")
    if up is not None and st.button("Read it", type="primary"):
        UPLOAD_DIR.mkdir(exist_ok=True)
        path = UPLOAD_DIR / Path(up.name).name
        path.write_bytes(up.getvalue())
        try:
            caller = ask_ai()
            with st.spinner("Reading the assignment twice and checking every answer against the page…"):
                result = reader.analyze(path, caller, subject)
                final, flags = reader.auto_settings(result)
                name = reader.unique_name(path.stem)
                saved = reader.save_result(path.name, result, name, final)
                if up_key is not None:
                    kpath = UPLOAD_DIR / f"key_{Path(up_key.name).name}"
                    kpath.write_bytes(up_key.getvalue())
                    reader.save_key_text(name, reader.get_text(kpath, caller)[0])
            st.session_state["last_read"] = dict(result=result, final=final, flags=flags, name=saved.name,
                                                 file=path.name, has_key=up_key is not None)
            st.session_state["pending_select"] = saved.name
            st.rerun()
        except ValueError as e:
            st.error(f"The AI's reading could not be used: {e}")
        except reader.ReaderError as e:
            st.error(str(e))
        except Exception as e:          # noqa: BLE001 — network problems, API errors
            st.error(f"The AI could not be reached: {e}")

    lr = st.session_state.get("last_read")
    if lr:
        st.markdown(f"#### {lr['name']}")
        st.markdown(f'<div class="mirror-read"><b>AI read this as:</b> {reader.summary_line(lr["final"])}</div>',
                    unsafe_allow_html=True)
        st.caption(f"Read from {lr['file']} via {lr['result']['how']}. Saved — it is already in every assignment "
                   f"list." + (" Your answer key was saved with it." if lr.get("has_key") else ""))
        if lr["flags"]:
            st.warning("Worth a look:\n\n" + "\n".join(f"- {f}" for f in lr["flags"]))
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
        with st.expander("Text the AI read, and its evidence"):
            st.text(lr["result"]["text"])
            ev = pd.DataFrame([{"Setting": LABELS[s], "AI answer": reader._nice(s, r["value"]),
                                "Quote from the page": r["evidence"], "Note": r["note"]}
                               for s, r in lr["result"]["combined"].items()])
            st.dataframe(ev, hide_index=True, width="stretch")

# ---------------------------------------------------------------------------
# Tab 2: predictions
# ---------------------------------------------------------------------------

with tab_predict:
    choice = st.selectbox("Assignment", names, key="predict_choice")
    a = lib[choice]
    st.caption(describe(a))
    df = predict_class(students, a)
    summary_metrics(df)

    with st.expander("What do these numbers mean?"):
        st.markdown(f"""
- **Predicted correct** — the share of the problems a student is predicted to get right on their own. This is the
  number the twin can be tested on: the NAEP check compares it with how real students did on released questions.
- **Chance of finishing** — how likely the student is to complete the assignment (attendance, and barriers such as
  no home internet for online homework or a long task with low persistence).
- **Expected gain** — how much the student might learn from this one assignment, in points on a 0–100 scale where
  10 points = one standard deviation. It is largest when a student gets about **{PEAK} right** (challenging but
  doable; Rosenshine, 2012), and grows with feedback and with a problem that targets a misconception the student
  actually has. It is multiplied by the chance of finishing. One well-matched assignment tops out around
  {cal.MODEL_WEIGHTS['max_effect_sd'] * cal.POINTS_PER_SD:.1f} points — an **assumption**, not a measured value.
- **Range** — the model is rerun {cal.UNCERTAINTY_DRAWS} times with every assumed weight moved up to
  ±{cal.UNCERTAINTY:.0%}; the range is the 10th–90th percentile. A wide range means "we're not sure".
- **Students gaining ≥ 1 pt** — a simple count of who is predicted to learn something noticeable.

These are predictions for **synthetic** students from fixed rules. Use them to compare versions of an assignment,
not to judge a real student.
""")

    left, right = st.columns([3, 2])
    with left:
        fig = room.build_figure(color_by="prediction", predictions=df, title_note=f" — {a.name}")
        fig.update_layout(height=560, title_font_size=13)
        st.plotly_chart(fig, width="stretch")
        st.caption("Red = little predicted gain, green = more. Hover over a desk for that student's details.")
    with right:
        st.markdown("**Students who need attention first**")
        for _, r in df.head(5).iterrows():
            st.markdown(f"- **{r['student_id']}** (desk {r['desk']}): {r['pct_correct']:.0%} correct, "
                        f"gain {r['expected_gain']:.1f} — {r['why']}")

    st.markdown("**Every student**")
    st.dataframe(nice_table(df), hide_index=True, width="stretch")
    st.download_button("Download predictions (CSV)", df.drop(columns=["race_ethnicity", "gender"]).to_csv(index=False)
                       .encode(), file_name=f"predictions_{reader._slug(a.name)}.csv")

    with st.expander("Fairness check"):
        st.caption("Support groups in this class (n shown). Groups in one class are small, so differences are flags "
                   "to look into, not conclusions. Race and gender are never used to make predictions; they are "
                   "audited on 10,000 synthetic students in the validation report (tab 7), because in one class "
                   "those groups are too small to mean anything.")
        cols = st.columns(3)
        for col, (c, title) in zip(cols, (("frl", "Free/reduced lunch"), ("ell", "English learner"),
                                          ("iep", "IEP"))):
            with col:
                st.markdown(f"By **{title}**")
                t = equity_report(df, c)
                t.index = t.index.map(yes_no)
                st.dataframe(t, width="stretch")

    with st.expander("Look at one student"):
        sid = st.selectbox("Student", [s.student_id for s in students])
        s = next(x for x in students if x.student_id == sid)
        t = s.traits
        c = st.columns(3)
        c[0].markdown(f"**Scores**  \nMath {s.scores.math} · Reading {s.scores.reading}  \n"
                      f"Science {s.scores.science} · Writing {s.scores.writing}  \n"
                      f"Attendance {s.profile.attendance_rate:.0%}  \n"
                      f"IEP: {yes_no(s.profile.has_iep)} · 504: {yes_no(s.profile.has_504_plan)}  \n"
                      f"English learner: {yes_no(s.ses.english_language_learner)}  \n"
                      f"Home internet: {yes_no(s.ses.home_internet)}")
        c[1].markdown(f"**Learner traits (1–5)**  \nConfidence in math {t.self_efficacy} · Math anxiety "
                      f"{t.math_anxiety}  \nBelonging {t.belonging} · Persistence {t.persistence}  \n"
                      f"Help-seeking {t.help_seeking}")
        c[2].markdown("**Algebra 1 skill knowledge**  \n" + "  \n".join(
            f"{SKILL_NAMES[k]}: {v:.0%}" for k, v in s.knowledge.items()))
        st.markdown("**Misconceptions:** " + (", ".join(MISC_NAMES[m] for m in s.misconceptions) or "none"))

# ---------------------------------------------------------------------------
# Tab 3: change and re-test
# ---------------------------------------------------------------------------

with tab_change:
    base_name = st.selectbox("Start from", names, key="change_choice")
    base = lib[base_name]
    st.caption("Original: " + describe(base))
    k = f"ch_{reader._slug(base_name)}"
    with st.expander("Change the assignment", expanded=True):
        vals = settings_form_fields(base.subject, as_settings(base), k)

    revised = None
    try:
        revised = Assignment(name=f"{base.name} (changed)", **vals)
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
            fig = room.build_figure(color_by="prediction", predictions=d, title_note="")
            fig.update_layout(title=title, height=430, showlegend=False)
            col.plotly_chart(fig, width="stretch", key=f"fig_{title}")

        st.markdown("**Change for each student** (biggest improvement first)")
        st.dataframe(pd.DataFrame({
            "Student": per["student_id"], "Gain before": per["gain_before"], "Gain after": per["gain_after"],
            "Change": per["change"],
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
    st.markdown("The twin tries **every change you could make** (and every combination of up to three) on the same "
                "students and suggests the ones predicted to help **this class** most. **You choose** which changes "
                "to make; then the AI can rewrite the assignment with them.")
    s_name = st.selectbox("Assignment", names, key="suggest_choice")
    s_base = lib[s_name]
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
        prof_data = tp.load()
        if not rec["plan"]:
            st.success("No change in the list is predicted to help this class. The assignment already fits "
                       "these students well.")
        else:
            st.markdown(f"**Suggested:** {recommender.GOALS[goal].lower()} goes from "
                        f"{recommender.fmt(rec['base_score'], goal)} to {recommender.fmt(rec['best_score'], goal)} "
                        f"{units} ({recommender.fmt(rec['best_score'] - rec['base_score'], goal, sign=True)}).")
            if rec["holds_up_ok"]:
                st.success(f"Holds up: beats the original in {rec['holds_up']:.0%} of 200 re-tests with the model's "
                           "assumed weights shifted up to ±40%.")
            else:
                st.warning(f"Uncertain: beats the original in only {rec['holds_up']:.0%} of 200 re-tests. The benefit "
                           "depends on assumptions in calibration.py; use your judgment.")
            for line in recommender.gap_sentences(rec):
                st.markdown(f"- {line}")

        st.markdown("#### Choose the changes")
        st.caption("Suggested changes are ticked. Untick any you don't want, or tick others. "
                   + ("Your past choices are shown under each change." if tp.acceptance(prof_data) else ""))
        plan_labels = [p["change"] for p in rec["plan"] or []]
        singles = rec["singles"]
        offered = [dict(change=r["change"], setting=r["setting"]) for _, r in singles.iterrows()
                   if r["change"] in plan_labels or r["improvement"] > 0]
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
                    "Student": per_s["student_id"], "Gain before": per_s["gain_before"],
                    "Gain after": per_s["gain_after"], "Change": per_s["change"],
                    "Why (after)": per_s["why_after"]}), hide_index=True, width="stretch")
            st.caption("Not offered on purpose: changing the skills (that changes what is taught) and switching to "
                       "multiple choice (guessing would raise “percent correct” without real learning).")

            st.markdown("#### Rewrite the assignment")
            note = st.text_input("Anything else the AI should know? (optional)", key=f"note_{reader._slug(s_name)}",
                                 placeholder="e.g. keep it to one page; use real-world contexts")
            rewrite_panel(s_base, chosen, f"t4_{reader._slug(s_name)}", offered=offered, extra_note=note)

            with st.expander("Save these settings as a new assignment (without rewriting)"):
                s_save = st.text_input("Name", value=f"{s_base.name} (suggested)", key=f"sg_{reader._slug(s_name)}_n")
                if st.button("Save", key=f"sg_{reader._slug(s_name)}_save"):
                    mine.name = s_save.strip() or mine.name
                    tp.record_choice(prof_data, s_base.name, offered, chosen, [])
                    save_assignment(mine, reader.source_text(s_base.name))
        st.caption(f"Suggestions come from the twin's fixed rules, which rest mostly on assumptions (calibration.py), "
                   f"not from real students. Learning is assumed to peak when a student gets about {PEAK} right "
                   f"(Rosenshine, 2012). Treat suggestions as ideas to check with your own judgment.")
    elif sug:
        st.info("Settings changed — press **Find the best changes** again.")

# ---------------------------------------------------------------------------
# Tab 5: versions and seating
# ---------------------------------------------------------------------------

with tab_versions:
    st.markdown("Should this assignment come in **1 to 4 versions**? The twin groups students only by how they are "
                "predicted to do on **this** assignment (from their current skill knowledge) and regroups for every "
                "assignment. Each group gets the changes that help it most. Every version teaches the same skills "
                "and looks alike; versions are named by color, not level.")
    v_name = st.selectbox("Assignment", names, key="version_choice")
    v_base = lib[v_name]
    st.caption(describe(v_base))
    v_goal = st.radio("What matters most?", list(recommender.GOALS), format_func=recommender.GOALS.get,
                      key="version_goal", horizontal=True)
    v_key = (profile, n_students, int(seed), v_name, describe(v_base), v_goal)
    if st.button("Suggest versions", type="primary"):
        with st.spinner("Trying 1, 2, 3 and 4 versions…"):
            st.session_state["versions"] = dict(key=v_key, res=grouping.propose_versions(students, v_base, v_goal))
    vs = st.session_state.get("versions")
    group_of, colors = None, None
    if vs and vs["key"] == v_key:
        res = vs["res"]
        best_k = res["best_k"]
        st.markdown(f"**Suggestion: {best_k} version{'s' if best_k > 1 else ''}.** "
                    + ("One version works about as well as more, so extra versions aren't worth the extra work."
                       if best_k == 1 else "Fewer versions would leave noticeable learning on the table."))
        st.dataframe(res["table"], hide_index=True, width="stretch")
        k_use = st.selectbox("Use this many versions", list(res["options"]),
                             index=list(res["options"]).index(best_k), key="k_use")
        opt = res["options"][k_use]
        group_of = opt["color_of"]
        colors = {v["color"]: v["hex"] for v in opt["versions"]}
        for v in opt["versions"]:
            with st.container(border=True):
                st.markdown(chip(v["color"], v["hex"]) + f" **{v['n']} students** · predicted "
                            f"{v['success_low']:.0%}–{v['success_high']:.0%} correct on the original",
                            unsafe_allow_html=True)
                st.markdown("Changes: " + ("; ".join(p["change"] for p in v["plan"]) or "none — keep the original"))
                st.caption("Students: " + ", ".join(v["students"]))
                if v["plan"]:
                    with st.expander(f"Rewrite the {v['color']} version"):
                        rewrite_panel(v_base, [p["change"] for p in v["plan"]],
                                      f"t5_{reader._slug(v_name)}_{k_use}_{v['color']}", version_label=v["color"])
        if k_use > 1:
            st.markdown("**Who gets which version** (compared with the whole class)")
            st.dataframe(opt["fairness"], hide_index=True, width="stretch")
            for n in opt["notes"]:
                st.warning(n)
            st.caption("Grouping by predicted success is a form of ability grouping; research on tracking warns about "
                       "lower expectations for lower groups. Keep the same learning goal in every version, and decide "
                       "for yourself whether to use versions.")

    st.markdown("#### Seating for this assignment")
    seat_opts = ["Keep current seats", "Preferential seating: lowest predicted gain at the front"]
    if group_of and len(set(group_of.values())) > 1:
        seat_opts.insert(1, "Sit together by version color")
    seat_choice = st.radio("Would you like to re-group the student desks?", seat_opts, key="seat_choice")
    st.caption("Seating does not change any prediction — the model has no rule for where a student sits.")
    s_students = copy.deepcopy(students)
    s_room = build_room(s_students, n_students)
    v_df = predict_class(s_students, v_base, with_range=False)
    if seat_choice.startswith("Sit together"):
        s_room.seat_in_groups(s_students, group_of, list(colors))
        fig = s_room.build_figure(color_by="version", version_of=group_of, version_colors=colors,
                                  title_note=f" — {v_base.name}")
    else:
        if seat_choice.startswith("Preferential"):
            s_room.seat_front_first(s_students, dict(zip(v_df["student_id"], v_df["expected_gain"])))
            v_df = predict_class(s_students, v_base, with_range=False)
        if group_of:
            fig = s_room.build_figure(color_by="version", version_of=group_of, version_colors=colors,
                                      title_note=f" — {v_base.name}")
        else:
            fig = s_room.build_figure(color_by="prediction", predictions=v_df, title_note=f" — {v_base.name}")
    fig.update_layout(height=520, title_font_size=13)
    st.plotly_chart(fig, width="stretch", key="seat_fig")
    if seat_choice != seat_opts[0]:
        if st.button("Save as my seating chart"):
            if SEATING_CHART.exists():
                shutil.copy(SEATING_CHART, SEATING_CHART.with_suffix(".backup.csv"))
            s_room.save_seating_chart(SEATING_CHART)
            st.session_state["flash"] = ("Saved seating_chart.csv (the old one was copied to "
                                         "seating_chart.backup.csv).")
            st.rerun()
        st.caption("Replaces seating_chart.csv; the previous chart is kept as seating_chart.backup.csv.")

# ---------------------------------------------------------------------------
# Tab 6: teacher setup
# ---------------------------------------------------------------------------

with tab_setup:
    prof_data = tp.load()
    done = tp.setup_done(prof_data)
    st.markdown("Ten short practice lessons (about a minute each) so MIRROR learns which changes **you** like. "
                "This is optional — you can skip it, and MIRROR also learns from the changes you tick in tab 4.")
    st.info("How this is used: your choices are shown next to future suggestions, and your notes and clear habits "
            "are given to the AI as examples when it rewrites. Predictions never change. Be aware that MIRROR copies "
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
            l_students = generate_class(24, seed=l_seed, profile=l_prof)
            l_cache[lesson] = recommender.recommend(l_students, l_a, "average")
    l_rec = l_cache[lesson]
    with st.container(border=True):
        st.markdown(f"**{title}** — a {l_prof.replace('_', '-')} class of 24 synthetic students.")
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
        note = st.text_input("Note for the AI (optional)", key=f"lnote_{lesson}",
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
            st.markdown("Given to the AI when it rewrites:\n" + "\n".join(f"- {x}" for x in lines))

# ---------------------------------------------------------------------------
# Tab 7: evidence checks
# ---------------------------------------------------------------------------

with tab_evidence:
    st.markdown("#### Rate a NAEP question")
    st.markdown("Open the NAEP Questions Tool (nces.ed.gov/nationsreportcard/nqt). Copy a question's text — "
                "**don't look at its results yet**. The AI rates it and the rating is saved first; then you type the "
                "real national percent correct. Rating before looking is what makes the test fair.")
    with st.form("naep_form", clear_on_submit=True):
        c = st.columns(3)
        n_id = c[0].text_input("Question ID", placeholder="e.g. 2019-8M3 #12")
        n_year = c[1].text_input("Year", placeholder="2019")
        n_grade = c[2].text_input("Grade", value="8")
        n_text = st.text_area("Question text (include answer choices if multiple choice)", height=140)
        go = st.form_submit_button("Rate with AI and save", type="primary")
    if go:
        try:
            with st.spinner("Rating the question twice and checking the quotes…"):
                row, flags = naep_rate.rate(n_id, n_year, n_grade, n_text, ask_ai())
                naep_rate.add(row)
            st.session_state["naep_last"] = row["item_id"]
            st.success(f"Saved the AI's rating for {row['item_id']}: skills {row['skills'] or '(none)'}, difficulty "
                       f"{row['difficulty']}, steps {row['steps']}, reading load {row['reading_load']}, "
                       f"{TYPE_NAMES[row['item_type']].lower()}.")
            for f in flags:
                st.caption("Check: " + f)
        except (reader.ReaderError, ValueError) as e:
            st.error(str(e))
        except Exception as e:          # noqa: BLE001
            st.error(f"The AI could not be reached: {e}")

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
    st.caption("Realistic students, NAEP test, AI reader consistency, fairness audit (including race and gender on "
               "10,000 synthetic students), version fairness, and the ASSISTments learning-gain check.")
    if st.button("Run the validation report"):
        import validate
        with st.spinner("Running all checks on 10,000 synthetic students (about a minute)…"):
            validate.main()
        st.session_state["report"] = validate.REPORT.read_text()
    if "report" in st.session_state:
        st.markdown(st.session_state["report"])
