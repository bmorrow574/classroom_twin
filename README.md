# Grade 5 Classroom Digital Twin (SI Presidential Challenge)

## Setup
```
python -m venv .venv
# Windows: .venv\Scripts\activate    Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
python main.py
```
Open `classroom_3d.html` in a browser — drag to rotate, scroll to zoom, hover a desk to see that student's data.

## Files
- `students.py` — student data model (ID, test scores, socioeconomic info, learning profile) + synthetic data generator
- `classroom.py` — room dimensions, desk layout (20–22 desks), seating, 3D rendering
- `assignments.py` — define assignments and predict their effectiveness per student and for the whole class
- `main.py` — builds the class, seats students, runs assignment predictions, exports the 3D views and CSVs

## Predicting assignment effectiveness
Add an assignment in `main.py`:
```python
Assignment("Fraction pizza lab", subject="math", difficulty=3, modality="kinesthetic",
           group_work=True, scaffolded=True)
```
The model estimates, for each student, the expected score gain and the chance they complete the work, and lists the reasons. It looks at:
- difficulty vs. the student's current level (zone of proximal development)
- learning-style match, scaffolding, group work
- barriers such as no home internet, reading load for ELL students, IEP without scaffolding

Weights live in `MODEL_WEIGHTS` in `assignments.py`. They are starting assumptions to be calibrated with real classroom results.
`prediction_3d.html` colors each desk by predicted gain; hover for the explanation.

## Tweaks
- Desk count: `Classroom(n_desks=20)` (20–22 allowed)
- Desk coloring: `build_figure(color_by="ses")`, `"prediction"`, or `"none"`
- New random class: change `seed` in `generate_class`

## Privacy note
All student data is synthetic. If real student records are ever used, keep them de-identified (IDs only) and follow FERPA and school policy.
