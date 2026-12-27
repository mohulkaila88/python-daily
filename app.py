"""A small personal to-do list, served on this computer only."""

import argparse
import hashlib
import json
import os
import signal
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request

from storage import InvalidTask, StorageError, TaskNotFound, TaskStore

ROOT = Path(__file__).resolve().parent
APP_NAME = "python-daily-todo"


def code_version():
    """Identify the app's files, so an update can be told from a plain restart."""
    digest = hashlib.sha256()
    for path in sorted([*ROOT.glob("*.py"), *(ROOT / "static").iterdir()]):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def stop_soon():
    # Leave time to answer the request before stopping, as Ctrl+C would.
    threading.Timer(0.2, signal.raise_signal, [signal.SIGINT]).start()


def create_app(data_folder, stop=stop_soon):
    app = Flask(__name__, static_folder=str(ROOT / "static"))
    # Refuse requests that reach this computer under another site's name.
    app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost"]
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    store = TaskStore(data_folder)
    version = code_version()

    def body():
        data = request.get_json()
        if not isinstance(data, dict):
            raise InvalidTask("Expected a JSON object.")
        return data

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/api/ping")
    def ping():
        return jsonify(app=APP_NAME, version=version)

    @app.post("/api/stop")
    def stop_app():
        body()  # Requiring JSON keeps other websites from calling this.
        stop()
        return "", 204

    @app.get("/api/tasks")
    def list_tasks():
        return jsonify(store.for_day(request.args.get("date")))

    @app.get("/api/days")
    def list_days():
        return jsonify(store.days_in_month(request.args.get("month")))

    @app.patch("/api/days/<day>")
    def reorder_day(day):
        return jsonify(order=store.reorder(day, body().get("order")))

    @app.post("/api/tasks")
    def add_task():
        data = body()
        task = store.add(data.get("date"), data.get("description_html"), data.get("due_time"))
        return jsonify(task), 201

    @app.patch("/api/tasks/<task_id>")
    def update_task(task_id):
        return jsonify(store.update(task_id, body()))

    @app.delete("/api/tasks/<task_id>")
    def delete_task(task_id):
        store.delete(task_id)
        return "", 204

    @app.post("/api/tasks/<task_id>/restore")
    def restore_task(task_id):
        return jsonify(store.restore(task_id))

    @app.errorhandler(InvalidTask)
    def invalid(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(TaskNotFound)
    def not_found(error):
        return jsonify(error="That task no longer exists."), 404

    @app.errorhandler(StorageError)
    @app.errorhandler(OSError)
    def storage_failed(error):
        app.logger.error("%s", error)
        return jsonify(error=str(error)), 500

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
        )
        return response

    return app


def running_version(url):
    """Return the version already running at url, or None if there is none."""
    try:
        with urllib.request.urlopen(url + "/api/ping", timeout=1) as response:
            answer = json.load(response)
            return answer.get("version", "") if answer.get("app") == APP_NAME else None
    except (OSError, ValueError, AttributeError):
        return None


def stop_running(url):
    """Stop the copy running at url. Return whether it stopped."""
    stop = urllib.request.Request(
        url + "/api/stop", data=b"{}", headers={"Content-Type": "application/json"}
    )
    try:
        urllib.request.urlopen(stop, timeout=2).close()
    except urllib.error.HTTPError:
        return False  # The first versions cannot be stopped this way.
    except OSError:
        pass
    for _ in range(50):
        if running_version(url) is None:
            return True
        time.sleep(0.1)
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5050)
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}"

    running = running_version(url)
    if running == code_version():
        print(f"The to-do list is already running at {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return
    if running is not None:
        print("Replacing the older version that is still running...")
        if not stop_running(url):
            raise SystemExit(
                "An older version is still running in another terminal window. "
                "Press Ctrl+C there, then run this again."
            )

    app = create_app(os.environ.get("TODO_DATA_DIR") or ROOT / "data")
    if not args.no_browser:
        threading.Timer(1, webbrowser.open, [url]).start()
    print(f"To-do list: {url}  (press Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
