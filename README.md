# MIRROR

## A Classroom Digital Twin for Teachers

> **Test an assignment on a synthetic version of your class before your students ever see it.**

Built for the Presidential SI Challenge (Educator category) by teachers at Charlotte Latin School.

## Live System

🌐 **MIRROR online:** [https://mirror-1twy.onrender.com](https://mirror-1twy.onrender.com)

- **Try the demo:** no password needed. Upload your own blank assignment and get 3 SI uses. Your uploads are
  private to you and deleted after 24 hours.
- **Team use:** sign in with the team password. The project lead gives it out in person; it is never written in
  this repository.

**No student data is used anywhere.** Every student in MIRROR is synthetic (made up and labeled "synthetic"). The
only real data are public, aggregate results (NAEP, College Board, NCES), published research, and the blank
assignments teachers upload.

---

## The Problem

A teacher usually finds out an assignment was too hard, too wordy or pitched at the wrong level only after students
have struggled with it. By then the class time is gone.

Teachers who want to check an assignment first have few options:

* Guess, based on past classes
* Ask a colleague to look it over
* Paste it into a chatbot, which rewrites it without knowing anything about the class, the lesson or the evidence

MIRROR gives the teacher a rehearsal: a synthetic class built from national data, a prediction for every student
with the reasons, and a rewrite that is checked problem by problem before the teacher can download it. The teacher
decides every change.

---

## What It Does

From the moment a teacher uploads a blank assignment:

1. **Privacy check.** A red warning reminds the teacher that the file goes to the SI. Reading is locked until the
   teacher confirms that no personal or school-identifying information is in it.
2. **The SI reads it twice.** It fills in the assignment's settings (difficulty, steps, vocabulary, supports), and
   every answer must quote the assignment. The program checks each quote against the page.
3. **The SI lists the topics in the assignment.** The teacher confirms them from a dropdown (or clicks "Confirm all
   topics in the assignment"). Confirmed topics are saved under the teacher's name.
4. **The SI compares the assignment, answer key and teacher notes.** It flags words in the assignment that the
   teacher's notes never use or name differently (for example "slope" vs. "rate of change"), notes written well
   above the assignment's reading level, skills the notes don't teach, and problems with no answer in the key.
5. **Predictions for a synthetic class like yours.** Percent correct for each student and the class, with reasons
   and a likely range, using NAEP's own formula and published effect sizes.
6. **Suggestions.** MIRROR tries every change (and combinations) and shows which help this class most. Which
   changes may be suggested, for which assignment types, is set by the team in each subject's file (for example,
   no group work for homework or tests, and no "make the problems easier" in math).
7. **A checked rewrite.** The SI rewrites with only the changes the teacher ticked. Every problem is solved three
   more times by the SI without the key, math is checked by the program with algebra, and disagreements are
   flagged. The Word download stays locked until the teacher confirms they read it.
8. **Versions and seating.** Optionally split the assignment into 2–4 versions for different groups and choose a
   seating plan.

---

## Key Design Decisions

### Cite, Fit, or Remove

Every number that changes a prediction either comes from a **published source**, was **fitted** by us from public
data, or was **removed**. Traits with no published effect size (math anxiety, belonging, persistence and others)
were taken out in version 4. Reading load and vocabulary are shown as **flags only**.

### The Team Sets Every Assumption

Where no study gives a value, the program does not guess. Every such value lives in one file, `assumptions.json`,
with the question it answers, its allowed range, **who set it, when, and why**. The code cannot set these values;
if the file is missing or a value is out of range, MIRROR stops with a message. Teachers see the full list under
**2 · Predictions → How is this calculated?**

### Evidence-First SI Reading

The SI's job is constrained by the program, not just by its instructions:

* Every setting needs an **exact quote** from the assignment, or it becomes "unknown"
* The program **checks each quote** against the document it claims to come from and drops any it can't find
* The SI reads **twice**; disagreements and low confidence are flagged to the teacher
* A "not there" claim (for example, "no answer in the key") counts only if **both reads** make it
* A setting without a verified answer gets a stated default from the assumptions sheet and is **always flagged**
* Reading level is computed by the program, not the SI
* Answer keys and teacher notes are read from pictures of the pages, so **handwritten answers** and pen marks
  added on a tablet are included (the typed text layer of a PDF leaves handwriting out)

### The Teacher Decides

MIRROR suggests; the teacher chooses. Topics count only after the teacher confirms them. Rewrites use only the
changes the teacher ticked. Downloads are locked until the teacher confirms they read the new assignment.

### Privacy by Design

* Students are synthetic; MIRROR never asks for real student information
* **Nothing about a school is ever sent to the SI.** School test scores are converted inside MIRROR
* A red warning and a required checkbox come before every upload to the SI
* Demo visitors' files are deleted after 24 hours

---

## Architecture

```text
Teacher uploads a blank assignment (+ optional answer key and lesson notes)
        │
        ▼
┌──────────────────────────────┐
│ Privacy check (red warning + │
│ required checkbox)           │
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐      ┌───────────────────────────┐
│ SI reader (2 reads)          │◄────►│ Quote checker (program)   │
│ + topics + document compare  │      │ every quote vs. its page  │
└──────────────┬───────────────┘      └───────────────────────────┘
               ▼
┌──────────────────────────────┐      ┌───────────────────────────┐
│ Teacher confirms topics,     │      │ calibration.py            │
│ fixes any setting            │      │ (cited / fitted numbers)  │
└──────────────┬───────────────┘      │ assumptions.json          │
               ▼                      │ (team-set values)         │
┌──────────────────────────────┐◄─────┴───────────────────────────┘
│ Synthetic class + predictions│
│ (NAEP formula, likely range) │
└──────────────┬───────────────┘
        ┌──────┴───────┐
        ▼              ▼
┌──────────────┐ ┌────────────────────────────┐
│ Suggestions  │ │ SI rewrite → 3 SI solves + │
│ and versions │ │ algebra check → teacher    │
└──────────────┘ │ confirms → Word download   │
                 └────────────────────────────┘
```

---

## Validation

**Does MIRROR know how hard a question is?** The SI rated 50 released NAEP Grade 8 math questions before their
results were looked at. 47 received a verified rating; for the other 3, the SI's answer could not be confirmed
against the question text, so they were left unrated rather than guessed.

| Measure (47 questions) | Result |
|---|---|
| Spearman ρ (ranking) | 0.41 (95% CI 0.12 to 0.63, p = 0.004) |
| Pearson r | 0.38 (95% CI 0.10 to 0.60, p = 0.009) |
| Average miss | 18.6 percentage points |
| Average bias | 9.0 points too high |

MIRROR ranks questions by difficulty better than it estimates their exact percent correct. Run the full report
with `python3 validate.py` or in tab 7.

---

## How a Prediction Works

All values and their sources are in `calibration.py`; team-set values are in `assumptions.json`.

1. **Difficulty.** The SI picks a level 1–5 from the subject's rubric and must quote the hardest typical problem.
   Each level is a real NAEP difficulty: the 70 NAEP 2022 Grade 8 algebra items split into five groups (medians
   −0.92, −0.20, 0.43, 1.03, 1.46).
2. **Students.** Each synthetic student has a hidden level in math and reading (0 = national average). Group gaps
   come from NAEP 2013 Grade 8; group sizes from NCES and OCR; math–reading correlation 0.55 (Singer & Strasser,
   2017). If a school's own SAT, ACT or ERB results are entered, the class is built to match them.
3. **Chance correct** = NAEP's formula: c + (1 − c) / (1 + e^(−1.7 · 0.90 · (level − difficulty))), with c = 0.16 for
   multiple choice. The level moves for:
   * a graded test or quiz: +0.08 to +0.60 SD (Wise & DeMars, 2005; Braun et al., 2011)
   * each support that fits the student: +0.06 SD, at most +0.20 SD total (Lortie-Forgues & Inglis, 2019; Kraft, 2020)
   * a topic not yet practiced: −0.405 to −0.655 log-odds (fitted from KDD Cup 2010 Algebra I data)
   * **practice on content the assignment builds on** (the "Already taught" list): +0.058 to +0.094 log-odds per
     practice opportunity, fitted from the same data (Koedinger et al., 2023, *PNAS*, find the same pattern).
     How many opportunities a class day is worth is a team-set value in `assumptions.json`
   * an independent school with no scores entered: math 0 to +0.69 SD, reading 0 to +0.37 SD (2017 SAT gap)
   * a different grade in a mixed class (Bloom et al., 2008)
4. **Taught math topics start from the classroom.** NAEP is taken by students who often haven't been taught the
   topic yet. For a topic being taught or already taught, the starting point is real Algebra I students' first tries
   during the unit (KDD Cup 2010; for example 74% right on linear equations), placed at difficulty level 2 (a
   team-set value). Harder levels and stronger or weaker students still differ by NAEP's gaps. The NAEP check still
   uses the national-test starting point.
5. **Likely range.** 200 reruns with each value drawn from its published range; 10th–90th percentile.
6. **Target.** About 80% correct (Rosenshine, 2012).

Race and gender are never used to make predictions or names. They are used only to audit fairness.
**Fictitious names** match the students' age: first names come from Social Security Administration baby-name
counts for the students' birth years (from the grade and the school year), surnames from the Census Bureau's 2010
surname file. Names are drawn at random, independent of every other trait.

---

## Get Started (Teachers, First Time)

You don't need to install anything. MIRROR runs in your web browser.

**You need:** the MIRROR link, the team password (or use **Try the demo**), and a **blank** assignment (PDF, Word
file, screenshot or text file). An answer key and your lesson notes are optional but help.

1. **Sign in** with the team password, or click **Try the demo**.
2. **1 · You:** type your name the same way every time. Your assignments, topics and preferences are saved under it.
3. **2 · School:** pick your school type. Optional: enter your school's SAT, ACT or ERB results (never sent to the SI).
4. **3 · Subject** and **4 · Class:** pick the subject, grade and number of students (4–30).
5. **5 · This lesson:** pick the assignment type and time. Under **Already taught**, pick the topics this
   assignment builds on and how long students have worked with each. This raises the predictions by the measured
   effect of practice.
6. **1 · Assignment tab:** read the red warning, remove any names or identifying information, tick the box, upload,
   and click **Read it**.
7. **Confirm the topics** the SI found, and read **"How your assignment, answer key and notes compare."**
8. **2 · Predictions:** see how a class like yours is likely to do and why.
9. **3 · Change and re-test** and **4 · Suggestions and rewrite:** try changes, then rewrite with the SI. Read the new
   version, tick the confirmation box, and download the Word file.
10. Optional: **5 · Versions and seating** and **6 · Teacher setup** (ten one-minute lessons that teach MIRROR your
    preferences).

MIRROR suggests; **you decide**. Always read a rewritten assignment before you use it with students.

---

## Components

| File | Purpose |
|---|---|
| `app.py` | The teacher app (Streamlit), 7 tabs |
| `reader.py` | SI assignment reader, quote checker, topic list, and assignment/key/notes comparison |
| `calibration.py` | Every cited or fitted number, with its source |
| `assumptions.json` | Every team-set value: question, value, allowed range, who set it, when, why |
| `students.py` | Builds synthetic students |
| `assignments.py` | Describes an assignment and makes the predictions, with the likely range |
| `school_scores.py` | Converts a school's SAT, ACT or ERB results (never sent to the SI) |
| `recommender.py` | Tries every change and ranks them for one class |
| `rewriter.py` | SI rewrite: three SI solves per problem, flags, Word file |
| `math_check.py` | The program's own algebra check (SymPy) |
| `grouping.py` | 1–4 versions per assignment, with a fairness table |
| `classroom.py` | 3D classroom, desk colors, seating |
| `teacher_profile.py` | Teacher preferences and confirmed topics, saved per teacher |
| `subjects.py`, `subject_packs/*.json` | One settings file per subject (wording, rubric, rewrite rules, which changes may be suggested for which assignment types) |
| `hosting.py` | Online sign-in, demo mode and its limits |
| `naep_rate.py`, `validate.py`, `validate_gains.py` | NAEP rating and the validation report |
| `main.py` | Runs everything from the terminal |
| `tools/fit_kdd.py`, `data/kdd_fit.json` | Fits the practice numbers from KDD Cup 2010 data |
| `tools/build_names.py`, `data/names_by_birth_year.json` | Synthetic students' names: SSA baby names by birth year, Census 2010 surnames |

---

## Technology Stack

| Layer | Technology |
|---|---|
| SI | Google Gemini (falls back between models when one is busy); Anthropic Claude as an automatic backup when every Gemini model is busy or rate-limited (needs `ANTHROPIC_API_KEY`) |
| App | Streamlit |
| Hosting | Render (Starter plan, 1 GB disk for saved work) |
| Math checking | SymPy |
| Documents | pypdf, pypdfium2 (page pictures, including handwriting), python-docx |
| 3D classroom | Plotly |
| Runtime | Python 3 |

---

## Deployment

### Online (recommended)

Render runs MIRROR from `render.yaml`. Passwords and the Gemini key are set in Render's settings
(`APP_PASSWORD`, `ADMIN_PASSWORD`, `GEMINI_API_KEY`, `MIRROR_DATA_DIR`), never in this repository. Every
`git push` updates the online app. **A new file must be added to git by name**, or the online app fails to start.

### On your own computer

```
cd ~/Desktop/Agents/PSIC_26_27/classroom_twin
pip install -r requirements.txt
streamlit run app.py
```

Paste a Gemini API key in the sidebar once; it is saved in `gemini_api_key.txt`, which `.gitignore` keeps off
GitHub. Work saved on your computer and work saved online are kept separately.

---

## Evidence Rules (Summary)

```text
Every SI answer        → must quote the document it comes from
Quote not found        → answer dropped (never guessed)
"Not there" claims     → kept only if both SI reads agree
No verified answer     → team-set default from assumptions.json, always flagged
Topics                 → count only after the teacher confirms them
Rewrite                → 3 SI solves + algebra check; download locked until the teacher confirms
Values with no source  → only in assumptions.json, with who set them and why
```

---

## Current Limits

* **Math is the most grounded subject.** Difficulty is fitted to NAEP Grade 8 Algebra and tested on 47 NAEP
  questions. Other subjects borrow the math difficulty scale, and their starting levels use reading and writing
  weights the team has not yet replaced with data.
* NAEP Grade 8 Algebra difficulty is used for every math course, Grade 6 Math through Calculus.
* The practice effect and the during-the-unit starting point come from Algebra I tutoring software with instant
  feedback, used mostly in schools that bought it; classroom practice and other classes may differ. The
  during-the-unit start has not yet been checked against real class results.
* The document comparison and topic list produce notes for the teacher; they don't change predictions.
* Predictions are for synthetic students: use them to compare versions of an assignment, never to judge a real student.

---

## Privacy and Safety

* All students are synthetic. No student records, surveys or student work are collected.
* The SI reads only what the teacher uploads: the blank assignment, and optionally the answer key and lesson notes.
  Anything typed in teacher notes goes to the SI, so notes must not contain student or school names.
* Nothing about a school (name, code, scores) is sent to the SI.
* Real student data must never be added to this folder. A future pilot with classroom results would need to be
  de-identified, covered by a school agreement, consented, and follow FERPA and school policy.

---

*MIRROR: rehearse the lesson before the students arrive.*
