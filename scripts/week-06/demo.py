"""Local HTTP walkthrough. Only the explicit --approve flag triggers review."""
import argparse
import os

import httpx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--approve", action="store_true")
    parser.add_argument("--show", help="Read a report ID without changing it")
    args = parser.parse_args()
    with httpx.Client(base_url="http://127.0.0.1:8060", trust_env=False,
                      headers={"Authorization": "Bearer " + os.environ["W06_PM"]}) as api:
        if args.show:
            print(api.get("/reports/" + args.show).raise_for_status().json())
            return
        report = api.post("/reports", json={"project_key": "ALPHA", "sprint_id": 12}).raise_for_status().json()
        url = "/reports/" + report["id"]
        print(report["run"], url, report["body"])
        version = {"version": report["version"]}
        if args.approve:
            api.post(url + "/review", json=version | {"decision": "approved"}).raise_for_status()
        for _ in range(2 if args.approve else 1):
            result = api.post(url + "/send", json=version)
            saved = api.get(url).raise_for_status().json()
            print(result.status_code, saved["state"], saved["received"])
            assert (result.status_code, saved["received"]) == ((200, 1) if args.approve else (409, 0))


if __name__ == "__main__":
    main()
