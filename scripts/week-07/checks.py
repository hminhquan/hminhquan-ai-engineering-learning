"""Capture status only, never scanner output or tfstate."""

import shutil
import subprocess


def check(*args):
    if not shutil.which(args[0]):
        return "NOT VERIFIED"
    try:
        result = subprocess.run(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=45,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "ERROR"
    return "PASS" if result.returncode == 0 else "FAIL"


def assess():
    tf = [
        check("terraform", "-chdir=infra/terraform/" + root, "validate")
        for root in ("bootstrap", "staging")
    ]
    return {
        "Terraform": next((s for s in tf if s != "PASS"), "PASS"),
        "Secret leakage": check("gitleaks", "git", "--redact=100", "--no-banner"),
    }
