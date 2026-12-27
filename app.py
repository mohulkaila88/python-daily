"""A small personal to-do list, served on this computer only."""

import argparse
import json
import os
import threading
import urllib.request
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request

from storage import InvalidTask, StorageError, TaskNotFound, TaskStore

ROOT = Path(__file__).resolve().parent
APP_NAME = "python-daily-todo"


def create_app(data_folder):
    app = Flask(__name__, static_folder=str(ROOT / "static"))
    # Refuse requests that reach this computer under another site's name.
    app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost"]
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    store = TaskStore(data_folder)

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
        return jsonify(app=APP_NAME)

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


def already_running(url):
    try:
        with urllib.request.urlopen(url + "/api/ping", timeout=1) as response:
            return json.load(response).get("app") == APP_NAME
    except (OSError, ValueError, AttributeError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5050)
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}"

    if already_running(url):
        print(f"The to-do list is already running at {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return

    app = create_app(os.environ.get("TODO_DATA_DIR") or ROOT / "data")
    if not args.no_browser:
        threading.Timer(1, webbrowser.open, [url]).start()
    print(f"To-do list: {url}  (press Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
