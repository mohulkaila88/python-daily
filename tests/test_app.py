import pytest

from app import create_app

DAY = "2026-12-27"


@pytest.fixture
def client(tmp_path):
    return create_app(tmp_path).test_client()


def test_full_life_of_a_task(client):
    created = client.post(
        "/api/tasks", json={"date": DAY, "description_html": "<p>Hi</p>", "due_time": "17:00"}
    )
    assert created.status_code == 201
    url = f"/api/tasks/{created.json['id']}"
    assert client.patch(url, json={"completed": True}).json["completed"] is True
    assert client.get("/api/days?month=2026-12").json == [DAY]
    assert client.delete(url).status_code == 204
    assert client.get(f"/api/tasks?date={DAY}").json == []
    assert client.post(url + "/restore").json["completed"] is True
    assert len(client.get(f"/api/tasks?date={DAY}").json) == 1


def test_reorder(client):
    ids = [
        client.post("/api/tasks", json={"date": DAY, "description_html": f"<p>{n}</p>"}).json["id"]
        for n in range(2)
    ]
    assert client.patch(f"/api/days/{DAY}", json={"order": ids}).json == {"order": ids}
    assert [t["id"] for t in client.get(f"/api/tasks?date={DAY}").json] == ids


def test_errors_are_explained(client):
    assert client.get("/api/tasks").status_code == 400
    assert client.get("/api/days?month=soon").status_code == 400
    assert client.post("/api/tasks", json=[]).status_code == 400
    response = client.patch("/api/tasks/none", json={"completed": True})
    assert response.status_code == 404 and response.json["error"]


def test_other_websites_cannot_write(client):
    form = client.post("/api/tasks", data='{"date":"2026-12-27"}', content_type="text/plain")
    assert form.status_code == 415
    assert client.get("/api/ping", headers={"Host": "evil.example"}).status_code == 400


def test_stop_needs_json(tmp_path):
    stopped = []
    client = create_app(tmp_path, stop=lambda: stopped.append(True)).test_client()
    assert client.post("/api/stop", data="{}", content_type="text/plain").status_code == 415
    assert not stopped
    assert client.post("/api/stop", json={}).status_code == 204
    assert stopped


def test_browser_checks_for_new_files(client):
    for path in ("/", "/static/app.js", "/static/style.css"):
        assert "no-cache" in client.get(path).headers["Cache-Control"]


def test_page_loads(client):
    assert b"<title>" in client.get("/").data
