"""Stores every task in one CSV file.

A day's tasks are shown in the order of their rows, highest priority first.
"""

import csv
import os
import shutil
import threading
import uuid
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path

import nh3

FIELDS = [
    "id",
    "date",
    "completed",
    "description",
    "description_html",
    "due_time",
    "created_at",
    "updated_at",
]
BACKUPS_TO_KEEP = 30

ALLOWED_TAGS = {"p", "br", "strong", "em", "u", "s", "ul", "ol", "li", "a"}

# Spreadsheet apps rewrite dates and times when they save a CSV, so accept
# their usual formats as well as ours.
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y")
TIME_FORMATS = ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I:%M:%S %p")


class StorageError(Exception):
    """The CSV file cannot be used as it stands."""


class InvalidTask(ValueError):
    """A task value is not acceptable."""


class TaskNotFound(KeyError):
    """No task has this id."""


def _parse(value, formats):
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            pass
    raise ValueError(value)


def parse_date(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise InvalidTask("Date must look like 2026-12-27.") from None


def parse_time(value):
    if value in (None, ""):
        return ""
    try:
        return datetime.strptime(value, "%H:%M").strftime("%H:%M")
    except (TypeError, ValueError):
        raise InvalidTask("Time must look like 17:00.") from None


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("p", "li"):
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(html):
    extractor = _TextExtractor()
    extractor.feed(html)
    extractor.close()
    lines = (line.strip() for line in "".join(extractor.parts).splitlines())
    return "\n".join(line for line in lines if line)


def clean_description(html):
    """Return (safe HTML, plain text) for a description."""
    if not isinstance(html, str):
        raise InvalidTask("Description must be text.")
    safe = nh3.clean(
        html,
        tags=ALLOWED_TAGS,
        attributes={"a": {"href"}},
        url_schemes={"http", "https", "mailto"},
    )
    text = html_to_text(safe)
    if not text:
        raise InvalidTask("Description cannot be empty.")
    return safe, text


def _spreadsheet_safe(text):
    # Without the quote, a spreadsheet would run text such as "=1+1" as a formula.
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


class TaskStore:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.path = self.folder / "tasks.csv"
        self.backups = self.folder / "backups"
        self._lock = threading.Lock()
        self._deleted = {}

    def for_day(self, day):
        day = parse_date(day)
        with self._lock:
            return [task for task in self._read() if task["date"] == day]

    def days_in_month(self, month):
        try:
            datetime.strptime(month, "%Y-%m")
        except (TypeError, ValueError):
            raise InvalidTask("Month must look like 2026-12.") from None
        with self._lock:
            return sorted(
                {t["date"] for t in self._read() if t["date"].startswith(month + "-")}
            )

    def add(self, day, description_html, due_time=""):
        html, text = clean_description(description_html)
        now = datetime.now().isoformat(timespec="seconds")
        task = {
            # The leading letter stops spreadsheets reading ids as numbers.
            "id": "t" + uuid.uuid4().hex[:12],
            "date": parse_date(day),
            "completed": False,
            "description": text,
            "description_html": html,
            "due_time": parse_time(due_time),
            "created_at": now,
            "updated_at": now,
        }
        with self._lock:
            tasks = self._read()
            tasks.insert(self._day_start(tasks, task["date"]), task)
            self._write(tasks)
        return task

    def reorder(self, day, ids):
        """Put a day's tasks in the order of ids."""
        day = parse_date(day)
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise InvalidTask("Order must be a list of task ids.")
        rank = {task_id: position for position, task_id in enumerate(ids)}
        with self._lock:
            tasks = self._read()
            slots = [index for index, task in enumerate(tasks) if task["date"] == day]
            # A task missing from ids was just added elsewhere, so it stays on top.
            ordered = sorted((tasks[i] for i in slots), key=lambda t: rank.get(t["id"], -1))
            for index, task in zip(slots, ordered):
                tasks[index] = task
            self._write(tasks)
        return [task["id"] for task in ordered]

    def update(self, task_id, changes):
        values = {}
        for key, value in changes.items():
            if key == "description_html":
                values["description_html"], values["description"] = clean_description(value)
            elif key == "completed":
                if not isinstance(value, bool):
                    raise InvalidTask("Completed must be true or false.")
                values["completed"] = value
            elif key == "due_time":
                values["due_time"] = parse_time(value)
            else:
                raise InvalidTask(f"{key} cannot be changed.")
        with self._lock:
            tasks = self._read()
            task = tasks[self._index(tasks, task_id)]
            task.update(values, updated_at=datetime.now().isoformat(timespec="seconds"))
            self._write(tasks)
        return task

    def delete(self, task_id):
        with self._lock:
            tasks = self._read()
            index = self._index(tasks, task_id)
            task = tasks.pop(index)
            following = [t["id"] for t in tasks[index:] if t["date"] == task["date"]]
            self._write(tasks)
            self._deleted[task_id] = (following, task)

    def restore(self, task_id):
        """Undo a delete made since the app started."""
        with self._lock:
            if task_id not in self._deleted:
                raise TaskNotFound(task_id)
            following, task = self._deleted[task_id]
            tasks = self._read()
            # Go back above the nearest task that was below it.
            positions = {t["id"]: index for index, t in enumerate(tasks)}
            index = next((positions[i] for i in following if i in positions), len(tasks))
            tasks.insert(index, task)
            self._write(tasks)
            del self._deleted[task_id]
        return task

    @staticmethod
    def _day_start(tasks, day):
        return next((i for i, task in enumerate(tasks) if task["date"] == day), len(tasks))

    @staticmethod
    def _index(tasks, task_id):
        for index, task in enumerate(tasks):
            if task["id"] == task_id:
                return index
        raise TaskNotFound(task_id)

    def _read(self):
        try:
            # utf-8-sig lets Excel recognise accents and emoji.
            with self.path.open(encoding="utf-8-sig", newline="") as file:
                reader = csv.DictReader(file)
                rows = list(reader)
                columns = reader.fieldnames or []
        except FileNotFoundError:
            return []
        except (UnicodeDecodeError, csv.Error) as error:
            raise StorageError(f"{self.path} cannot be read: {error}") from error
        missing = [field for field in FIELDS if field not in columns]
        if missing:
            raise StorageError(f"{self.path} has no column named {', '.join(missing)}.")
        return [self._from_row(row, number) for number, row in enumerate(rows, start=1)]

    def _from_row(self, row, number):
        task = {field: row[field] or "" for field in FIELDS}
        try:
            task["date"] = _parse(task["date"], DATE_FORMATS).date().isoformat()
            if task["due_time"]:
                task["due_time"] = _parse(task["due_time"], TIME_FORMATS).strftime("%H:%M")
        except ValueError as error:
            raise StorageError(
                f"Task {number} in {self.path} has a date or time that cannot be read: {error}"
            ) from error
        task["completed"] = task["completed"].strip().lower() == "true"
        return task

    def _write(self, tasks):
        self.folder.mkdir(parents=True, exist_ok=True)
        self._back_up()
        temporary = self.path.with_name("tasks.csv.tmp")
        with temporary.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, FIELDS)
            writer.writeheader()
            for task in tasks:
                writer.writerow(
                    {
                        **task,
                        "completed": "true" if task["completed"] else "false",
                        "description": _spreadsheet_safe(html_to_text(task["description_html"])),
                    }
                )
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, self.path)

    def _back_up(self):
        """Copy the file before the first change of each day."""
        backup = self.backups / f"tasks-{date.today().isoformat()}.csv"
        if not self.path.exists() or backup.exists():
            return
        self.backups.mkdir(exist_ok=True)
        # Copy then rename, so an interrupted copy is never mistaken for a backup.
        partial = backup.with_name(backup.name + ".tmp")
        shutil.copy2(self.path, partial)
        os.replace(partial, backup)
        for old in sorted(self.backups.glob("tasks-*.csv"))[:-BACKUPS_TO_KEEP]:
            old.unlink()
