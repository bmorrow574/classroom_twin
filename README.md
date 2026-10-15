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
- `main.py` — builds the class, seats students, exports `classroom_3d.html` and `students.csv`

## Tweaks
- Desk count: `Classroom(n_desks=20)` (20–22 allowed)
- Desk coloring: `build_figure(color_by="ses")` or `"none"`
- New random class: change `seed` in `generate_class`

## Privacy note
All student data is synthetic. If real student records are ever used, keep them de-identified (IDs only) and follow FERPA and school policy.
