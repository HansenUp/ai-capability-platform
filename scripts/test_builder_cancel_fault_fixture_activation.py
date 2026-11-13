"""Fault injection must require explicit local managed fixture activation."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("launcher,flag,expected", [
    ("node", "invalid", "invalid Builder cancel fault fixture flag"),
    ("node", "1", "requires explicit managed conversation profile"),
    ("python", "invalid", "Invalid private cancel fault fixture flag"),
    ("python", "1", "requires explicit managed conversation serve profile"),
])
def test_fault_cannot_activate_without_explicit_managed_profile(launcher, flag, expected, tmp_path):
    env = {"PATH": os.environ["PATH"], "R2_BUILDER_CANCEL_FAULT": flag,
           "R2_GOVERNED_REPLAY_INFO": str(tmp_path / "must-not-exist.json")}
    command = (["node", "scripts/start_r2_governed_replay_fixture.mjs"] if launcher == "node" else
               [sys.executable, "scripts/verify_s12_workbench.py"])
    result = subprocess.run(  # noqa: S603 - fixed local fixture commands and enumerated test flags only.
        command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=10, check=False)
    assert result.returncode != 0
    assert expected in result.stderr
    assert not (tmp_path / "must-not-exist.json").exists()
