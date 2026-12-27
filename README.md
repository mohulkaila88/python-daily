# python-daily

A quiet to-do list for each day, running only on your own computer.

![The app showing today's tasks and the calendar](docs/screenshot.png)

## Start it

You need Python 3.9 or newer.

- **Mac:** double-click `start.command`, or run `./start.command` in a terminal.
- **Windows:** run `py -m pip install -r requirements.txt` once, then `py app.py`.

The app opens at <http://127.0.0.1:5050>. The first start needs an internet connection to install two packages. Press Ctrl+C in the terminal window to stop it. Use `--port 5055` if another program is using the port.

## Use it

- Type next to **+** and press Enter to add a task to the top of the list. Shift+Enter starts a new line.
- Drag the dots to the left of a task to reorder the list, or focus them and press the up and down arrow keys.
- Click any task to edit it. Changes save by themselves.
- Select text for the formatting toolbar, or use Cmd/Ctrl+B, I and U. Start a line with `- ` or `1. ` for a list. Inside a list in a new task, Cmd/Ctrl+Enter adds the task.
- Cmd/Ctrl+click opens a link.
- Hover over a task to add or remove a time, or to delete it.
- Click a date in the calendar to see that day. Dots mark days with tasks.

## Your data

Every task is a row in `data/tasks.csv`, in the order shown in the app. Before the first change each day, the app copies the file to `data/backups`, and it keeps the latest 30 copies. Git ignores the `data` folder, so your tasks are not uploaded with the code.

You can open the CSV in a spreadsheet. The app shows the `description_html` column. `description` is a plain-text copy that is rewritten on every save, so edit task text in the app.

To keep the data somewhere else, set `TODO_DATA_DIR` to a folder before starting.

## Update it

Download the new version and copy your `data` folder from the old `python-daily` folder into the new one before starting. If you use Git, `git pull` is enough. Starting the new version replaces an older one that is still running, and open pages refresh themselves.

## Develop it

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

| File | Purpose |
| --- | --- |
| `app.py` | Web server and start command |
| `storage.py` | Reads and writes the CSV file |
| `static/` | The page |
| `editor/` | Source of `static/editor.js`, the bundled [Tiptap](https://tiptap.dev) editor |

Node.js is only needed to rebuild the editor: `cd editor && npm install && npm run build`.
