# Validation report — Grade 9 Algebra 1 classroom twin

Generated 2026-12-01. No student data was used: all students are synthetic, and the only real data are public, aggregate test results and blank assignments.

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

Not run yet: 0 complete item(s) in validation/naep_items.csv (need at least 5, aim for 25-30). See README, 'NAEP test'.

## 3. AI assignment reader accuracy

Not run yet. Rate assignments by hand in validation/teacher_ratings.csv, run reader.py on the same files, then rerun this. See README, 'AI reader test'.

## 4. Fairness audit

Largest difference in average predicted gain (points) between groups, 10000 synthetic students; groups smaller than 100 are left out because their averages are too noisy:

| assignment | race_ethnicity gap | gender gap | frl gap | ell gap | iep gap |
|---|---|---|---|---|---|
| Equations worksheet (original) | 0.11 | 0.04 | 0.15 | 0.01 | 0.17 |
| Equations worksheet (revised) | 0.14 | 0.05 | 0.19 | 0.03 | 0.01 |
| Graphing lines online homework | 0.07 | 0.04 | 0.27 | 0.02 | 0.19 |
| Systems word problems (groups) | 0.03 | 0.04 | 0.12 | 0.17 | 0.09 |
| Integer warm-up | 0.04 | 0.03 | 0.1 | 0.0 | 0.16 |

- **Race and gender** are never used to make predictions, so their gaps should be close to zero; any remaining gap is random noise from group size.
- **FRL, ELL and IEP** gaps come from real barriers the model includes (e.g., no home internet, heavy reading load, no scaffolding). They show where an assignment may need support, not what students are capable of.

## What this does and does not show

- It tests whether the twin's **predicted percent correct** matches real public results, and whether the **AI reader** agrees with teachers.
- It does **not** prove the predicted **learning gains**. Those rest on the assumptions in calibration.py and are shown with a range. Testing them needs a consented, de-identified classroom pilot (next phase).
