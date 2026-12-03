"""
calibration.py — Every number the twin is built on, in one place.

Nothing here comes from real students. These are the settings used to
GENERATE synthetic (made-up) students and to turn assignment features into
predictions. Each value says where it comes from:

  [ASSUMPTION]  a starting guess. The direction is supported by research
                (cited in README), but the exact size is ours to test.
  [EDIT ME]     should be changed to describe your own school or class.
  [SOURCE]      the number itself comes from a published source (see WEIGHT_SOURCES).

Version 3: the success-rate target is 80% (Rosenshine, 2012) instead of 70%,
every prediction weight has an entry in WEIGHT_SOURCES saying whether its
number has a source, and three weights were added for the general (any-subject)
layer: technical vocabulary and math demand.

If you change a number, rerun:  python3 main.py   and   python3 validate.py
"""

GRADE_LABEL = "Grade 9"           # the course name comes from the subject pack (subject_packs/)
ID_PREFIX = "S9"          # student IDs look like S9-0001
AGES = (14, 14, 15, 15)   # picked at random for each student

# ---------------------------------------------------------------------------
# Algebra 1 skills and common misconceptions
# ---------------------------------------------------------------------------
# skill: (name shown to teachers, how much easier/harder than average [ASSUMPTION])
SKILLS = {
    "integers":               ("Operations with integers",          +0.8),
    "fractions":              ("Fractions and rational numbers",    +0.2),
    "proportional_reasoning": ("Ratios and proportional reasoning", +0.1),
    "expressions":            ("Writing/simplifying expressions",    0.0),
    "linear_equations":       ("Solving linear equations",          -0.2),
    "graphing_lines":         ("Slope and graphing lines",          -0.4),
    "exponents":              ("Exponents",                         -0.3),
    "systems":                ("Systems of equations",              -0.9),
}

# Well-known algebra misconceptions. More can be added from the public Eedi
# misconception dataset (see README).  id: (skill, description)
MISCONCEPTIONS = {
    "neg_times_neg":          ("integers", "Thinks a negative times a negative is negative"),
    "subtract_negative":      ("integers", "Treats subtracting a negative as ordinary subtraction"),
    "add_denominators":       ("fractions", "Adds fractions by adding tops and bottoms"),
    "bigger_denominator":     ("fractions", "Thinks a bigger denominator means a bigger fraction"),
    "additive_ratio":         ("proportional_reasoning", "Adds instead of multiplying to scale a ratio"),
    "distribute_first_term":  ("expressions", "Distributes to only the first term in parentheses"),
    "combine_unlike_terms":   ("expressions", "Combines unlike terms (3x + 2 = 5x)"),
    "one_side_only":          ("linear_equations", "Does an operation to only one side of an equation"),
    "equals_means_answer":    ("linear_equations", "Reads '=' as 'the answer is' instead of 'balanced'"),
    "slope_run_over_rise":    ("graphing_lines", "Computes slope as run over rise"),
    "intercept_mixup":        ("graphing_lines", "Confuses the x- and y-intercepts"),
    "exponent_as_multiply":   ("exponents", "Treats 2^3 as 2 x 3"),
    "negative_exponent_sign": ("exponents", "Thinks a negative exponent makes a number negative"),
    "systems_one_equation":   ("systems", "Solves one equation and stops"),
}
MISCONCEPTION_RATE = 0.55   # [ASSUMPTION] chance of holding a misconception when a skill is not yet learned

# ---------------------------------------------------------------------------
# Class profiles  [EDIT ME]  — describe the kind of class to simulate.
# ---------------------------------------------------------------------------
CLASS_PROFILES = {
    "typical": dict(math_mean=72, math_sd=12, reading_mean=74, reading_sd=11,
                    frl=0.45, ell=0.10, iep=0.14, plan_504=0.05,
                    no_internet_if_frl=0.20, no_internet_otherwise=0.04),
    "high_need": dict(math_mean=64, math_sd=13, reading_mean=65, reading_sd=13,
                      frl=0.80, ell=0.25, iep=0.18, plan_504=0.05,
                      no_internet_if_frl=0.25, no_internet_otherwise=0.06),
    "advanced": dict(math_mean=83, math_sd=9, reading_mean=82, reading_sd=9,
                     frl=0.15, ell=0.04, iep=0.08, plan_504=0.06,
                     no_internet_if_frl=0.10, no_internet_otherwise=0.02),
}
FRL_MATH_SHIFT = -0.30    # [ASSUMPTION] in standard deviations
ELL_READING_SHIFT = -0.50 # [ASSUMPTION] in standard deviations

# ---------------------------------------------------------------------------
# How traits relate to each other  [ASSUMPTION]
# ---------------------------------------------------------------------------
# Order: math, reading, self_efficacy, math_anxiety, belonging, persistence, help_seeking
# Directions follow large surveys (PISA 2022, HSLS:09): math anxiety goes down
# as math scores go up; self-efficacy goes up. Exact sizes are placeholders to
# replace with values computed from the public PISA/HSLS files.
TRAIT_ORDER = ["math", "reading", "self_efficacy", "math_anxiety",
               "belonging", "persistence", "help_seeking"]
TRAIT_CORRELATIONS = [
    # math  read   se    anx   bel   pers  help
    [1.00, 0.70, 0.45, -0.35, 0.10, 0.25, 0.00],   # math
    [0.70, 1.00, 0.25, -0.20, 0.10, 0.20, 0.00],   # reading
    [0.45, 0.25, 1.00, -0.50, 0.25, 0.35, 0.15],   # self_efficacy
    [-0.35, -0.20, -0.50, 1.00, -0.20, -0.15, -0.10],  # math_anxiety
    [0.10, 0.10, 0.25, -0.20, 1.00, 0.20, 0.30],   # belonging
    [0.25, 0.20, 0.35, -0.15, 0.20, 1.00, 0.20],   # persistence
    [0.00, 0.00, 0.15, -0.10, 0.30, 0.20, 1.00],   # help_seeking
]

