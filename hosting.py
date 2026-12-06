"""
hosting.py — settings for running MIRROR online (Render) for a team of teachers.

On your own computer nothing here is switched on: the app works exactly as before.
Online, these are set in Render (Environment tab), never in a file on GitHub:

  APP_PASSWORD      the team password every teacher types once per visit
  ADMIN_PASSWORD    your password for the project tools (tab 7, the validation report)
  GEMINI_API_KEY    the school's Gemini key (teachers never see it)
  MIRROR_DATA_DIR   where saved work lives; render.yaml points this at the storage disk

Everything the app saves (lesson banks, teacher preferences, logs, NAEP ratings, uploads)
goes in MIRROR_DATA_DIR, so it survives restarts and new versions of the code.
"""

from __future__ import annotations

import hmac
import os
import shutil
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent
DATA_DIR = os.environ.get("MIRROR_DATA_DIR", "").strip()
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
HOSTED = bool(APP_PASSWORD or DATA_DIR or os.environ.get("RENDER"))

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
    """Online: stop here until the team password is typed. On your computer: do nothing."""
    if not APP_PASSWORD or st.session_state.get("signed_in"):
        return
    st.markdown("## MIRROR")
    st.markdown("Classroom digital twin — sign in with the team password.")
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
    return not HOSTED or bool(st.session_state.get("admin"))


def admin_box(st) -> None:
    """Small sidebar box where the project lead unlocks the project tools (online only)."""
    if not HOSTED or not ADMIN_PASSWORD:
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
