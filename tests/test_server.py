import json
import threading
import time
import urllib.error
import urllib.request

import pytest

from reel_creator.web import server as web


@pytest.fixture
def client():
    httpd = web.make_server(0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port, token = web.Handler.port, web.Handler.token

    def call(method, path, body=None, token_value=token, host=None, raw=False):
        data, headers = None, {}
        if token_value:
            headers["X-Token"] = token_value
        if host:
            headers["Host"] = host
        if isinstance(body, bytes):
            data = body
        elif body is not None:
            data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                payload = response.read()
                return response.status, payload if raw else json.loads(payload)
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            return exc.code, payload if raw else json.loads(payload or b"{}")

    def wait(job_id):
        for _ in range(600):
            status, job = call("GET", f"/api/jobs/{job_id}")
            if job["status"] != "running":
                return job
            time.sleep(0.1)
        raise AssertionError("job did not finish")

    call.wait = wait
    call.token = token
    yield call
    httpd.shutdown()
    httpd.server_close()


def test_api_needs_token_and_local_host(client):
    assert client("GET", "/api/state")[0] == 200
    assert client("GET", "/api/state", token_value="")[0] == 403
    assert client("GET", "/api/state", token_value="falsch")[0] == 403
    assert client("GET", "/api/state", host="evil.example:80")[0] == 403, "blocks DNS rebinding"
    assert client("POST", "/api/config", {"provider": "demo"}, token_value="")[0] == 403


def test_page_carries_token_and_csp(client):
    status, page = client("GET", "/", raw=True)
    assert status == 200 and client.token.encode() in page and b"__TOKEN__" not in page
    assert client("GET", "/static/app.js", raw=True)[0] == 200
    assert client("GET", "/static/../server.py", raw=True)[0] == 404
    assert client("GET", "/static/%2e%2e/server.py", raw=True)[0] == 404


def test_full_flow_over_http(client, media):
    status, started = client("POST", "/api/research", {"topic": "Latte Art", "provider": "demo", "limit": 40})
    assert status == 200
    job = client.wait(started["job"])
    assert job["status"] == "done", job
    ref = job["result"]["report"]
    status, data = client("GET", f"/api/reports/{ref}")
    assert data["report"]["post_count"] == 40 and "posts" not in data["report"] and data["ideas"] == []

    job = client.wait(client("POST", f"/api/reports/{ref}/ideas", {"count": 3})[1]["job"])
    assert job["status"] == "done", job
    ideas = client("GET", f"/api/reports/{ref}")[1]["ideas"]
    assert len(ideas) == 3

    status, project = client("POST", "/api/projects", {"report": ref, "idea": ideas[0]["id"]})
    assert status == 200 and project["filled"] == 0
    slug = project["slug"]

    clip = (media / "silent.mp4").read_bytes()
    status, project = client("PUT", f"/api/projects/{slug}/shots/1/clip?name=Mein%20Clip.MP4", clip)
    assert status == 200 and project["shots"][0]["kind"] == "video" and project["filled"] == 1
    assert project["shots"][0]["clip"] == "clips/01_mein-clip.mp4"
    assert client("GET", f"/api/projects/{slug}/thumb/1?t={client.token}", token_value="", raw=True)[1][:2] == b"\xff\xd8"

    # reorder: the clip follows its shot
    shots = project["shots"]
    shots[0]["on_screen_text"] = "Neu"
    status, project = client("PUT", f"/api/projects/{slug}", {"shots": [shots[1], shots[0]] + shots[2:]})
    assert project["shots"][1]["clip"] == "clips/01_mein-clip.mp4" and project["shots"][1]["on_screen_text"] == "Neu"
    assert project["shots"][0]["kind"] == "placeholder"

    status, result = client("POST", f"/api/projects/{slug}/kdenlive", {"open": False})
    assert status == 200 and result["kdenlive_files"]

    job = client.wait(client("POST", f"/api/projects/{slug}/export", {"draft": True})[1]["job"])
    assert job["status"] == "done", job
    status, video = client("GET", f"/api/projects/{slug}/file/{job['result']['file']}", raw=True)
    assert status == 200 and video[4:8] == b"ftyp"


def test_uploads_and_paths_are_confined(client, media, tmp_path):
    job = client.wait(client("POST", "/api/research", {"topic": "Tee", "provider": "demo"})[1]["job"])
    ref = job["result"]["report"]
    client.wait(client("POST", f"/api/reports/{ref}/ideas", {"count": 1})[1]["job"])
    idea = client("GET", f"/api/reports/{ref}")[1]["ideas"][0]
    slug = client("POST", "/api/projects", {"report": ref, "idea": idea["id"]})[1]["slug"]

    assert client("PUT", f"/api/projects/{slug}/shots/1/clip?name=..%2F..%2Fevil.sh", b"#!/bin/sh")[0] == 400
    assert client("PUT", f"/api/projects/{slug}/shots/1/clip?name=fake.mp4", b"kein video")[0] == 400
    assert client("PUT", f"/api/projects/{slug}/shots/99/clip?name=a.mp4", b"x")[0] == 400
    for path in ("project.json", "../../../etc/passwd", "clips/../project.json", "export/../../x.mp4"):
        assert client("GET", f"/api/projects/{slug}/file/{path}", raw=True)[0] == 404, path
    assert client("GET", "/api/projects/..", raw=True)[0] == 404
    outside = tmp_path / "fremd.json"
    outside.write_text(json.dumps({"ideas": [idea], "report": ref}))
    for value in (str(outside), str(outside)[:-5], "../" + ref, ".."):
        assert client("POST", "/api/projects", {"report": value, "idea": idea["id"]})[0] == 404, value
    assert client("GET", "/api/reports/..")[0] == 404
    assert client("GET", "/api/projects/.cache", raw=True)[0] == 404

    secret = tmp_path / "geheim.json"
    secret.write_text("[]")
    status, body = client("POST", "/api/research", {"topic": "x", "input": str(secret)})
    assert status == 400 and "Importdatei" in body["error"]


def test_config_never_returns_secrets(client):
    status, state = client("POST", "/api/config", {"apify_token": "apify_api_SECRET", "unbekannt": "x"})
    text = json.dumps(state)
    assert status == 200 and "SECRET" not in text and state["config"]["apify_token_set"] is True
    assert "unbekannt" not in text
