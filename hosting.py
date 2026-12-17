"""
hosting.py — settings for running MIRROR online (Render) for a team of teachers.

On your own computer nothing here is switched on: the app works exactly as before.
Online, these are set in Render (Environment tab), never in a file on GitHub:

  APP_PASSWORD      the team password every teacher types once per visit
  ADMIN_PASSWORD    your password for the project tools (tab 7, the validation report)
  GEMINI_API_KEY    the school's Gemini key (teachers never see it)
  MIRROR_DATA_DIR   where saved work lives; render.yaml points this at the storage disk
  DEMO              "off" hides the "Try the demo" button (it is on by default online)
  DEMO_USES         SI uses each demo visitor gets (default 3)
  DEMO_DAILY_LIMIT  SI uses for ALL demo visitors together per day (default 60), to cap the Gemini bill

Demo visitors (judges, anyone with the link) need no password. They upload their own blank assignments,
get DEMO_USES SI uses, and never see anyone else's work. Their files are deleted after a day.

Everything the app saves (lesson banks, teacher preferences, logs, NAEP ratings, uploads)
goes in MIRROR_DATA_DIR, so it survives restarts and new versions of the code.
"""

from __future__ import annotations

import datetime as dt
import hmac
import json
import os
import secrets
import shutil
import time
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent
DATA_DIR = os.environ.get("MIRROR_DATA_DIR", "").strip()
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
HOSTED = bool(APP_PASSWORD or DATA_DIR or os.environ.get("RENDER"))


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


DEMO_ENABLED = bool(APP_PASSWORD) and os.environ.get("DEMO", "on").strip().lower() not in ("off", "no", "0", "false")
DEMO_USES = _int_env("DEMO_USES", 3)
DEMO_DAILY_LIMIT = _int_env("DEMO_DAILY_LIMIT", 60)
DEMO_PREFIX = "Demo visitor"            # demo names look like "Demo visitor 4821"
DEMO_SLUG = "demo_visitor_"             # the same name as it appears in file names
DEMO_KEEP_HOURS = 24
DEMO_USAGE_FILE = Path("demo_usage.json")

# Files and folders copied from the code into an empty data folder the first time, so the
# online app starts with the same lesson bank and NAEP file as the GitHub copy.
SEED = ["assignments_approved", "validation", "seating_chart.csv"]


def use_data_dir() -> None:
    """Work inside the data folder (online only). Safe to call on every rerun."""
    if not DATA_DIR:
        return
    data = Path(DATA_DIR)
    data.mkdir(parents=True, exist_ok=True)
    for name in SEED:
        src, dst = CODE_DIR / name, data / name
        if src.exists() and not dst.exists():
            if src.is_dir():
                shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".DS_Store"))
            else:
                shutil.copy2(src, dst)
    if Path.cwd().resolve() != data.resolve():
        os.chdir(data)


def _same(typed: str, real: str) -> bool:
    return bool(real) and hmac.compare_digest(typed.encode(), real.encode())


def require_team_password(st) -> None:
    """Online: stop here until the team password is typed or the demo is chosen. On your computer: do nothing."""
    if not APP_PASSWORD or st.session_state.get("signed_in"):
        return
    st.markdown("## MIRROR")
    st.markdown("Classroom digital twin: test an assignment on a synthetic class before you teach it.")
    if DEMO_ENABLED:
        cleanup_demo()
        with st.container(border=True):
            st.markdown("#### Try the demo")
            st.markdown(f"No account or password needed. Upload one of **your own blank assignments** (PDF, Word "
                        f"file, screenshot or text file), and MIRROR predicts how a synthetic class will do, suggests "
                        f"changes, and can rewrite it with the SI. You get **{DEMO_USES} SI uses** (reading an "
                        f"assignment or rewriting it each count as one).")
            st.caption("All students are synthetic. Please upload blank assignments only, with no student names or "
                       f"student work. Demo uploads are visible only to you and are deleted after "
                       f"{DEMO_KEEP_HOURS} hours.")
            if st.button("Try the demo", type="primary"):
                start_demo(st)
                st.rerun()
    st.markdown("#### Team sign-in")
    with st.form("sign_in"):
        typed = st.text_input("Team password", type="password", placeholder="Team password")
        if st.form_submit_button("Open MIRROR", type="primary"):
            if _same(typed, APP_PASSWORD):
                st.session_state["signed_in"] = True
                st.rerun()
            st.error("That password is not right. Ask the person who sent you the link.")
    st.stop()


