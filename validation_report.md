# Validation report — Grade 9 classroom twin

Generated 2026-12-05. No student data was used: all students are synthetic, and the only real data are public, aggregate test results and blank assignments.

## 1. Realistic synthetic students

10000 synthetic students, 'typical' profile.

How traits relate (correlations; targets are the settings in calibration.py):

| pair | target | generated | difference |
|---|---|---|---|
| math ↔ reading | 0.7 | 0.69 | -0.01 |
| math ↔ self_efficacy | 0.45 | 0.45 | 0.0 |
| math ↔ math_anxiety | -0.35 | -0.35 | 0.0 |
| math ↔ belonging | 0.1 | 0.12 | 0.02 |
| math ↔ persistence | 0.25 | 0.24 | -0.01 |
| math ↔ help_seeking | 0.0 | -0.01 | -0.01 |
| reading ↔ math_anxiety | -0.2 | -0.2 | 0.0 |
| self_efficacy ↔ math_anxiety | -0.5 | -0.5 | 0.0 |
| self_efficacy ↔ belonging | 0.25 | 0.26 | 0.01 |
| self_efficacy ↔ persistence | 0.35 | 0.35 | 0.0 |
| self_efficacy ↔ help_seeking | 0.15 | 0.15 | 0.0 |

Largest difference from target: 0.02 (close match). Small differences are expected because scores are capped at 0-100 and traits are rounded to a 1-5 scale.

Group sizes:

| group | target | generated |
|---|---|---|
| free/reduced lunch | 0.45 | 0.45 |
| English learners | 0.1 | 0.1 |
| IEP | 0.14 | 0.13 |

## 2. Predicting real test-question difficulty (NAEP)

Not run yet: 0 complete item(s) in validation/naep_items.csv (need at least 5, aim for 25-30). Rate questions with python3 naep_rate.py or tab 7 in the app. If you edited the file in Numbers, save it with File > Export To > CSV.

## 3. AI assignment reader

3 assignment file(s) read. The AI reads each assignment twice; "two AI reads agree" is how often both reads gave the same answer. "Teacher fixed it" is how often a teacher changed the AI's automatic setting (version 3 and later).

| setting | assignments | two AI reads agree | needed a check | teacher fixed it |
|---|---|---|---|---|
| difficulty | 3 | 100% | 0% | 0% |
| feedback | 3 | 100% | 0% | 0% |
| group_work | 3 | 100% | 0% | 0% |
| item_type | 3 | 100% | 0% | 0% |
| math_demand | 1 | 100% | 0% | 0% |
| scaffolded | 3 | 75% | 25% | 0% |
| skills | 2 | 100% | 0% | 0% |
| steps | 3 | 100% | 0% | 0% |
| targets_misconceptions | 2 | 100% | 0% | 0% |
| vocab_load | 3 | 100% | 0% | 0% |
| worked_examples | 3 | 100% | 0% | 0% |

This measures consistency, not correctness: two reads can agree and both be wrong. The NAEP test (section 2) is the check against real results.

## 4. Fairness audit

Largest difference in average predicted gain (points) between groups, 10000 synthetic students; groups smaller than 100 are left out because their averages are too noisy:

| assignment | race_ethnicity gap | gender gap | frl gap | ell gap | iep gap |
|---|---|---|---|---|---|
| Equations worksheet (original) | 0.07 | 0.01 | 0.18 | 0.01 | 0.17 |
| Equations worksheet (revised) | 0.1 | 0.03 | 0.24 | 0.03 | 0.05 |
| Graphing lines online homework | 0.07 | 0.04 | 0.28 | 0.06 | 0.18 |
| Systems word problems (groups) | 0.04 | 0.06 | 0.1 | 0.13 | 0.06 |
| Integer warm-up | 0.05 | 0.03 | 0.04 | 0.0 | 0.25 |

- **Race and gender** are never used to make predictions, so their gaps should be close to zero; any remaining gap is random noise from group size.
- **FRL, ELL and IEP** gaps come from real barriers the model includes (e.g., no home internet, heavy reading load, no scaffolding). They show where an assignment may need support, not what students are capable of.

## 5. Version fairness

Tab 5 groups students into versions by predicted success on each assignment. Here 10000 synthetic students are split into 4 equal tiers the same way, and the share of each race and gender group in the lowest tier is compared with its share of everyone (groups under 100 students left out):

| assignment | by | largest difference in share, lowest tier vs. everyone |
|---|---|---|
| Equations worksheet (original) | race/ethnicity | 0.4 pts |
| Equations worksheet (original) | gender | 0.6 pts |
| Graphing lines online homework | race/ethnicity | 0.7 pts |
| Graphing lines online homework | gender | 1.3 pts |
| Systems word problems (groups) | race/ethnicity | 1.4 pts |
| Systems word problems (groups) | gender | 0.2 pts |
| Integer warm-up | race/ethnicity | 1.9 pts |
| Integer warm-up | gender | 1.7 pts |

Race and gender are not inputs, so differences should be small (random noise). In real classrooms, group gaps in prior achievement would show up here — that is why a teacher should review who gets which version.

## 6. Learning-gain check (ASSISTments experiments)

Not run yet: no experiments coded in validation/assistments_experiments.csv. See the top of validate_gains.py. The data license must be confirmed first.

## What this does and does not show

- It tests whether the twin's **predicted percent correct** matches real public results (NAEP), whether the **AI reader** is consistent, and — once experiments are coded — whether the twin picks the winner of real ASSISTments experiments.
- It does **not** prove the size of predicted **learning gains**. Most weights are assumptions (see WEIGHT_SOURCES in calibration.py) and are shown with a range. Testing them properly needs a consented, de-identified classroom pilot (next phase).
