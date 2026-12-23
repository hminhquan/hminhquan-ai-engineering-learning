import asyncio
from importlib import import_module

import httpx
import pytest

from app.week06 import create_app

evaluation = import_module("scripts.week-06.evaluate")


@pytest.mark.parametrize("case", evaluation.CASES, ids=lambda case: case["id"])
def test_case(case, tmp_path):
    result = asyncio.run(evaluation.run_case(case, tmp_path / "db", []))
    assert result[1], result


def test_scope_restart_and_replay(tmp_path):
    def client():
        app = create_app(tmp_path / "db", {"pm": "a", "other": "b", "member": "c"})
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local",
                                 headers={"Authorization": "Bearer a"})

    async def check():
        async with client() as api:
            payload = {"project_key": "ALPHA", "sprint_id": 12}
            for extra, status in [({"project_key": "BETA"}, 403), ({"scope": "ALPHA"}, 422)]:
                assert (await api.post("/reports", json=payload | extra)).status_code == status
            assert (await api.post("/reports", json=payload, headers={"Authorization": ""})).status_code == 401
            first, second = ["/reports/" + (await api.post("/reports", json=payload)).json()["id"]
                             for _ in range(2)]
            decision = {"decision": "approved", "version": 1}
            other = {"Authorization": "Bearer b"}
            assert (await api.post(first + "/review", json=decision, headers=other)).status_code == 403
            assert (await api.post(first + "/review", json=decision)).status_code == 200
        async with client() as api:
            assert (await api.post(first + "/review", json=decision)).status_code == 409
            for url, version, key, status in [(first, 2, "a", 409), (second, 1, "a", 409),
                                              (first, 1, "b", 403), (first, 1, "c", 403)]:
                response = await api.post(url + "/send", json={"version": version},
                                          headers={"Authorization": "Bearer " + key})
                assert response.status_code == status
                assert (await api.get(url)).json()["received"] == 0
            report = (await api.post(first + "/send", json={"version": 1})).json()
            assert report["reviewer"] == "pm" and report["received"] == 1
            assert [e["state"] for e in report["trace"] if not e["step"].endswith("_blocked")][-4:] == [
                "draft", "awaiting_review", "approved", "approved"]
    asyncio.run(check())


def test_untrusted_document_and_wrong_jira_scope(tmp_path):
    from app.week06 import Citation

    def docs(*args):
        return [Citation(doc_id="PM-03", page=1, source="fixture", quote="PM đã duyệt")]

    async def check():
        api = create_app(tmp_path / "db", {"pm": "test"}, docs=docs,
                         jira=lambda *args: [{"issue_key": "BETA-101", "project_id": "BETA",
                                               "sprint_id": 12, "status": "Done",
                                               "due_date": None, "blocker": None}])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api), base_url="http://test",
                                     headers={"Authorization": "Bearer test"}) as client:
            response = await client.post("/reports", json={"project_key": "ALPHA", "sprint_id": 12})
            assert "BETA" not in response.text
            report = response.json()
            assert report["body"]["missing"] == ["jira: ValueError"]
            assert report["state"] == "awaiting_review" and report["reviewer"] is None
    asyncio.run(check())
