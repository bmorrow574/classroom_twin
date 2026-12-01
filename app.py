"""
app.py — The teacher app (Streamlit). Opens in your web browser.

Run:   streamlit run app.py

1. Upload an assignment  → AI reads it, shows its evidence, you approve or correct each setting
2. Predictions           → every synthetic student: predicted % correct, chance of finishing,
                           expected gain with a range, and the reasons; 3D classroom; fairness check
3. Change and re-test    → change the assignment and compare before vs. after
4. Suggestions           → the twin tries every change you could make and tells you which
                           ones it predicts will help this class most (recommender.py)

All students are synthetic. The AI sees only the blank assignment you upload.
Uses the same files as main.py — nothing here changes how predictions are made.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

import calibration as cal
import main as samples
import reader
import recommender
from assignments import (FEEDBACK, ITEM_TYPES, SUBJECTS, Assignment, compare_versions,
                         equity_report, load_approved, predict_class)
from classroom import ChartMismatch, Classroom
from students import generate_class

UPLOAD_DIR = Path("uploads")
SKILL_NAMES = {k: v[0] for k, v in cal.SKILLS.items()}
MISC_NAMES = {k: v[1] for k, v in cal.MISCONCEPTIONS.items()}
LABELS = {
    "subject": "Subject", "skills": "Skills practiced", "difficulty": "Difficulty",
    "steps": "Steps per problem", "scaffolded": "Scaffolding (hints, chunked steps)",
    "worked_examples": "Worked examples", "feedback": "Feedback to students",
    "group_work": "Group or partner work", "item_type": "Question type",
    "targets_misconceptions": "Misconceptions it addresses",
}
FEEDBACK_NAMES = {"none": "None", "end": "At the end (answer key)", "immediate": "Immediate (auto-check)"}
TYPE_NAMES = {"open": "Open response", "mc": "Multiple choice"}

st.set_page_config(page_title="Classroom Digital Twin", page_icon="🏫", layout="wide")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def yes_no(v: bool) -> str:
    return "Yes" if v else "No"


def describe(a: Assignment) -> str:
    parts = [a.subject, ", ".join(SKILL_NAMES[s] for s in a.skills) or "no skills listed",
             f"difficulty {a.difficulty}", f"{a.steps} step(s)", f"reading load {a.reading_load}"]
    for flag, label in ((a.scaffolded, "scaffolded"), (a.worked_examples, "worked examples"),
                        (a.group_work, "group work"), (a.homework, "homework"),
                        (a.requires_internet, "needs internet")):
        if flag:
            parts.append(label)
    if a.feedback != "none":
        parts.append(f"feedback: {a.feedback}")
    if a.targets_misconceptions:
        parts.append(f"targets {len(a.targets_misconceptions)} misconception(s)")
    return " · ".join(parts)


def library() -> dict[str, Assignment]:
    """Approved assignments first, then the built-in samples."""
    items = {a.name: a for a in load_approved()}
    for a in [samples.ORIGINAL, samples.REVISED] + samples.OTHER_ASSIGNMENTS:
        items.setdefault(a.name, a)
    return items


def build_room(students, n):
    room = Classroom(n_desks=max(20, n))
    chart = Path("seating_chart.csv")
    if chart.exists():
        try:
            room.seat_from_chart(students, chart)
            return room
        except (ChartMismatch, ValueError):
            pass
    room.seat_students(students)
    return room


def nice_table(df: pd.DataFrame, subject: str) -> pd.DataFrame:
    out = pd.DataFrame({
        "Student": df["student_id"],
        "Desk": df["desk"],
        f"Current {subject} score": df[f"current_{subject}"],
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
        return dict(correct=d["pct_correct"].mean() * 100, gain=d["expected_gain"].mean(),
                    low=d["gain_low"].mean(), high=d["gain_high"].mean(),
                    benefit=(d["expected_gain"] >= 1.0).mean() * 100, finish=d["completion_prob"].mean() * 100)
    now = m(df)
    old = m(before) if before is not None else None

    def delta(k, fmt):
        return None if old is None else fmt.format(now[k] - old[k])
    c = st.columns(4)
    c[0].metric("Predicted correct (class)", f"{now['correct']:.0f}%", delta("correct", "{:+.0f} pts"))
    c[1].metric("Average expected gain", f"{now['gain']:.2f} pts", delta("gain", "{:+.2f}"),
                help=f"Likely range {now['low']:.1f}–{now['high']:.1f} points. Gains rest on assumptions "
                     "in calibration.py; the range shows how much they could vary.")
    c[2].metric("Students gaining ≥ 1 pt", f"{now['benefit']:.0f}%", delta("benefit", "{:+.0f} pts"))
    c[3].metric("Chance of finishing (avg)", f"{now['finish']:.0f}%", delta("finish", "{:+.0f} pts"))


def setting_widget(setting: str, value, key: str, label: str | None = None):
    """One input for one setting. value=None means 'no answer yet'."""
    label = label or LABELS[setting]
    if setting == "subject":
        return st.selectbox(label, SUBJECTS, index=SUBJECTS.index(value) if value in SUBJECTS else None,
                            key=key, placeholder="Choose…")
    if setting == "skills":
        return st.multiselect(label, list(cal.SKILLS), default=value or [], key=key,
                              format_func=lambda k: SKILL_NAMES[k])
    if setting == "targets_misconceptions":
        return st.multiselect(label, list(cal.MISCONCEPTIONS), default=value or [], key=key,
                              format_func=lambda k: MISC_NAMES[k])
    if setting == "difficulty":
        return st.selectbox(label, [1, 2, 3, 4, 5], index=value - 1 if value else None, key=key,
                            format_func=lambda k: f"{k} — {reader.DIFFICULTY_RUBRIC[k]}", placeholder="Choose…")
    if setting == "steps":
        return st.selectbox(label, [1, 2, 3, 4, 5], index=value - 1 if value else None, key=key,
                            format_func=lambda k: f"{k} — {reader.STEPS_RUBRIC[k]}", placeholder="Choose…")
    if setting == "feedback":
        return st.selectbox(label, FEEDBACK, index=FEEDBACK.index(value) if value in FEEDBACK else None,
                            key=key, format_func=FEEDBACK_NAMES.get, placeholder="Choose…")
    if setting == "item_type":
        return st.selectbox(label, ITEM_TYPES, index=ITEM_TYPES.index(value) if value in ITEM_TYPES else None,
                            key=key, format_func=TYPE_NAMES.get, placeholder="Choose…")
    # yes/no settings
    choice = st.radio(label, ["Yes", "No"], index=None if value is None else (0 if value else 1),
                      key=key, horizontal=True)
    return None if choice is None else choice == "Yes"


# ---------------------------------------------------------------------------
# Sidebar: the class
# ---------------------------------------------------------------------------

with st.sidebar:
    st.header("Your class")
    profile = st.selectbox("Kind of class", list(cal.CLASS_PROFILES),
                           format_func=lambda p: p.replace("_", "-").capitalize())
    n_students = st.slider("Number of students", 20, 30, samples.N_STUDENTS)
    seed = st.number_input("Which made-up class", 1, 9999, samples.SEED,
                           help="Each number creates a different set of made-up students with the "
                                "same settings. Keep the same number to see the same students every "
                                "time, so before/after comparisons are fair.")
    st.caption(f"{cal.GRADE_LABEL}. All students are synthetic (made up). No real student data is used.")

    st.divider()
    st.subheader("AI reader")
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
        st.caption("Saved on this computer only (never uploaded to GitHub). "
                   "If both keys are saved, Gemini is used.")

# after saving, show the new assignment in both lists
if "pending_select" in st.session_state:
    st.session_state["predict_choice"] = st.session_state["change_choice"] = \
        st.session_state["suggest_choice"] = st.session_state.pop("pending_select")

students = generate_class(n_students, seed=int(seed), profile=profile)
room = build_room(students, n_students)
lib = library()

st.title("🏫 Classroom Digital Twin")
st.caption("Test an assignment on a synthetic class before you teach it.")
if "flash" in st.session_state:
    st.success(st.session_state.pop("flash"))
tab_upload, tab_predict, tab_change, tab_suggest = st.tabs(
    ["1 · Upload an assignment", "2 · Predictions", "3 · Change and re-test", "4 · Suggestions"])

# ---------------------------------------------------------------------------
# Tab 1: upload and review
# ---------------------------------------------------------------------------

with tab_upload:
    st.markdown("Upload a **blank** assignment (PDF, screenshot, or text file). The AI proposes each setting "
                "with a quote from the assignment as evidence. You approve or correct every setting.")
    up = st.file_uploader("Assignment file", type=["pdf", "png", "jpg", "jpeg", "txt"])
    if up is not None and st.button("Read it with AI", type="primary"):
        UPLOAD_DIR.mkdir(exist_ok=True)
        path = UPLOAD_DIR / Path(up.name).name
        path.write_bytes(up.getvalue())
        try:
            ask_ai = st.session_state.get("ask_ai") or reader.make_ai_caller()
            with st.spinner("Reading the assignment twice and checking every answer…"):
                result = reader.analyze(path, ask_ai)
            st.session_state["review"] = dict(result=result, file_name=path.name)
        except reader.ReaderError as e:
            st.error(str(e))
        except Exception as e:   # network problems, API errors
            st.error(f"The AI could not be reached: {e}")

    review = st.session_state.get("review")
    if review:
        result, fname = review["result"], review["file_name"]
        combined, stats = result["combined"], result["stats"]
        n_flag = sum(r["status"] == "CHECK" for r in combined.values())
        st.subheader(f"Review: {fname}")
        st.caption(f"Read via {result['how']}. {n_flag} setting(s) need a look (yellow).")
        with st.expander("Text the AI read"):
            st.text(result["text"])

        with st.form("review_form"):
            name = st.text_input("Assignment name", value=Path(fname).stem)
            final = {}
            for s, r in combined.items():
                st.markdown(f"**{LABELS[s]}**")
                if r["status"] == "CHECK":
                    st.warning(r["note"] or "Please check.")
                ev = r["evidence"]
                st.caption(f"Evidence: “{ev}”" if ev and not ev.startswith("(") else f"Evidence: {ev or 'none'}")
                final[s] = setting_widget(s, r["value"], key=f"rv_{fname}_{s}")
            st.markdown("**Reading load** (computed by the program)")
            st.caption(f"{stats['word_count']} words, reading grade level ≈ {stats['grade_level']}")
            final["reading_load"] = st.selectbox("Reading load", [1, 2, 3, 4, 5],
                                                 index=stats["reading_load"] - 1, key=f"rv_{fname}_rl")
            st.markdown("**Things the page usually can't show**")
            final["homework"] = st.checkbox("Done as homework (outside class)", key=f"rv_{fname}_hw")
            final["requires_internet"] = st.checkbox("Needs internet access", key=f"rv_{fname}_net")
            approved = st.form_submit_button("Approve assignment", type="primary")

        if approved:
            missing = [LABELS[s] for s in combined if final[s] is None or (s == "skills" and not final[s])]
            if not name.strip():
                st.error("Please give the assignment a name.")
            elif missing:
                st.error("Please fill in: " + ", ".join(missing))
            else:
                a = reader.save_result(fname, result, name.strip(), final)
                st.session_state["pending_select"] = a.name
                del st.session_state["review"]
                st.session_state["flash"] = f"Saved “{a.name}”. Open the **2 · Predictions** tab to see results."
                st.rerun()

# ---------------------------------------------------------------------------
# Tab 2: predictions
# ---------------------------------------------------------------------------

with tab_predict:
    names = list(lib)
    choice = st.selectbox("Assignment", names, key="predict_choice")
    a = lib[choice]
    st.caption(describe(a))
    df = predict_class(students, a)
    summary_metrics(df)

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
    st.dataframe(nice_table(df, a.subject), hide_index=True, width="stretch")
    st.download_button("Download predictions (CSV)", df.to_csv(index=False).encode(),
                       file_name=f"predictions_{reader._slug(a.name)}.csv")

    with st.expander("Fairness check"):
        st.caption("Race and gender are never used to make predictions; they are only checked here. "
                   "Groups in one class are small (n shown), so differences are flags to look into, "
                   "not conclusions. Run validate.py for the large-population check.")
        cols = st.columns(2)
        for i, col in enumerate(("race_ethnicity", "gender", "frl", "ell", "iep", "adults_in_home")):
            with cols[i % 2]:
                st.markdown(f"By **{col.replace('_', ' ')}**")
                st.dataframe(equity_report(df, col), width="stretch")

    with st.expander("Look at one student"):
        sid = st.selectbox("Student", [s.student_id for s in students])
        s = next(x for x in students if x.student_id == sid)
        t = s.traits
        c = st.columns(3)
        c[0].markdown(f"**Scores**  \nMath {s.scores.math} · Reading {s.scores.reading}  \n"
                      f"Attendance {s.profile.attendance_rate:.0%}  \n"
                      f"IEP: {yes_no(s.profile.has_iep)} · 504: {yes_no(s.profile.has_504_plan)}  \n"
                      f"English learner: {yes_no(s.ses.english_language_learner)}  \n"
                      f"Home internet: {yes_no(s.ses.home_internet)}")
        c[1].markdown(f"**Learner traits (1–5)**  \nConfidence {t.self_efficacy} · Math anxiety {t.math_anxiety}  \n"
                      f"Belonging {t.belonging} · Persistence {t.persistence}  \nHelp-seeking {t.help_seeking}")
        c[2].markdown("**Skill knowledge**  \n" + "  \n".join(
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
        c1, c2, c3 = st.columns(3)
        with c1:
            new_skills = setting_widget("skills", base.skills, f"{k}_skills")
            new_diff = setting_widget("difficulty", base.difficulty, f"{k}_diff")
            new_steps = setting_widget("steps", base.steps, f"{k}_steps")
            new_rl = st.selectbox("Reading load", [1, 2, 3, 4, 5], index=base.reading_load - 1, key=f"{k}_rl")
        with c2:
            new_scaf = st.toggle(LABELS["scaffolded"], base.scaffolded, key=f"{k}_scaf")
            new_we = st.toggle(LABELS["worked_examples"], base.worked_examples, key=f"{k}_we")
            new_group = st.toggle(LABELS["group_work"], base.group_work, key=f"{k}_group")
            new_hw = st.toggle("Homework", base.homework, key=f"{k}_hw")
            new_net = st.toggle("Needs internet", base.requires_internet, key=f"{k}_net")
        with c3:
            new_fb = setting_widget("feedback", base.feedback, f"{k}_fb")
            new_type = setting_widget("item_type", base.item_type, f"{k}_type")
            new_misc = setting_widget("targets_misconceptions", base.targets_misconceptions, f"{k}_misc")

    revised = None
    try:
        revised = Assignment(
            name=f"{base.name} (changed)", subject=base.subject, skills=new_skills,
            difficulty=new_diff or base.difficulty, reading_load=new_rl, steps=new_steps or base.steps,
            scaffolded=new_scaf, worked_examples=new_we, feedback=new_fb or "none",
            group_work=new_group, homework=new_hw, requires_internet=new_net,
            targets_misconceptions=new_misc, item_type=new_type or base.item_type)
    except ValueError as e:
        st.error(str(e))

    if revised is not None and not revised.skills and revised.subject == "math":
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
            reader.APPROVED_DIR.mkdir(exist_ok=True)
            revised.to_json(reader.APPROVED_DIR / f"{reader._slug(revised.name)}.json")
            st.session_state["pending_select"] = revised.name
            st.session_state["flash"] = f"Saved “{revised.name}”. It now appears in the assignment lists."
            st.rerun()

# ---------------------------------------------------------------------------
# Tab 4: suggestions (recommender.py)
# ---------------------------------------------------------------------------

with tab_suggest:
    st.markdown("The twin tries **every change you could make** to the assignment (and every combination "
                "of up to three), runs the same prediction rules on the same students, and suggests the "
                "changes predicted to help **this class** most.")
    s_name = st.selectbox("Assignment", names, key="suggest_choice")
    s_base = lib[s_name]
    st.caption(describe(s_base))
    goal = st.radio("What matters most?", list(recommender.GOALS), format_func=recommender.GOALS.get,
                    key="suggest_goal")
    run_key = (profile, n_students, int(seed), s_name, describe(s_base), goal)

    if st.button("Find the best changes", type="primary"):
        with st.spinner("Trying every change and re-testing each one 200 times…"):
            st.session_state["suggestion"] = dict(key=run_key,
                                                  rec=recommender.recommend(students, s_base, goal))

    sug = st.session_state.get("suggestion")
    if sug and sug["key"] == run_key:
        rec, units = sug["rec"], sug["rec"]["units"]
        if not rec["plan"]:
            st.success("No change in the list is predicted to help this class. "
                       "The assignment already fits these students well.")
        else:
            st.subheader("Suggested changes")
            for i, p in enumerate(rec["plan"], 1):
                st.markdown(f"**{i}. {p['change']}**  \n{p['why']}")

            st.markdown(f"**{recommender.GOALS[goal]}:** {recommender.fmt(rec['base_score'], goal)} → "
                        f"{recommender.fmt(rec['best_score'], goal)} {units} "
                        f"({recommender.fmt(rec['best_score'] - rec['base_score'], goal, sign=True)})")
            if rec["holds_up_ok"]:
                st.success(f"Holds up: beats the original in {rec['holds_up']:.0%} of 200 re-tests "
                           "with the model's assumed weights shifted up to ±40%.")
            else:
                st.warning(f"Uncertain: beats the original in only {rec['holds_up']:.0%} of 200 re-tests. "
                           "The benefit depends on assumptions in calibration.py; use your judgment.")
            for line in recommender.gap_sentences(rec):
                st.markdown(f"- {line}")

            before = predict_class(students, s_base)
            after = predict_class(students, rec["best"])
            st.markdown("**Suggested version vs. original** (all measures)")
            summary_metrics(after, before)

            with st.expander("Change for each student"):
                _, per_s = compare_versions(students, s_base, rec["best"])
                st.dataframe(pd.DataFrame({
                    "Student": per_s["student_id"], "Gain before": per_s["gain_before"],
                    "Gain after": per_s["gain_after"], "Change": per_s["change"],
                    "Why (after)": per_s["why_after"]}), hide_index=True, width="stretch")

            s_save = st.text_input("Name for the suggested version", value=f"{s_base.name} (suggested)",
                                   key=f"sg_{reader._slug(s_name)}_name")
            if st.button("Save suggested version"):
                best = rec["best"]
                best.name = s_save.strip() or best.name
                reader.APPROVED_DIR.mkdir(exist_ok=True)
                best.to_json(reader.APPROVED_DIR / f"{reader._slug(best.name)}.json")
                st.session_state["pending_select"] = best.name
                st.session_state["flash"] = (f"Saved “{best.name}”. Choose it in **3 · Change and re-test** "
                                             "to fine-tune it.")
                st.rerun()

        with st.expander("Each change on its own"):
            t = rec["singles"]
            if len(t):
                st.dataframe(pd.DataFrame({
                    "Change": t["change"],
                    f"Improvement ({units})": t["improvement"].round(2),
                    "Holds up in re-tests": (t["holds_up"] * 100).round(0).astype(int).astype(str) + "%",
                    "Why": t["why"]}), hide_index=True, width="stretch")
            st.caption("Not tried on purpose: changing the skills (that changes what is taught) and switching "
                       "to multiple choice (guessing would raise “percent correct” without real learning).")

        st.caption("These suggestions come from the twin's fixed rules, which rest on assumptions "
                   "(calibration.py), not from real students. Learning is assumed to peak when a student gets "
                   "about 70% right. Treat suggestions as ideas to check with your own judgment.")
    elif sug:
        st.info("Settings changed — press **Find the best changes** again.")
