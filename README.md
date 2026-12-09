# MIRROR — Classroom Digital Twin, version 4.0 (Presidential SI Challenge)

A digital twin of a Grade 9 classroom. A teacher gives it a blank assignment; it predicts, for each synthetic
student and for the whole class, the percent they will get right, the chance they finish, and how much they might
learn, with the reasons. The teacher then chooses changes, and the SI can rewrite the assignment with them — every
problem is checked before the teacher can download it.

**No student data is used anywhere.** All students are made up (synthetic). The only real data are public,
aggregate test results (NAEP), published experiment results (ASSISTments, once coded), and blank assignments.

## Get started (teachers, first time)

You don't need to install anything. MIRROR runs in your web browser.

**What you need**
- The MIRROR link: **https://mirror-1twy.onrender.com**
- The **team password**. The project lead gives it to you in person or by message. It is never written in this repository.
- A **blank** assignment you have used with a class: a PDF, Word file, screenshot or text file. Its answer key and
  your lesson notes are optional but help. Leave out student names and any student work.

**Step 1: Sign in.** Open the link and type the team password.

**Step 2: Tell MIRROR who you are.** In the dark sidebar on the left, under **1 · You**, type your name. Type it the
same way every time (for example, always "Ms. Rivera"). Your assignments, preferences and seating chart are saved
under that name, separately from other teachers'.

**Step 3: Describe your class.** Still in the sidebar:
- **2 · School:** pick your school type. Optional: open **Your school's test scores**, type your school code,
  and MIRROR fills in your school's SAT, ACT or ERB results if it knows them. Otherwise type them (ask your
  college counseling office or testing coordinator; ERB must be national-norm percentiles). They are never
  sent to the SI. The synthetic class is then built to match your school.
- **3 · Subject:** tick **Subjects you teach** (you can pick more than one), then pick this assignment's subject.
- **4 · Class:** pick the grade and the number of students. The students are made up (synthetic). MIRROR never asks
  for real student information.
- **5 · This lesson:** optional. Pick the assignment type and time allowed. Under **Already taught**, type the
  topics this assignment builds on and say how long students have worked with each. The SI reads this list; it
  doesn't change the predicted percentages.

**Step 4: Upload your assignment (tab 1 · Assignment).** Add three files:
1. **Assignment file** (required): the blank student copy.
2. **Answer key** (optional): if you add one, the SI keeps your answers when it rewrites and flags any difference.
3. **Teacher notes for this lesson** (optional): your lesson plan, goals, what students already know, or anything the
   SI should keep in mind.

Click **Read it**. The SI reads all three, then fills in the assignment's settings, such as difficulty, steps and
vocabulary. It takes about a minute. You don't rate anything. If a line under "Worth a look" seems wrong, open
**Fix a setting** and change it.

**Step 5: See the predictions (tab 2 · Predictions).** MIRROR shows how a class like yours is likely to do, which
synthetic students may struggle, and why. Open **"What do these numbers mean?"** if anything is unclear.

**Step 6: Try changes (tabs 3 and 4).**
- **3 · Change and re-test:** change one setting yourself and compare.
- **4 · Suggestions and rewrite:** click **Find the best changes**, tick the ones you want, then **Rewrite with SI and
  check every problem** (in history, English and languages the button says "question"). Read the new version and its answer key, tick **"I read the new assignment…"**, and
  download the Word file.

**Step 7 (optional): Versions and seating (tab 5).** Split the assignment into 2–4 versions for different groups and
choose a seating plan.

**Step 8 (optional): Teacher setup (tab 6).** Ten one-minute practice lessons teach MIRROR your preferences, so later
rewrites follow your habits.

**Good to know**
- MIRROR suggests; **you decide**. Always read a rewritten assignment before you use it with students.
- The SI can make mistakes. Every answer it gives must be backed by a quote from your assignment, and every math
  problem in a rewrite is solved three times and checked. Read anything flagged.
- If the page says Gemini is busy, wait a minute and try again.
- Questions or problems: contact the project lead, Barbara Morrow.

## Run it on your own computer (project lead)

```
cd ~/Desktop/Agents/PSIC_26_27/classroom_twin
pip install -r requirements.txt
streamlit run app.py
```

(VS Code activates `.venv` automatically; the prompt shows `(.venv)`.) Your browser opens the app. To stop it,
click in the terminal and press **Control + C**.

- **Sidebar:** the grade (6–12), the subject you teach (Algebra 1, engineering, computer science, science, history, English), the kind
  of class (typical, high-need, advanced), the number of students, and a class number for a different random class.
  Paste your Gemini (or Anthropic) API key once; it is saved on your computer only.