# ---------------------------------------------------------------------------
# Prediction weights  [ASSUMPTION]  — the uncertainty range in every
# prediction comes from letting each weight vary by +/- UNCERTAINTY.
# ---------------------------------------------------------------------------
POINTS_PER_SD = 10.0      # 1 standard deviation = 10 points on the 0-100 score scale
UNCERTAINTY = 0.40        # each weight may be 40% higher or lower than listed
UNCERTAINTY_DRAWS = 200   # how many times the model reruns to build the range

MODEL_WEIGHTS = {
    # --- chance of answering correctly (log-odds scale) ---
    "difficulty_step":        0.90,  # each rubric level (1-5) makes the task this much harder
    "anxiety_on_hard_tasks":  0.30,  # high math anxiety lowers success when the MATH load is 3+
    "self_efficacy":          0.20,  # math confidence raises success (scaled by how much math the task has)
    "reading_load_weak":      0.25,  # per reading-load level above 2, for weak readers / ELL
    "vocab_load_weak":        0.20,  # per technical-vocabulary level above 2, for weak readers / ELL
    "math_demand_weak":       0.20,  # non-math subjects: per math-demand level above 2, math score < 65
    "misconception_hit":      0.35,  # per misconception the student holds in the assignment's skills
    "scaffold_stretch":       0.40,  # hints/chunked steps help when the task is above the student
    "worked_examples_low":    0.30,  # worked examples help students who have not learned the skill
    "group_belonging":        0.20,  # group work helps students who feel they belong...
    "group_low_belonging":    0.10,  # ...and slightly hurts those who do not
    "mc_guessing":            0.25,  # multiple-choice floor (4 options)

    # --- chance of finishing ---
    "no_internet":            0.45,  # online homework without home internet
    "low_persistence_steps":  0.05,  # per step above 2, for low-persistence students
    "stuck_no_help":          0.10,  # likely stuck + rarely asks for help + no scaffolding
    "single_adult_homework":  0.05,  # less adult time at home (homework only)
    "iep_unscaffolded":       0.15,  # IEP student without scaffolding

    # --- learning gain ---
    "max_effect_sd":          0.25,  # best case for ONE well-matched assignment, in SD
    "best_success_rate":      0.80,  # gain peaks when the student gets ~80% right  [SOURCE: Rosenshine 2012]
    "fit_width":              0.25,  # how quickly gain falls off away from that peak
    "feedback_immediate":     0.30,  # +30% gain with immediate feedback
    "feedback_end":           0.10,  # +10% with feedback at the end
    "targets_misconception":  0.25,  # +25% if the assignment addresses a misconception the student has
    "worked_examples_gain":   0.15,  # +15% for low-mastery students
    "persistence_gain":       0.10,  # persistence 1 → -10%, 5 → +10%
}

# Where each number comes from. "SOURCE" means a published source gives the
# number (or a value it rounds to). "ASSUMPTION" means research supports the
# DIRECTION (cited where known) but no source gives the size — the number is
# ours, it is varied ±40% in every prediction, and it should be described as an
# assumption in the paper. Nothing here was made up to look like a source.
ROSENSHINE = ("Rosenshine (2012), Principles of Instruction, American Educator 36(1):12-39 — "
              "recommends an optimal success rate of about 80%")
HATTIE = ("Hattie & Timperley (2007), Review of Educational Research 77(1):81-112; Wisniewski, Zierer & "
          "Hattie (2020), Frontiers in Psychology 10:3087 (feedback d = 0.48, heterogeneous)")
KALYUGA = "Kalyuga, Ayres, Chandler & Sweller (2003), Educational Psychologist 38(1):23-31 (expertise reversal)"
WEIGHT_SOURCES = {
    "best_success_rate":     ("SOURCE", ROSENSHINE),
    "feedback_immediate":    ("ASSUMPTION", "Direction: " + HATTIE + ". No source gives +30%; evidence on "
                                            "immediate vs. delayed feedback is mixed."),
    "feedback_end":          ("ASSUMPTION", "Direction: " + HATTIE + ". No source gives +10%."),
    "worked_examples_low":   ("ASSUMPTION", "Shape (helps novices, not experts): " + KALYUGA + ". Size is ours."),
    "worked_examples_gain":  ("ASSUMPTION", "Shape: " + KALYUGA + ". Size is ours."),
    "anxiety_on_hard_tasks": ("ASSUMPTION", "Direction: math anxiety goes with lower math performance "
                                            "(OECD PISA 2022). Size is ours."),
    "max_effect_sd":         ("ASSUMPTION", "No source found for the 0.25 SD (2.5-point) ceiling for one "
                                            "assignment. Candidates to check: published effect-size benchmarks."),
    "mc_guessing":           ("SOURCE", "Arithmetic: 1 in 4 chance of guessing right with 4 options."),
}
# Every weight without an entry above is an [ASSUMPTION] with no source for its size.
for _k in MODEL_WEIGHTS:
    WEIGHT_SOURCES.setdefault(_k, ("ASSUMPTION", "No source found for this number; direction from the "
                                                 "research cited in README. Varied ±40% in every prediction."))
UNCERTAINTY_SOURCE = ("ASSUMPTION", "No source found for ±40%. Candidate to check: confidence intervals "
                                    "from meta-analyses.")

# Columns used ONLY to audit fairness — never prediction inputs.
EQUITY_COLUMNS = ("race_ethnicity", "gender", "adults_in_home", "frl", "ell", "iep")
