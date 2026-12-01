# Classroom Digital Twin — Version 2 (Presidential SI Challenge)

A digital twin of a Grade 9 Algebra 1 classroom. A teacher gives it an assignment; it predicts, for
each synthetic student and for the whole class, the percent they will get right, the chance they finish,
and how much they might learn, with the reasons. The teacher can then revise the assignment and re-test it.

**No student data is used anywhere.** All students are made up (synthetic). The only real data are
public, aggregate test results (NAEP) and blank assignments.

## Teacher app (start here)

```
cd ~/Desktop/Agents/PSIC_26_27/classroom_twin
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Your browser opens the app. To stop it, click in the terminal and press **Control + C**.

- **Sidebar:** choose the kind of class (typical, high-need, advanced), the number of students, and a class
  number for a different random class. Paste your Gemini (or Anthropic) API key once; it is saved on your computer only.
- **1 · Upload an assignment:** drop in a blank PDF, screenshot, or text file and click **Read it with AI**.
  Every setting shows the AI's answer and the quote it is based on. Yellow boxes need a look. Change anything,
  then click **Approve assignment**.
- **2 · Predictions:** class summary, the 3D classroom colored by predicted gain (hover over a desk), the students
  who need attention first, a table of every student with reasons, a fairness check, and details for one student.
- **3 · Change and re-test:** turn on scaffolding, add worked examples, change the difficulty, and so on.
  Predictions update immediately next to the original, and you can save the changed version.
- **4 · Suggestions:** choose an assignment and what matters most (highest average gain, most students gaining
  at least 1 point, or the 5 students who need attention first), then click **Find the best changes**. The twin
  tries every change you could make, and every combination of up to three, on the same students, and suggests the
  best ones, each with the reason and how many students it affects. A suggestion "holds up" only if it still beats
  the original in at least 80% of 200 re-tests with the assumed weights shifted ±40%. It also shows whether the
  changes narrow or widen gaps for free/reduced lunch, English learners, and students with an IEP.
  **Save suggested version** adds it to the lists so you can fine-tune it in tab 3.

The terminal programs below still work and do the same things.

## Getting new versions from Claude

1. Download the new `classroom_twin...zip` from Claude into Downloads. Don't unzip it.
2. In the VS Code terminal, in the classroom_twin folder:  `./update.sh`
3. Test it (`streamlit run app.py`), then commit and Sync.

The script never touches your API keys, uploads, approved assignments, seating chart, or validation data.
Old versions stay in Git history; name a version you want to find again with `git tag NAME`.

## Run it from the terminal

```
cd ~/Desktop/Agents/PSIC_26_27/classroom_twin
source .venv/bin/activate
pip install -r requirements.txt
python3 main.py
open classroom_3d.html
open prediction_3d.html
open prediction_revised_3d.html
python3 validate.py
```

`python3 validate.py` writes `validation_report.md`. To read it, open it in VS Code, then right-click the tab and choose **Open Preview**.

## Files

| File | What it does |
|---|---|
| `app.py` | **The teacher app** (Streamlit): upload, review, predictions, change and re-test |
| `update.sh` | Replaces the project files with the newest zip from Claude in your Downloads folder |
| `calibration.py` | **Every number the twin uses**, each labeled ASSUMPTION or EDIT ME: skills, misconceptions, class profiles, how traits relate, prediction weights |
| `students.py` | Makes synthetic students: scores, skill-by-skill knowledge, misconceptions, confidence, math anxiety, belonging, persistence, help-seeking, support needs, demographics |
| `assignments.py` | Describes an assignment and makes the predictions, including the low–high range and the revise-and-retest comparison |
| `reader.py` | **AI assignment reader**: reads a blank assignment, proposes settings with quoted evidence, checks them, and the teacher approves |
| `validate.py` | Evidence report: realistic students, NAEP test, AI accuracy, fairness |
| `classroom.py` | 3D room, desks (20–30), seating chart, hover details |
| `recommender.py` | **Suggestions** (new in 2.4): tries every change to an assignment and ranks them for one class; `python3 recommender.py` prints suggestions for the built-in sample |
| `main.py` | Runs everything; settings at the top (class type, number of students) |
| `validation/naep_items.csv` | You fill this in (see "NAEP test") |
| `validation/teacher_ratings.csv` | You fill this in (see "AI reader test") |

## What changed from version 1

- **Learning styles removed.** Research finds no benefit to matching teaching to a "visual/auditory/kinesthetic"
  style (Pashler et al., 2008). Replaced with traits research does link to learning: skill knowledge,
  misconceptions, self-efficacy, math anxiety, sense of belonging, persistence, help-seeking.
- **Realistic synthetic students.** Traits are generated so they relate to each other the way large surveys
  (PISA 2022, HSLS:09) describe, e.g. higher math anxiety goes with lower scores.
- **Three predictions instead of one:** percent correct (testable against real data), completion, and
  learning gain, which is shown **with a range** because it rests on assumptions.
- **Revise and retest:** an original and a revised assignment are compared for the same class.
- **Class profiles:** the same assignment is tested on a typical, high-need, and advanced class.
- **AI assignment reader** with strict accuracy rules.
- **Validation report** you can quote in the proposal.

## How a prediction works

1. **Percent correct.** The student's knowledge of the assignment's skills is compared with the task's
   difficulty. Then: misconceptions in those skills (−), math anxiety on hard tasks (−), confidence (+),
   heavy reading for English learners or weak readers (−), scaffolding on a stretch task (+), worked examples
   for an unlearned skill (+), and group work (+ if the student feels they belong, − if not).
2. **Completion.** Attendance (or 90% for homework), minus barriers: no home internet for online homework,
   long multi-step tasks for low-persistence students, likely to get stuck and not ask for help, IEP without
   scaffolding, one adult at home (homework only).
3. **Learning gain.** Largest when a student gets about 70% right: challenging but doable. It grows with
   feedback, with an assignment that targets a misconception the student actually has, and with persistence.
   It is multiplied by the chance of completing. The model reruns 200 times with every weight varied ±40%,
   and the 10th–90th percentile becomes the **range**.

**Race and gender are never used to make predictions.** They are used only to check fairness.

## AI assignment reader

1. You need an API key from **Google Gemini** (aistudio.google.com → Get API key) or **Anthropic**
   (console.anthropic.com). Paste it in the app's sidebar under **AI reader**; it is saved in
   `gemini_api_key.txt` or `api_key.txt` on your computer, and `.gitignore` keeps both off GitHub.
   If both are saved, Gemini is used. The model that answered is recorded in `reader_log.csv`.
2. Put a **blank** assignment (PDF, PNG/JPG screenshot, or .txt) in the folder and run:
   `python3 reader.py my_assignment.pdf`
3. For each setting you see the AI's answer and its quoted evidence. Settings marked `** CHECK **`
   need a look. Press Enter to accept, or type the right value.
4. The approved assignment is saved in `assignments_approved/`, and `python3 main.py` includes it automatically.

Built-in rules: allowed values only; every answer needs an exact quote or it becomes "unknown"; the program
rejects quotes that aren't really in the assignment; the AI reads twice and disagreements are flagged;
reading load is computed by the program; both the AI's answers and your final answers are logged in
`reader_log.csv`; and the AI never sees any student information.

## NAEP test: does the twin predict real question difficulty?

The NAEP Questions Tool (nces.ed.gov/nationsreportcard/nqt) has released questions with the real percent
of students nationally who answered correctly.

1. Choose **Mathematics, Grade 8** and pick 25–30 algebra-related questions. Include a range from easy to hard.
2. **Rate each question first, before you look at its percent correct.** You can use reader.py on a screenshot
   or rate it by hand with the difficulty rubric in `reader.py`. Fill in `item_id`, `year`, `grade`,
   `description`, `skills` (names from calibration.py, separated by `;`), `difficulty`, `steps`,
   `reading_load`, `item_type` (`mc` or `open`), and `rated_by`.
3. Then copy the national percent correct into `actual_pct_correct`. If shown, also fill in the percent for
   students eligible (`actual_pct_frl`) and not eligible (`actual_pct_not_frl`) for the National School
   Lunch Program, English learners, and students with disabilities. Leave blanks if not available.
4. Run `python3 validate.py`. The report shows how closely the twin's predictions track the real results,
   compared with a simpler scores-only model, and `validation_naep.html` charts it.

Rating before looking is what makes this a fair test. Report the results whatever they are.

## AI reader test: does the AI rate assignments like a teacher?

1. Collect 20–30 blank Algebra 1 assignments, for example from Illustrative Mathematics (free, openly
   licensed). Put them in the classroom_twin folder.
2. **Before running the AI**, you (and ideally a colleague) rate each one in `validation/teacher_ratings.csv`:
   one row per assignment per rater, with `assignment_file` set to the exact file name.
3. Run `python3 reader.py file1.pdf file2.pdf ... --ai-only` to record the AI's answers.
4. Run `python3 validate.py`. The report shows AI–teacher agreement by setting, and teacher–teacher
   agreement for comparison.

## Changing things

- Kind of class, class size, random class: top of `main.py` (`CLASS_PROFILE`, `N_STUDENTS`, `SEED`)
- Your school's numbers (free lunch %, English learners %, ...): `CLASS_PROFILES` in `calibration.py`
- Model weights: `MODEL_WEIGHTS` in `calibration.py`
- Seating: edit `seating_chart.csv` and rerun; delete it to go back to automatic seating

## Research behind the design

- Pashler, McDaniel, Rohrer & Bjork (2008). Learning styles: Concepts and evidence. *Psychological Science in the Public Interest*, 9(3).
- OECD (2023). PISA 2022 Results, Volume II (sense of belonging, math anxiety). PISA 2022 Database, oecd.org.
- NCES. High School Longitudinal Study of 2009 (HSLS:09), public-use file (self-efficacy, math identity).
- NCES. NAEP Questions Tool (released items and percent correct).
- Prihar et al. (2022). Exploring common trends in online educational experiments. EDM 2022. Data: osf.io/59shv (ASSISTments experiments; possible future test of predicted gains).
- Eedi, Mining Misconceptions in Mathematics dataset (more misconceptions to add to calibration.py).

## Privacy and safety

- All students are synthetic. No student records, surveys, or student work are collected.
- The AI reads only blank assignments.
- Real student data must never be added to this folder. If a future pilot uses classroom results, it must be
  de-identified, consented, and follow FERPA and school policy.
