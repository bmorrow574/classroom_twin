# MIRROR — Classroom Digital Twin, version 3 (Presidential AI Challenge)

A digital twin of a Grade 9 classroom. A teacher gives it a blank assignment; it predicts, for each synthetic
student and for the whole class, the percent they will get right, the chance they finish, and how much they might
learn, with the reasons. The teacher then chooses changes, and the AI can rewrite the assignment with them — every
problem is checked before the teacher can download it.

**No student data is used anywhere.** All students are made up (synthetic). The only real data are public,
aggregate test results (NAEP), published experiment results (ASSISTments, once coded), and blank assignments.

## Teacher app (start here)

```
cd ~/Desktop/Agents/PSIC_26_27/classroom_twin
pip install -r requirements.txt
streamlit run app.py
```

(VS Code activates `.venv` automatically; the prompt shows `(.venv)`.) Your browser opens the app. To stop it,
click in the terminal and press **Control + C**.

- **Sidebar:** the subject you teach (Algebra 1, engineering, computer science, science, history, English), the kind
  of class (typical, high-need, advanced), the number of students, and a class number for a different random class.
  Paste your Gemini (or Anthropic) API key once; it is saved on your computer only.
- **1 · Assignment:** upload a blank PDF, screenshot, or text file (and, if you like, your answer key) and click
  **Read it**. The AI reads it twice, checks every answer against the page, and fills in the settings
  automatically. You see one line — "AI read this as …" — and anything worth a look. Fixing a setting is optional.
  **Teachers never rate assignments.**
- **2 · Predictions:** class summary, a **"What do these numbers mean?"** panel, the 3D classroom colored by
  predicted gain, the students who need attention first, every student with reasons, a fairness check (support
  groups), and details for one student.
- **3 · Change and re-test:** change any setting by hand and compare with the original.
- **4 · Suggestions and rewrite:** the twin tries every change and every combination of up to three, and ticks the
  best ones. **You choose** which to make (your past choices are shown under each). Then **Rewrite with AI and check
  every problem**: the AI rewrites the assignment, three separate AI calls solve every problem without the key, the
  program checks the math itself with algebra, and disagreements are flagged. You can fix flagged problems and
  re-check. The **Word download stays locked** until you tick "I checked the new assignment". Every download is
  logged in `rewrite_log.csv`.
- **5 · Versions and seating:** should this assignment come in 1–4 versions? Students are grouped only by predicted
  success on **this** assignment and regrouped for every assignment; each group gets the changes that help it most;
  versions keep the same skills and are named by color (Blue, Green, Orange, Purple), not level. A fairness table
  shows who gets which version. Then choose seating: keep current seats, **sit together by version color**, or
  **preferential seating** (lowest predicted gain at the front). Seating does not change any prediction.
  **Save as my seating chart** replaces `seating_chart.csv` and keeps the old one as `seating_chart.backup.csv`.
- **6 · Teacher setup:** 10 short practice lessons (about a minute each, skippable). MIRROR records which changes
  you agree with; your notes and clear habits are given to the AI as examples when it rewrites. Predictions never
  change. Caution: MIRROR copies your judgment.
- **7 · Evidence checks:** rate released NAEP questions with AI (then type only the real percent correct), and run
  the validation report.

## Getting new versions from Claude

