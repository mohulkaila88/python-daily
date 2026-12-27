import csv
import os

import pytest

import storage
from storage import InvalidTask, StorageError, TaskNotFound, TaskStore

DAY = "2026-12-27"


@pytest.fixture
def store(tmp_path):
    return TaskStore(tmp_path / "data")


def rows(store):
    with store.path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def test_tasks_from_all_days_share_one_file(store):
    store.add(DAY, "<p>One</p>")
    store.add("2026-12-28", "<p>Two</p>", "17:00")
    assert [r["date"] for r in rows(store)] == [DAY, "2026-12-28"]
    assert [t["description"] for t in store.for_day("2026-12-28")] == ["Two"]
    assert store.days_in_month("2026-12") == [DAY, "2026-12-28"]
    assert store.days_in_month("2026-11") == []


@pytest.mark.parametrize("text", ["a, b", 'say "hi"', "Café 🎉", "it's; fine"])
def test_awkward_text_survives_a_restart(store, text):
    store.add(DAY, f"<p>{text}</p><p>second line</p>")
    task = TaskStore(store.folder).for_day(DAY)[0]
    assert task["description"] == f"{text}\nsecond line"


def test_formatting_is_kept_and_unsafe_html_removed(store):
    task = store.add(
        DAY,
        '<p onclick="x()"><strong>Bold</strong><script>alert(1)</script>'
        '<a href="javascript:alert(1)">bad</a> <a href="https://example.com">good</a></p>',
    )
    html = task["description_html"]
    assert "<strong>Bold</strong>" in html
    assert 'href="https://example.com"' in html
    assert "script" not in html and "onclick" not in html


def test_update_and_untick(store):
    task = store.add(DAY, "<p>Old</p>", "09:00")
    store.update(task["id"], {"completed": True, "description_html": "<p>New</p>", "due_time": ""})
    saved = store.for_day(DAY)[0]
    assert (saved["completed"], saved["description"], saved["due_time"]) == (True, "New", "")
    store.update(task["id"], {"completed": False})
    assert store.for_day(DAY)[0]["completed"] is False


def test_bad_values_change_nothing(store):
    task = store.add(DAY, "<p>Keep</p>")
    before = store.path.read_bytes()
    for changes in (
        {"description_html": "<p> </p>"},
        {"due_time": "25:00"},
        {"completed": "false"},
        {"id": "x"},
    ):
        with pytest.raises(InvalidTask):
            store.update(task["id"], changes)
    with pytest.raises(InvalidTask):
        store.add("yesterday", "<p>x</p>")
    with pytest.raises(TaskNotFound):
        store.update("missing", {"completed": True})
    assert store.path.read_bytes() == before


def test_delete_then_restore_keeps_position(store):
    ids = [store.add(DAY, f"<p>{n}</p>")["id"] for n in range(3)][::-1]
    store.delete(ids[1])
    assert [t["id"] for t in store.for_day(DAY)] == [ids[0], ids[2]]
    store.restore(ids[1])
    assert [t["id"] for t in store.for_day(DAY)] == ids
    with pytest.raises(TaskNotFound):
        store.restore(ids[1])


def test_new_tasks_go_on_top_of_their_day(store):
    for day, name in ((DAY, "workout"), ("2026-12-28", "other"), (DAY, "python")):
        store.add(day, f"<p>{name}</p>")
    assert [t["description"] for t in store.for_day(DAY)] == ["python", "workout"]


def test_reorder_only_touches_its_day(store):
    other = store.add("2026-12-28", "<p>other</p>")["id"]
    c, b, a = (store.add(DAY, f"<p>{n}</p>")["id"] for n in "cba")
    store.reorder(DAY, [c, a, "gone", other, b])
    assert [t["id"] for t in store.for_day(DAY)] == [c, a, b]
    assert [t["id"] for t in store.for_day("2026-12-28")] == [other]
    late = store.add(DAY, "<p>late</p>")["id"]
    store.reorder(DAY, [b, a, c])
    assert [t["id"] for t in store.for_day(DAY)] == [late, b, a, c]
    with pytest.raises(InvalidTask):
        store.reorder(DAY, None)


def test_restore_after_another_task_was_added(store):
    c, b, a = (store.add(DAY, f"<p>{n}</p>")["id"] for n in "cba")
    store.delete(b)
    new = store.add(DAY, "<p>new</p>")["id"]
    store.restore(b)
    assert [t["id"] for t in store.for_day(DAY)] == [new, a, b, c]


def test_failed_save_leaves_the_old_file(store, monkeypatch):
    store.add(DAY, "<p>Safe</p>")
    before = store.path.read_bytes()

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError):
        store.add(DAY, "<p>Lost</p>")
    assert store.path.read_bytes() == before


def test_one_backup_a_day_and_old_ones_removed(store, monkeypatch):
    monkeypatch.setattr(storage, "BACKUPS_TO_KEEP", 2)
    store.add(DAY, "<p>First</p>")
    first = store.path.read_bytes()
    store.backups.mkdir()
    for day in ("2020-01-01", "2020-01-02"):
        (store.backups / f"tasks-{day}.csv").write_text("old")
    store.add(DAY, "<p>Second</p>")
    store.add(DAY, "<p>Third</p>")
    backups = sorted(store.backups.iterdir())
    assert len(backups) == 2
    assert backups[0].name == "tasks-2020-01-02.csv"
    assert backups[1].read_bytes() == first


def test_file_saved_by_a_spreadsheet_still_loads(store):
    store.add(DAY, "<p>Task</p>", "17:00")
    text = store.path.read_text(encoding="utf-8-sig")
    text = text.replace(f",{DAY},false", ",12/27/26,TRUE").replace("17:00", "5:00 PM")
    store.path.write_text(text, encoding="utf-8")
    task = store.for_day(DAY)[0]
    assert task["completed"] is True and task["due_time"] == "17:00"


def test_formula_like_text_is_quoted_for_spreadsheets(store):
    store.add(DAY, "<p>=1+1</p>")
    assert rows(store)[0]["description"] == "'=1+1"
    assert store.for_day(DAY)[0]["description_html"] == "<p>=1+1</p>"


def test_damaged_file_is_reported_not_overwritten(store):
    store.folder.mkdir()
    store.path.write_text("not,a,task,file\n1,2,3,4\n")
    with pytest.raises(StorageError):
        store.add(DAY, "<p>x</p>")
    assert store.path.read_text().startswith("not,a")