- **1 · Assignment:** upload a blank PDF, Word file, screenshot, or text file (and, if you like, your answer key
  and your notes for the lesson) and click **Read it**. The SI reads the key and notes first as background, then
  reads the assignment twice, checks every answer against the assignment itself (never the key or notes), and fills
  in the settings automatically. You see one line — "SI read this as …" — and anything worth a look. Fixing a setting is optional.
  **Teachers never rate assignments.**
- **2 · Predictions:** class summary, a **"What do these numbers mean?"** panel, the 3D classroom colored by
  predicted gain, the students who need attention first, every student with reasons, a fairness check (support
  groups), and details for one student.
- **3 · Change and re-test:** change any setting by hand and compare with the original.
- **4 · Suggestions and rewrite:** the twin tries every change and every combination of up to three, and ticks the
  best ones. **You choose** which to make (your past choices are shown under each). Then **Rewrite with SI and check
  every problem**: the SI rewrites the assignment, three separate SI calls solve every problem without the key, the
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
  you agree with; your notes and clear habits are given to the SI as examples when it rewrites. Predictions never
  change. Caution: MIRROR copies your judgment.
- **7 · Evidence checks:** rate released NAEP questions with SI (then type only the real percent correct), and run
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
| `reader.py` | **SI assignment reader**: reads a blank assignment, fills in the settings automatically with quoted evidence |
| `recommender.py` | **Suggestions**: tries every change and ranks them for one class |
| `rewriter.py` | **SI rewrite**: rewrites with the teacher's chosen changes, solves every problem 3 times, flags, makes the Word file |
| `math_check.py` | **The program's own math check** (SymPy): substitutes answers back in, recomputes slopes, intercepts, lines |
| `grouping.py` | **Versions**: 1–4 groups per assignment, fairness table |
| `classroom.py` | 3D room, desks (20–30), seating chart, seating by version or preferential seating |
| `teacher_profile.py` | Teacher setup lessons and learning from accepted/declined suggestions (`teacher_profile.json`) |
| `naep_rate.py` | SI rates released NAEP questions; you type only the real percent correct |
| `validate.py` | Evidence report: realistic students, NAEP test, AI reader consistency, fairness, version fairness, learning gains |
| `validate_gains.py` | Learning-gain check against ASSISTments experiments |
| `main.py` | Runs everything from the terminal; settings at the top |
| `validation/naep_items.csv` | NAEP questions (filled by `naep_rate.py` / tab 7) |
| `validation/assistments_experiments.csv` | ASSISTments experiments you code (see "Learning-gain test") |

## What changed in version 4.0

- **Cite, fit, or remove.** Predictions now use NAEP item statistics, NAEP 2013 group gaps, NCES/OCR group sizes and
  published effect sizes only. Removed (no published size): math anxiety, confidence, belonging, persistence,
  help-seeking, misconception penalty, attendance/chance of finishing, home internet, adults at home, skill-by-skill
  knowledge, the ±40% "uncertainty". Reading load, vocabulary and math load are now flags.
- **Setup follows the flowchart** (sidebar): teacher name (lesson bank) → public/independent → subject → grade(s),
  math course and Common Core domain → assignment type, time, "has this been taught?". Custom assignment types:
  the SI drafts criteria, the teacher edits them.
- **Teacher view**: desks colored by predicted-correct band, fictitious names marked "synthetic", ⚑ flags for
  IEP/504/EL, desk lookup with the school's style of scores, plans, and a running general score. The profile view
  (traits, misconceptions) is gone.
- **New data files**: `data/kdd_fit.json` (fitted by `tools/fit_kdd.py`), `data/census1990_names.json`.

## What changed in version 3

- **No approval form.** The SI fills in the settings automatically; the teacher sees one line and may fix anything.
  The teacher-ratings test (`validation/teacher_ratings.csv`) was removed. Teacher-in-the-loop now means
  **choosing which changes to make**.
- **SI rewrite with checks and a Word download** (tab 4), with an optional teacher answer key.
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

## What changed in version 3.2

- **World language** subject (Spanish, French, Latin, German, Italian, Portuguese, Chinese, Japanese, ASL, other).
  Reading load isn't computed for target-language text (the formula only works for English).