1. Download the zip from Claude into Downloads. Don't unzip it.
2. In the VS Code terminal, in the classroom_twin folder, unzip it over the project (this also places hidden files
   such as `.streamlit/config.toml`, which Finder doesn't show):
   `unzip -o ~/Downloads/NAME_OF_THE_ZIP.zip`
3. `pip install -r requirements.txt`, then `streamlit run app.py` to test.
4. `git status` to see what changed, then commit and Sync.

Never zip `api_key.txt` or `gemini_api_key.txt` when sharing code. To make a zip without them, from the
`PSIC_26_27` folder:
`zip -r classroom_twin_code.zip classroom_twin -x "*/.venv/*" "*/.git/*" "*api_key*.txt" "*/uploads/*" "*/__pycache__/*"`

## Run it from the terminal

```
cd ~/Desktop/Agents/PSIC_26_27/classroom_twin
python3 main.py
open classroom_3d.html
python3 recommender.py
python3 grouping.py
python3 reader.py my_assignment.pdf --subject engineering
python3 naep_rate.py
python3 validate.py
```

`python3 validate.py` writes `validation_report.md`. To read it, open it in VS Code, then right-click the tab and
choose **Open Preview** (or use tab 7 in the app).

## Files

| File | What it does |
|---|---|
| `app.py` | **The teacher app** (Streamlit), 7 tabs |
| `.streamlit/config.toml` | The app's look (colors, fonts); hides the Deploy button. Delete it for Streamlit's default look |
| `calibration.py` | **Every number the twin uses**; `WEIGHT_SOURCES` says which numbers have a published source and which are assumptions |
| `subjects.py`, `subject_packs/*.json` | **Subject packs**: one settings file per subject. Add a subject by copying a file |
| `students.py` | Makes synthetic students: scores, skill knowledge, misconceptions, confidence, math anxiety, belonging, persistence, help-seeking, support needs, demographics |
| `assignments.py` | Describes an assignment and makes the predictions, with the low–high range |
| `reader.py` | **AI assignment reader**: reads a blank assignment, fills in the settings automatically with quoted evidence |
| `recommender.py` | **Suggestions**: tries every change and ranks them for one class |
| `rewriter.py` | **AI rewrite**: rewrites with the teacher's chosen changes, solves every problem 3 times, flags, makes the Word file |
| `math_check.py` | **The program's own math check** (SymPy): substitutes answers back in, recomputes slopes, intercepts, lines |
| `grouping.py` | **Versions**: 1–4 groups per assignment, fairness table |
| `classroom.py` | 3D room, desks (20–30), seating chart, seating by version or preferential seating |
| `teacher_profile.py` | Teacher setup lessons and learning from accepted/declined suggestions (`teacher_profile.json`) |
| `naep_rate.py` | AI rates released NAEP questions; you type only the real percent correct |
| `validate.py` | Evidence report: realistic students, NAEP test, AI reader consistency, fairness, version fairness, learning gains |
| `validate_gains.py` | Learning-gain check against ASSISTments experiments |
| `main.py` | Runs everything from the terminal; settings at the top |
| `validation/naep_items.csv` | NAEP questions (filled by `naep_rate.py` / tab 7) |
| `validation/assistments_experiments.csv` | ASSISTments experiments you code (see "Learning-gain test") |

## What changed in version 3

- **No approval form.** The AI fills in the settings automatically; the teacher sees one line and may fix anything.
  The teacher-ratings test (`validation/teacher_ratings.csv`) was removed. Teacher-in-the-loop now means
  **choosing which changes to make**.
- **AI rewrite with checks and a Word download** (tab 4), with an optional teacher answer key.
- **Versions and seating** (tab 5).
- **Teacher setup** and learning from accepted/declined suggestions (tab 6).
- **Any subject.** Subject packs, plus a general layer: technical vocabulary (hurts English learners and weaker
  readers) and math demand (hurts students who struggle in math and students with high math anxiety, in any subject).
  The skill-by-skill layer stays Algebra 1 only.
- **Success target 80%** (Rosenshine, 2012) instead of 70%. This lowers predicted gains for students who were near
  70% and raises them near 80%; for example the sample "Equations worksheet (original)" went from 0.94 to 0.78
  points.
- **Every weight labeled** SOURCE or ASSUMPTION (`WEIGHT_SOURCES` in calibration.py). Only the 80% target and the
  multiple-choice guessing floor have a source for the number itself.
- **NAEP rating by AI** (`naep_rate.py`, tab 7) and the **ASSISTments learning-gain check** (`validate_gains.py`).
- **"What do these numbers mean?"** panel (tab 2). The class fairness table shows support groups; race and gender
  are audited on 10,000 synthetic students in the validation report, because in one class those groups are too small.
- New look: MIRROR colors and fonts, no emoji.

## How a prediction works

1. **Percent correct.** For Algebra 1, the student's knowledge of the assignment's skills is compared with the
   task's difficulty; for other subjects, the student's starting level comes from the subject pack (for example,
   engineering = half math score, half science score — an assumption). Then: misconceptions in those skills (−),
   math anxiety when the math load is 3+ (−), confidence in math (+, scaled by how much math the task has), heavy
   reading or hard technical vocabulary for English learners or weak readers (−), a math-heavy non-math task for
   students who struggle in math (−), scaffolding on a stretch task (+), worked examples for an unlearned skill (+),
   and group work (+ if the student feels they belong, − if not).
2. **Completion.** Attendance (or 90% for homework), minus barriers: no home internet for online homework, long
   multi-step tasks for low-persistence students, likely to get stuck and not ask for help, IEP without scaffolding,
   one adult at home (homework only).
3. **Learning gain.** Largest when a student gets about **80%** right (Rosenshine, 2012). It grows with feedback,
   with an assignment that targets a misconception the student actually has, and with persistence, and is multiplied
   by the chance of completing. The model reruns 200 times with every weight varied ±40%, and the 10th–90th
   percentile becomes the **range**.

**Race and gender are never used to make predictions.** They are used only to check fairness.

## AI assignment reader

1. You need an API key from **Google Gemini** (aistudio.google.com → Get API key) or **Anthropic**
   (console.anthropic.com). Paste it in the app's sidebar; it is saved in `gemini_api_key.txt` or `api_key.txt`,
   and `.gitignore` keeps both off GitHub. If both are saved, Gemini is used.
2. Rules built in: the subject's written rubric; allowed values only; every answer needs an exact quote or it
   becomes "unknown"; the program rejects quotes that aren't really in the assignment; the AI reads twice and
   disagreements are flagged; reading load is computed by the program; a setting without a verified answer gets a
   stated default and is flagged; the AI's answers and any teacher fix are logged in `reader_log.csv`; the AI never
   sees student information.

## AI rewrite: how problems are checked

1. The AI rewrites with **only** the changes you ticked, and writes an answer key. For each math problem it also
   writes a small check the program can verify (for example, "solve 3(x − 2) = 2x + 4").
2. Three separate AI calls solve every problem **without** the key.
3. `math_check.py` checks the key with exact algebra (substitutes the solution back in, recomputes slopes and
   intercepts, tests that a line passes through the given points). It also rejects a check whose numbers are not in
   the printed problem.
4. A problem is **flagged** if any solution disagrees with the key, the program's check fails, or the answer differs
   from your own key. Open-ended problems (explanations, graphs) are listed for you to read.

This reduces errors but cannot guarantee zero: three AI solutions can share the same mistake, and the program can't
check open-ended problems. That is why the download is locked until you confirm you checked it.

## NAEP test: does the twin predict real question difficulty?

The NAEP Questions Tool (nces.ed.gov/nationsreportcard/nqt) has released questions with the real percent of students
nationally who answered correctly.

1. Choose **Mathematics, Grade 8** and pick 25–30 algebra-related questions, from easy to hard.
2. In tab 7 (or `python3 naep_rate.py`), paste each question's text **before you look at its results**. The AI
   rates it with the same rules as assignments and the rating is saved.
3. Then type the national percent correct (and, if shown, the percent for students eligible / not eligible for the
   National School Lunch Program, English learners, and students with disabilities).
4. Run the validation report. It shows how closely the twin tracks the real results, compared with a simpler
   scores-only model, and `validation_naep.html` charts it.

If you ever edit `validation/naep_items.csv` in Numbers, save it with **File → Export To → CSV** (not .numbers).

## Learning-gain test: ASSISTments experiments

The ASSISTments experiments (Prihar et al., EDM 2022; data at osf.io/59shv) compared two ways of supporting math
students and measured which helped more. **Confirm the data license first.**

1. For each experiment, describe its two conditions with MIRROR's settings in
   `validation/assistments_experiments.csv` (columns are listed at the top of `validate_gains.py`) **before**
   looking at which one won. Fill in `coded_by` and `coded_date`.
2. Then enter `observed_winner` (a, b, or none) and `reliable` (yes/no).
3. Run the validation report. Only experiments with a reliable winner are scored; experiments with no reliable
   difference and experiments MIRROR can't represent are reported separately. Report the results whatever they are.

## Changing things

- Kind of class, class size, random class: top of `main.py` (`CLASS_PROFILE`, `N_STUDENTS`, `SEED`) or the sidebar
- Your school's numbers (free lunch %, English learners %, ...): `CLASS_PROFILES` in `calibration.py`
- Model weights and their sources: `MODEL_WEIGHTS` and `WEIGHT_SOURCES` in `calibration.py`
- A new subject: copy a file in `subject_packs/`, change `key`, `label`, `score_from` and the rubric
- Seating: tab 5, or edit `seating_chart.csv`; delete it to go back to automatic seating
- The look: `.streamlit/config.toml`

## Research behind the design

- Rosenshine, B. (2012). Principles of Instruction. *American Educator*, 36(1), 12–39 (optimal success rate about 80%).
- Hattie, J., & Timperley, H. (2007). The power of feedback. *Review of Educational Research*, 77(1), 81–112.
- Wisniewski, B., Zierer, K., & Hattie, J. (2020). The power of feedback revisited. *Frontiers in Psychology*, 10, 3087.
- Kalyuga, S., Ayres, P., Chandler, P., & Sweller, J. (2003). The expertise reversal effect. *Educational Psychologist*, 38(1), 23–31.
- Pashler, McDaniel, Rohrer & Bjork (2008). Learning styles: Concepts and evidence. *Psychological Science in the Public Interest*, 9(3).
- OECD (2023). PISA 2022 Results, Volume II (sense of belonging, math anxiety). PISA 2022 Database, oecd.org.
- NCES. High School Longitudinal Study of 2009 (HSLS:09), public-use file (self-efficacy, math identity).
- NCES. NAEP Questions Tool (released items and percent correct).
- Prihar et al. (2022). Exploring common trends in online educational experiments. EDM 2022. Data: osf.io/59shv.
- Eedi, Mining Misconceptions in Mathematics dataset (more misconceptions to add to calibration.py).

Read each source before citing it. None of them gives MIRROR's exact numbers except the 80% success target.

## Privacy and safety

- All students are synthetic. No student records, surveys, or student work are collected.
- The AI reads only blank assignments and the teacher's optional answer key.
- AI-rewritten assignments are checked three ways and must be confirmed by the teacher before download.
- Real student data must never be added to this folder. If a future pilot uses classroom results, it must be
  de-identified (pseudonymous, not anonymous), covered by a school agreement, consented, and follow FERPA and
  school policy.