def is_admin(st) -> bool:
    """On your computer you are always the admin. Online, only after the admin password."""
    if is_demo(st):
        return False
    return not HOSTED or bool(st.session_state.get("admin"))


# ---------------------------------------------------------------------------
# Demo visitors
# ---------------------------------------------------------------------------

def is_demo(st) -> bool:
    return bool(st.session_state.get("demo"))


def start_demo(st) -> None:
    st.session_state["signed_in"] = True
    st.session_state["demo"] = True
    st.session_state["demo_used"] = 0
    st.session_state["teacher"] = f"{DEMO_PREFIX} {1000 + secrets.randbelow(9000)}"


def _usage_today() -> int:
    try:
        d = json.loads(DEMO_USAGE_FILE.read_text())
        return int(d.get("count", 0)) if d.get("date") == dt.date.today().isoformat() else 0
    except (OSError, ValueError):
        return 0


def demo_uses_left(st) -> int:
    """SI uses this demo visitor has left (always a large number for signed-in teachers)."""
    if not is_demo(st):
        return 10 ** 6
    mine = DEMO_USES - int(st.session_state.get("demo_used", 0))
    return max(0, min(mine, DEMO_DAILY_LIMIT - _usage_today()))


def demo_can_use_si(st) -> bool:
    """Call before an SI action. Shows a message and returns False when a demo visitor has no uses left."""
    if demo_uses_left(st) > 0:
        return True
    if int(st.session_state.get("demo_used", 0)) >= DEMO_USES:
        st.warning(f"You have used all {DEMO_USES} SI uses in this demo. Everything that doesn't need the SI "
                   "(predictions, changes, versions and seating) still works.")
    else:
        st.warning("The demo has reached today's limit for SI use. Please try again tomorrow. Everything that "
                   "doesn't need the SI still works.")
    return False


def demo_spend_si(st) -> None:
    """Call after an SI action succeeds."""
    if not is_demo(st):
        return
    st.session_state["demo_used"] = int(st.session_state.get("demo_used", 0)) + 1
    try:
        DEMO_USAGE_FILE.write_text(json.dumps({"date": dt.date.today().isoformat(), "count": _usage_today() + 1}))
    except OSError:
        pass


def cleanup_demo() -> None:
    """Delete demo visitors' files older than DEMO_KEEP_HOURS. Real teachers' files are never touched."""
    cutoff = time.time() - DEMO_KEEP_HOURS * 3600

    def old(p: Path) -> bool:
        try:
            return p.stat().st_mtime < cutoff
        except OSError:
            return False

    approved = Path("assignments_approved")
    if approved.is_dir():
        for js in approved.glob("*.json"):
            try:
                who = str(json.loads(js.read_text()).get("teacher", ""))
            except (OSError, ValueError):
                continue
            if who.startswith(DEMO_PREFIX) and old(js):
                stem = js.name[:-len(".json")]
                for f in [js] + [approved / f"{stem}{ext}" for ext in (".source.txt", ".key.txt", ".notes.txt",
                                                                                ".compare.txt", ".topics.txt")]:
                    f.unlink(missing_ok=True)
    for folder, pattern in ((Path("teacher_profiles"), f"{DEMO_SLUG}*"), (Path("seating_charts"), f"{DEMO_SLUG}*"),
                            (Path("uploads") / "demo", "*")):
        if folder.is_dir():
            for f in folder.glob(pattern):
                if f.is_file() and old(f):
                    f.unlink(missing_ok=True)


def admin_box(st) -> None:
    """Small sidebar box where the project lead unlocks the project tools (online only)."""
    if not HOSTED or not ADMIN_PASSWORD or is_demo(st):
        return
    with st.expander("Project lead", expanded=False):
        if st.session_state.get("admin"):
            st.caption("Project tools are unlocked (tab 7).")
            if st.button("Lock project tools"):
                st.session_state["admin"] = False
                st.rerun()
        else:
            typed = st.text_input("Admin password", type="password", key="admin_typed")
            if st.button("Unlock project tools"):
                if _same(typed, ADMIN_PASSWORD):
                    st.session_state["admin"] = True
                    st.rerun()
                st.error("Not right.")