- "Algebra 1" is now shown as **Math**.
- **Word files (.docx)** can be uploaded as assignments and answer keys (text and tables; pictures aren't read).
- History, English and world-language rewrites use **plain text** (no math codes); the "$ signs" label only shows for
  math subjects. Codes the SI sometimes writes (R\\'{e}gime, \\u201c) are turned into real characters.
- **Multiple-choice answers** are compared by letter, so "C" and "C. 1st Estate: Clergy" now count as the same answer.
- **Spelling:** the AI is told to check spelling and accents, and the program lists possible misspellings (English,
  French, German, Italian, Portuguese). Spanish and Latin get a "please proofread" note instead.

## What changed in version 3.1

- **Grade level** in the sidebar (6–12). The SI judges "grade-level" difficulty for that grade, reading load is
  scored relative to it, and rewrites are written for it. The made-up students don't change with the grade.
- **Math and science look right in the Word file.** The AI writes math in LaTeX between dollar signs; `mathtext.py`
  turns it into real Word equations (stacked fractions, exponents, subscripts, roots, chemical formulas).
- **Graph grids are kept.** If the original has coordinate grids, the revision gets at least as many, drawn like the
  original (two problems per row). The app warns if a revision ever has fewer.
- **Hints can't give away answers.** The SI is told not to, and the program flags any hint that contains the answer.
  Hints can be edited in the "Fix flagged problems" form.
- Problems keep their original numbers.

## How a prediction works (version 4)

Rule: every number that changes a prediction is **cited** (published source) or **fitted** (by us, from public
data). Everything else was **removed** or is only a **flag**. All values and sources are in `calibration.py`;
the team explanation is `MIRROR_v4_how_it_works.docx`.

1. **The SI picks a difficulty level 1–5** from the subject's rubric and must quote the hardest typical problem.
2. **Each level is a real NAEP difficulty.** The 70 NAEP 2022 Grade 8 algebra items were split into five equal
   groups by difficulty (b); levels 1–5 are the medians: −0.92, −0.20, 0.43, 1.03, 1.46.
3. **Each student has a hidden level** in math and reading (0 = national average for their grade). Group gaps are
   from NAEP 2013 Grade 8 (lunch eligibility 27 points, English learners 41/45, IEP 40/40); group sizes from
   NCES/OCR; math–reading correlation 0.55 (Singer & Strasser, 2017).
4. **Chance correct** = NAEP's IRT formula: c + (1 − c)/(1 + e^(−1.7·0.90·(level − difficulty))), c = 0.16 for
   multiple choice. The student's level moves for: graded test/quiz (+0.08 to +0.60 SD; Wise & DeMars 2005; Braun
   et al. 2011), each fitting support (+0.06 SD, at most +0.20 SD in total; Lortie-Forgues & Inglis 2019; Kraft
   2020), topic not yet practiced (−0.405 to −0.655 log-odds, fitted from KDD Cup 2010), independent school
   (math 0 to +0.69 SD, reading 0 to +0.37 SD: the 2017 SAT gap between independent- and public-school test
   takers, converted with College Board's nationally representative percentiles), and grade differences in mixed
   classes (Bloom et al., 2008). If a school's own SAT, ACT or ERB results are entered (sidebar, 2 · School), the
   class is built to match them instead (school_scores.py).
5. **Likely range**: 200 reruns with each value drawn from its range; 10th–90th percentile.
6. **Target**: about 80% correct (Rosenshine, 2012). Suggestions and versions try to bring students closer to it.
7. **Flags only** (no number changes): heavy reading or vocabulary for English learners / students below the 25th
   percentile in reading, math-heavy tasks, online homework.

**Race and gender are never used to make predictions or names.** They are used only to check fairness.
Fictitious names come from the U.S. Census 1990 name files, chosen at random and independent of every other trait.

## SI assignment reader

1. You need an API key from **Google Gemini** (aistudio.google.com → Get API key) or **Anthropic**
   (console.anthropic.com). Paste it in the app's sidebar; it is saved in `gemini_api_key.txt` or `api_key.txt`,
   and `.gitignore` keeps both off GitHub. If both are saved, Gemini is used.
2. Rules built in: the subject's written rubric; allowed values only; every answer needs an exact quote or it
   becomes "unknown"; the program rejects quotes that aren't really in the assignment; the SI reads twice and
   disagreements are flagged; reading load is computed by the program; a setting without a verified answer gets a
   stated default and is flagged; the SI's answers and any teacher fix are logged in `reader_log.csv`; the SI never
   sees student information.

## SI rewrite: how problems are checked

1. The SI rewrites with **only** the changes you ticked, and writes an answer key. For each math problem it also
   writes a small check the program can verify (for example, "solve 3(x − 2) = 2x + 4").
2. Three separate SI calls solve every problem **without** the key.
3. `math_check.py` checks the key with exact algebra (substitutes the solution back in, recomputes slopes and
   intercepts, tests that a line passes through the given points). It also rejects a check whose numbers are not in
   the printed problem.
4. A problem is **flagged** if any solution disagrees with the key, the program's check fails, or the answer differs
   from your own key. Open-ended problems (explanations, graphs) are listed for you to read.

This reduces errors but cannot guarantee zero: three SI solutions can share the same mistake, and the program can't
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
- The SI reads only blank assignments and the teacher's optional answer key.
- SI-rewritten assignments are checked three ways and must be confirmed by the teacher before download.
- Real student data must never be added to this folder. If a future pilot uses classroom results, it must be
  de-identified (pseudonymous, not anonymous), covered by a school agreement, consented, and follow FERPA and
  school policy.
