"""Image-only staging release. Uses AWS CLI v2 and the Python standard library."""

import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen
from uuid import UUID

APP = "ai-mvp-application-staging"
DATA = "ai-mvp-data-access-staging"
URL = "https://7286qfycg3.execute-api.ap-southeast-1.amazonaws.com"
REPO = "126514371334.dkr.ecr.ap-southeast-1.amazonaws.com/ai-mvp-staging@"


def aws(*args):
    raw = subprocess.check_output(["aws", *args, "--output", "json", "--no-cli-pager"])
    return json.loads(raw) if raw.strip() else None


def check_image(image):
    if not re.fullmatch(re.escape(REPO) + r"sha256:[0-9a-f]{64}", image):
        raise ValueError("Expected a staging repository digest")


def snapshot(name):
    info = aws("lambda", "get-function", "--function-name", name)
    cfg = info["Configuration"]
    if cfg["State"] != "Active" or cfg["LastUpdateStatus"] != "Successful":
        raise RuntimeError(f"{name} is not ready")
    image = info["Code"]["ResolvedImageUri"]
    check_image(image)
    return image, cfg["RevisionId"]


def update(name, image, revision):
    aws(
        "lambda",
        "update-function-code",
        "--function-name",
        name,
        "--image-uri",
        image,
        "--revision-id",
        revision,
        "--query",
        "RevisionId",
    )


def wait(name, image):
    aws("lambda", "wait", "function-updated-v2", "--function-name", name)
    if snapshot(name)[0] != image:
        raise RuntimeError(f"Unexpected image on {name}")


def verify():
    with urlopen(URL + "/health", timeout=30) as res:
        if res.status != 200 or json.load(res).get("ok") is not True:
            raise RuntimeError("Health check failed")
    try:
        with urlopen(URL + "/ready", timeout=30):
            raise RuntimeError("Anonymous readiness was accepted")
    except HTTPError as exc:
        if exc.code != 401:
            raise
    since = str(int((time.time() - 120) * 1000))
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / "probe.json"
        meta = aws(
            "lambda",
            "invoke",
            "--function-name",
            APP,
            "--cli-binary-format",
            "raw-in-base64-out",
            "--payload",
            '{"staging_probe":"ready"}',
            str(output),
        )
        if meta.get("FunctionError") or meta["StatusCode"] != 200:
            raise RuntimeError("Staging probe invocation failed")
        result = json.loads(output.read_text())
        if result.get("ok") is not True:
            raise RuntimeError("Staging database probe failed")
        trace = str(UUID(result["trace"]))
    for name in (APP, DATA):
        for _ in range(12):
            found = aws(
                "logs",
                "filter-log-events",
                "--log-group-name",
                "/aws/lambda/" + name,
                "--filter-pattern",
                f'"{trace}"',
                "--start-time",
                since,
                "--query",
                "length(events)",
            )
            if found:
                break
            time.sleep(5)
        else:
            raise RuntimeError(f"Missing trace on {name}")
    return trace


def deploy(image):
    check_image(image)
    before = {name: snapshot(name) for name in (DATA, APP)}
    changed = []
    for name, (old, _) in before.items():
        print(f"{name} previous image {old}", flush=True)
    try:
        for name, (old, revision) in before.items():
            if old != image:
                update(name, image, revision)
                changed.append(name)
                wait(name, image)
        return verify()
    except Exception:
        for name in reversed(changed):
            try:
                current, revision = snapshot(name)
                if current == image:
                    old = before[name][0]
                    update(name, old, revision)
                    wait(name, old)
                    print(f"Restored {name}")
                elif current != before[name][0]:
                    print(f"::error::Concurrent change on {name}. Review manually.")
            except Exception:  # noqa: BLE001 - continue restoring the other function
                print(f"::error::Check {name} and restore manually if needed.")
        raise


if __name__ == "__main__":
    image = os.environ["RELEASE_IMAGE"]
    trace = deploy(image)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
        print(
            f"Verified {os.environ['SHA']} at {URL}/health\n\nImage {image}\n\nTrace {trace}",
            file=out,
        )
