"""
classroom.py — The physical 3D classroom: room, desks, teacher area, and
seating chart. Rendered with Plotly so the model can be rotated/zoomed in a browser.

Units are feet. Origin (0,0,0) is the back-left floor corner; the front of the
room (whiteboard + teacher desk) is at the far end of the y-axis.

Version 3: two ways to re-seat the class for an assignment —
  seat_in_groups()   students who get the same version sit together (by color)
  seat_front_first() preferential seating: lowest predicted gain nearest the teacher
and color_by="version" in build_figure(). Seating does not change any prediction:
the model has no rule for where a student sits.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass

import plotly.graph_objects as go

import calibration as cal
from students import Student


class ChartMismatch(ValueError):
    """The seating chart has none of the current student IDs (e.g. an old class)."""

ROOM_W, ROOM_D, ROOM_H = 30.0, 32.0, 10.0   # width (x), depth (y), height (z)
DESK_W, DESK_D, DESK_H = 2.0, 1.6, 2.3      # student desk size


@dataclass
class Desk:
    number: int
    x: float          # centre x
    y: float          # centre y
    student: Student | None = None


class Classroom:
    def __init__(self, n_desks: int = 24, columns: int = 6):
        if not 20 <= n_desks <= 30:
            raise ValueError("This classroom is designed for 20-30 desks.")
        self.desks = self._layout_desks(n_desks, columns)

    # -- layout -----------------------------------------------------------
    @staticmethod
    def _layout_desks(n: int, columns: int) -> list[Desk]:
        """Rows of desks facing the front (high y). Last row may be partial."""
        rows = -(-n // columns)                        # ceiling division
        x_gap = (ROOM_W - 6) / (columns - 1)           # 3 ft side aisles
        y_start, y_gap = 5.0, 4.5                      # back row → front
        desks, num = [], 1
        for r in range(rows):
            in_row = min(columns, n - r * columns)
            offset = (columns - in_row) * x_gap / 2    # centre a partial row
            for c in range(in_row):
                desks.append(Desk(num, 3 + offset + c * x_gap, y_start + r * y_gap))
                num += 1
        # number desks front-to-back so Desk 1 is nearest the teacher
        desks.sort(key=lambda d: (-d.y, d.x))
        for i, d in enumerate(desks, 1):
            d.number = i
        return desks

    # -- seating ----------------------------------------------------------
    def seat_students(self, students: list[Student]) -> None:
        if len(students) > len(self.desks):
            raise ValueError(f"{len(students)} students but only {len(self.desks)} desks.")
        for desk in self.desks:
            desk.student = None
        for desk, s in zip(self.desks, students):
            desk.student, s.desk_number = s, desk.number

    def seat_in_groups(self, students: list[Student], group_of: dict[str, str],
                       group_order: list[str]) -> None:
        """Seat each group together. Desks are filled in column strips (left to right,
        front to back), so a group occupies neighboring desks."""
        if len(students) > len(self.desks):
            raise ValueError(f"{len(students)} students but only {len(self.desks)} desks.")
        order = sorted(self.desks, key=lambda d: (round(d.x, 2), -d.y))
        rank = {g: i for i, g in enumerate(group_order)}
        ordered = sorted(students, key=lambda s: (rank.get(group_of.get(s.student_id), 99), s.student_id))
        for d in self.desks:
            d.student = None
        for desk, s in zip(order, ordered):
            desk.student, s.desk_number = s, desk.number

    def seat_front_first(self, students: list[Student], gain_of: dict[str, float]) -> None:
        """Preferential seating: lowest predicted gain at Desk 1 (front, nearest the teacher)."""
        if len(students) > len(self.desks):
            raise ValueError(f"{len(students)} students but only {len(self.desks)} desks.")
        desks = sorted(self.desks, key=lambda d: d.number)
        ordered = sorted(students, key=lambda s: (gain_of.get(s.student_id, 0.0), s.student_id))
        for d in self.desks:
            d.student = None
        for desk, s in zip(desks, ordered):
            desk.student, s.desk_number = s, desk.number

    def save_seating_chart(self, path) -> None:
        """Write the current seating to a CSV the teacher can edit.
        Only desk_number and student_id are read back; other columns are there to help decide."""
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["desk_number", "student_id", "avg_score", "math", "reading",
                        "ell", "iep", "self_efficacy", "math_anxiety", "belonging"])
            for d in sorted(self.desks, key=lambda d: d.number):
                s = d.student
                if s is None:
                    w.writerow([d.number, "", "", "", "", "", "", "", ""])
                else:
                    w.writerow([d.number, s.student_id, s.scores.average, s.scores.math, s.scores.reading,
                                s.ses.english_language_learner, s.profile.has_iep,
                                s.traits.self_efficacy, s.traits.math_anxiety, s.traits.belonging])

    def seat_from_chart(self, students: list[Student], path) -> None:
        """Seat students from a teacher-edited CSV (columns: desk_number, student_id).
        Anyone not placed in the chart is put at the remaining empty desks, with a warning."""
        by_id = {s.student_id: s for s in students}
        desks_by_num = {d.number: d for d in self.desks}
        for d in self.desks:
            d.student = None
        for s in students:
            s.desk_number = None

        with open(path, newline="") as f:
            chart_ids = {(r.get("student_id") or "").strip() for r in csv.DictReader(f)} - {""}
        if chart_ids and not chart_ids & set(by_id):
            raise ChartMismatch("The seating chart is for a different class.")

        placed = set()
        with open(path, newline="") as f:
            for line, row in enumerate(csv.DictReader(f), start=2):
                sid = (row.get("student_id") or "").strip()
                if not sid:
                    continue
                num = int(row["desk_number"])
                if num not in desks_by_num:
                    raise ValueError(f"Line {line}: desk {num} doesn't exist (desks are 1-{len(self.desks)}).")
                if sid not in by_id:
                    raise ValueError(f"Line {line}: unknown student ID '{sid}'.")
                if sid in placed:
                    raise ValueError(f"Line {line}: {sid} is assigned to more than one desk.")
                if desks_by_num[num].student is not None:
                    raise ValueError(f"Line {line}: desk {num} already has {desks_by_num[num].student.student_id}.")
                desks_by_num[num].student = by_id[sid]
                by_id[sid].desk_number = num
                placed.add(sid)

        leftovers = [s for s in students if s.student_id not in placed]
        empty = [d for d in sorted(self.desks, key=lambda d: d.number) if d.student is None]
        if len(leftovers) > len(empty):
            raise ValueError("More unplaced students than empty desks.")
        for s, d in zip(leftovers, empty):
            d.student, s.desk_number = s, d.number
        if leftovers:
            print("Note: not in your chart, auto-seated:",
                  ", ".join(f"{s.student_id}→desk {s.desk_number}" for s in leftovers))

    def print_desk_map(self) -> None:
        """Text map of the room as the teacher sees it from the front."""
        print("\n            [ WHITEBOARD / TEACHER ]")
        for y in sorted({d.y for d in self.desks}, reverse=True):
            row = sorted((d for d in self.desks if d.y == y), key=lambda d: d.x)
            print("  " + "  ".join(f"{d.number:>2}:{d.student.student_id if d.student else '------'}" for d in row))
        print()

    def find_student(self, student_id: str) -> Student | None:
        return next((d.student for d in self.desks if d.student and d.student.student_id == student_id), None)

    # -- 3D rendering -----------------------------------------------------
    @staticmethod
    def _box(x0, y0, z0, dx, dy, dz, color, name, hover="", opacity=1.0):
        x = [x0, x0+dx, x0+dx, x0, x0, x0+dx, x0+dx, x0]
        y = [y0, y0, y0+dy, y0+dy, y0, y0, y0+dy, y0+dy]
        z = [z0, z0, z0, z0, z0+dz, z0+dz, z0+dz, z0+dz]
        return go.Mesh3d(
            x=x, y=y, z=z,
            i=[7, 0, 0, 0, 4, 4, 6, 6, 4, 0, 3, 2],
            j=[3, 4, 1, 2, 5, 6, 5, 2, 0, 1, 6, 3],
            k=[0, 7, 2, 3, 6, 7, 1, 1, 5, 5, 7, 6],
            color=color, opacity=opacity, flatshading=True,
            name=name, hovertext=hover or name, hoverinfo="text", showlegend=False,
        )

    @staticmethod
    def _legend_traces(color_by: str, version_colors: dict | None = None) -> list:
        """Invisible traces that exist only to draw the key and color bar."""
        def item(name, color, symbol="square"):
            return go.Scatter3d(x=[None], y=[None], z=[None], mode="markers", name=name,
                                marker=dict(size=10, color=color, symbol=symbol), showlegend=True)

        items = [item("Chair", "#3b5f8a"), item("Teacher desk", "#6b4f3a"),
                 item("Empty desk", "#bbbbbb")]

        red_green = [[0, "rgb(220,80,90)"], [1, "rgb(0,220,90)"]]
        if color_by == "average":
            scale = dict(cmin=55, cmax=95, title="Avg test<br>score")
        elif color_by == "prediction":
            scale = dict(cmin=0, cmax=3, title="Predicted<br>gain (pts)")
        else:
            scale = None

        if scale:   # gradient color bar on the right
            items.append(go.Scatter3d(
                x=[None], y=[None], z=[None], mode="markers", showlegend=False, hoverinfo="skip",
                marker=dict(color=[scale["cmin"]], colorscale=red_green, cmin=scale["cmin"],
                            cmax=scale["cmax"], showscale=True,
                            colorbar=dict(title=scale["title"], thickness=18, len=0.6, x=0.98)),
            ))
        elif color_by == "version" and version_colors:
            items += [item(f"Version: {name}", hexcode) for name, hexcode in version_colors.items()]
        elif color_by == "ses":
            items += [item("Desk: low income", "#d9534f"), item("Desk: middle income", "#f0ad4e"),
                      item("Desk: high income", "#5cb85c")]
        else:
            items.append(item("Student desk", "#4a7ab5"))
        return items

    def build_figure(self, color_by: str = "average", predictions=None, title_note: str = "",
                     version_of: dict | None = None, version_colors: dict | None = None) -> go.Figure:
        """color_by: 'average' (test score), 'ses' (income band), 'prediction', 'version', or 'none'.
        For 'prediction', pass a DataFrame from assignments.predict_class().
        For 'version', pass version_of {student_id: version name} and version_colors {name: hex}."""
        pred = {} if predictions is None else predictions.set_index("student_id").to_dict("index")
        traces = [
            self._box(0, 0, -0.2, ROOM_W, ROOM_D, 0.2, "#cbb89d", "Floor"),
            self._box(0, ROOM_D, 0, ROOM_W, 0.3, ROOM_H, "#e9e4da", "Front wall", opacity=0.35),
            self._box(-0.3, 0, 0, 0.3, ROOM_D, ROOM_H, "#e9e4da", "Left wall", opacity=0.15),
            self._box(8, ROOM_D - 0.1, 3, 14, 0.1, 4, "#f8f8f8", "Whiteboard"),
            self._box(ROOM_W - 9, ROOM_D - 5, 0, 5, 2.5, 2.6, "#6b4f3a", "Teacher desk"),
        ]

        ses_colors = {"low": "#d9534f", "middle": "#f0ad4e", "high": "#5cb85c"}
        for d in self.desks:
            s = d.student
            if s is None:
                color, hover = "#bbbbbb", f"Desk {d.number}<br>(empty)"
            else:
                if color_by == "average":
                    t = max(0, min(1, (s.scores.average - 55) / 40))   # 55→red, 95→green
                    color = f"rgb({int(220*(1-t))},{int(80+140*t)},90)"
                elif color_by == "prediction" and s.student_id in pred:
                    t = max(0, min(1, pred[s.student_id]["expected_gain"] / 3))   # 0→red, 3+→green
                    color = f"rgb({int(220*(1-t))},{int(80+140*t)},90)"
                elif color_by == "version" and version_of and s.student_id in version_of:
                    color = (version_colors or {}).get(version_of[s.student_id], "#4a7ab5")
                elif color_by == "ses":
                    color = ses_colors[s.ses.household_income_band]
                else:
                    color = "#4a7ab5"
                hover = (f"<b>Desk {d.number} — {s.student_id}</b><br>"
                         f"Avg score: {s.scores.average}<br>"
                         f"Reading {s.scores.reading} · Math {s.scores.math}<br>"
                         f"Science {s.scores.science} · Writing {s.scores.writing}<br>"
                         f"Income band: {s.ses.household_income_band} · FRL: {s.ses.free_reduced_lunch}<br>"
                         f"ELL: {s.ses.english_language_learner} · IEP: {s.profile.has_iep}<br>"
                         f"Attendance: {s.profile.attendance_rate:.0%}<br>"
                         f"Confidence {s.traits.self_efficacy} · Math anxiety {s.traits.math_anxiety} · "
                         f"Belonging {s.traits.belonging}<br>"
                         f"Persistence {s.traits.persistence} · Help-seeking {s.traits.help_seeking}<br>"
                         f"Misconceptions: {len(s.misconceptions)}")
                if version_of and s.student_id in version_of:
                    hover += f"<br><b>Version: {version_of[s.student_id]}</b>"
                if s.student_id in pred:
                    p = pred[s.student_id]
                    rng = (f" (range {p['gain_low']}-{p['gain_high']})" if "gain_low" in p else "")
                    hover += (f"<br><b>Predicted gain: +{p['expected_gain']}{rng}</b><br>"
                              f"Predicted correct: {p['pct_correct']:.0%} · completion {p['completion_prob']:.0%}"
                              f"<br>{p['why'].replace('; ', '<br>')}")
            # desktop + chair
            traces.append(self._box(d.x - DESK_W/2, d.y - DESK_D/2, DESK_H - 0.15, DESK_W, DESK_D, 0.15,
                                    color, f"Desk {d.number}", hover))
            traces.append(self._box(d.x - 0.15, d.y - 0.15, 0, 0.3, 0.3, DESK_H - 0.15, "#555", "leg", hover))
            traces.append(self._box(d.x - 0.7, d.y - DESK_D/2 - 1.3, 0, 1.4, 1.2, 1.4, "#3b5f8a",
                                    f"Chair {d.number}", hover))

        # floating ID labels above desks
        traces.append(go.Scatter3d(
            x=[d.x for d in self.desks], y=[d.y for d in self.desks], z=[DESK_H + 0.8] * len(self.desks),
            mode="text", text=[d.student.student_id if d.student else f"#{d.number}" for d in self.desks],
            textfont=dict(size=10, color="#222"), hoverinfo="skip", showlegend=False,
        ))

        traces += self._legend_traces(color_by, version_colors)

        fig = go.Figure(traces)
        fig.update_layout(
            title=f"{cal.GRADE_LABEL} classroom — {len(self.desks)} desks (colored by: {color_by}){title_note}",
            scene=dict(
                xaxis=dict(range=[-1, ROOM_W + 1], title="width (ft)"),
                yaxis=dict(range=[-1, ROOM_D + 1], title="depth (ft)"),
                zaxis=dict(range=[-0.5, ROOM_H], title="height (ft)"),
                aspectmode="data",
                camera=dict(eye=dict(x=-1.3, y=-1.6, z=1.1)),
            ),
            margin=dict(l=0, r=0, t=40, b=0),
            showlegend=True,
            legend=dict(title="Key", x=0.01, y=0.95, bgcolor="rgba(255,255,255,0.85)",
                        bordercolor="#999", borderwidth=1),
        )
        return fig
