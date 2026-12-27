import { createEditor } from './editor.js'

const SAVE_DELAY = 500
const RETRY_DELAY = 4000
const UNDO_TIME = 7000

const $ = (id) => document.getElementById(id)

// ---- Dates, always as local YYYY-MM-DD strings ----

const pad = (n) => String(n).padStart(2, '0')
const toKey = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
const fromKey = (key) => {
  const [year, month, day] = key.split('-').map(Number)
  return new Date(year, month - 1, day)
}
const addDays = (key, count) => {
  const d = fromKey(key)
  d.setDate(d.getDate() + count)
  return toKey(d)
}
const format = (key, options) => fromKey(key).toLocaleDateString(undefined, options)

let today = toKey(new Date())
let selected = today
let shownMonth = today.slice(0, 7)

// ---- Talking to the server ----

async function api(path, { method = 'GET', data, keepalive } = {}) {
  let response
  try {
    response = await fetch(`/api/${path}`, {
      method,
      keepalive,
      headers: data ? { 'Content-Type': 'application/json' } : {},
      body: data && JSON.stringify(data),
    })
  } catch {
    throw new Error('The app is not running. Start it again to keep saving.')
  }
  if (response.status === 204) return null
  const result = await response.json().catch(() => ({}))
  if (!response.ok) {
    const error = new Error(result.error || 'Something went wrong.')
    error.status = response.status
    throw error
  }
  return result
}

function showProblem(message) {
  $('problem').textContent = message
  $('problem').hidden = !message
}

// ---- Saving edits ----
// Unsaved changes are kept by task id, apart from the page, so they survive
// switching days and are retried until the server has them.

const unsaved = new Map()
const timers = new Map()
const sending = new Map()

function queueSave(id, changes, delay = 0) {
  unsaved.set(id, { ...unsaved.get(id), ...changes })
  clearTimeout(timers.get(id))
  timers.set(id, setTimeout(() => save(id), delay))
}

async function save(id) {
  clearTimeout(timers.get(id))
  if (sending.has(id)) {
    await sending.get(id)
    return unsaved.has(id) ? save(id) : undefined
  }
  const changes = unsaved.get(id)
  if (!changes) return
  unsaved.delete(id)
  const request = send(id, changes)
  sending.set(id, request)
  await request
}

async function send(id, changes) {
  try {
    await api(`tasks/${id}`, { method: 'PATCH', data: changes })
    if (!unsaved.size) showProblem('')
  } catch (error) {
    if (error.status === 404) {
      showProblem('That task no longer exists, so the change was not saved.')
    } else {
      // Anything typed since then is newer, so it wins.
      unsaved.set(id, { ...changes, ...unsaved.get(id) })
      showProblem(`Not saved yet. ${error.message}`)
      clearTimeout(timers.get(id))
      timers.set(id, setTimeout(() => save(id), RETRY_DELAY))
    }
  } finally {
    sending.delete(id)
  }
}

const saveAll = () => Promise.all([...new Set([...unsaved.keys(), ...sending.keys()])].map(save))

window.addEventListener('pagehide', () => {
  for (const [id, changes] of unsaved) {
    api(`tasks/${id}`, { method: 'PATCH', data: changes, keepalive: true }).catch(() => {})
  }
})
window.addEventListener('beforeunload', (event) => {
  if (unsaved.size && !$('problem').hidden) event.preventDefault()
})

// ---- Formatting toolbar ----

const toolbar = $('toolbar')
let active = null

function updateToolbar(editor) {
  if (toolbar.contains(document.activeElement)) return
  const { from, to, empty } = editor.state.selection
  if (empty || !editor.isFocused) {
    if (active === editor || !editor.isFocused) toolbar.hidden = true
    return
  }
  active = editor
  $('link-form').hidden = true
  $('format-buttons').hidden = false
  for (const button of toolbar.querySelectorAll('[data-format]')) {
    button.setAttribute('aria-pressed', editor.isActive(button.dataset.format))
  }
  toolbar.hidden = false
  const start = editor.view.coordsAtPos(from)
  const end = editor.view.coordsAtPos(to)
  const box = toolbar.getBoundingClientRect()
  const above = start.top - box.height - 8
  toolbar.style.top = `${above > 8 ? above : end.bottom + 8}px`
  toolbar.style.left = `${Math.max(8, Math.min(start.left, innerWidth - box.width - 8))}px`
}

// Keep the text selected while the toolbar is clicked.
$('format-buttons').addEventListener('mousedown', (event) => event.preventDefault())
$('format-buttons').addEventListener('click', (event) => {
  const kind = event.target.closest('button')?.dataset.format
  if (!kind) return
  if (kind === 'link') {
    $('format-buttons').hidden = true
    $('link-form').hidden = false
    $('link-url').value = active.getAttributes('link').href || ''
    $('link-url').focus()
    return
  }
  const command = `toggle${kind[0].toUpperCase()}${kind.slice(1)}`
  active.chain().focus()[command]().run()
  updateToolbar(active)
})
$('link-form').addEventListener('submit', (event) => {
  event.preventDefault()
  let href = $('link-url').value.trim()
  if (href && !/^(https?:|mailto:)/i.test(href)) href = `https://${href}`
  toolbar.hidden = true
  const chain = active.chain().focus().extendMarkRange('link')
  if (href) chain.setLink({ href }).run()
  else chain.unsetLink().run()
})
toolbar.addEventListener('focusout', (event) => {
  if (!toolbar.contains(event.relatedTarget)) toolbar.hidden = true
})
toolbar.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return
  toolbar.hidden = true
  active.commands.focus()
})
window.addEventListener('scroll', () => { toolbar.hidden = true }, { passive: true })

function richText(element, { label, handleKeyDown, onUpdate, onBlur, ...options }) {
  return createEditor({
    element,
    ...options,
    editorProps: {
      attributes: { role: 'textbox', 'aria-multiline': 'true', 'aria-label': label },
      handleKeyDown,
      handleClick(view, pos, event) {
        const link = event.target.closest('a')
        if (!link || !(event.metaKey || event.ctrlKey)) return false
        window.open(link.href, '_blank', 'noopener')
        return true
      },
    },
    onUpdate: ({ editor }) => onUpdate?.(editor),
    onSelectionUpdate: ({ editor }) => updateToolbar(editor),
    onFocus: ({ editor }) => updateToolbar(editor),
    onBlur: ({ editor, event }) => {
      if (!toolbar.contains(event.relatedTarget)) toolbar.hidden = true
      onBlur?.(editor)
    },
  })
}

// ---- Optional time ----

function timeField(holder, value, onChange) {
  const add = Object.assign(document.createElement('button'), {
    type: 'button', className: 'add-time', textContent: 'Add time',
  })
  const by = Object.assign(document.createElement('span'), { textContent: 'by' })
  const input = Object.assign(document.createElement('input'), { type: 'time', value })
  input.setAttribute('aria-label', 'Time to complete by')
  const clear = Object.assign(document.createElement('button'), {
    type: 'button', className: 'clear-time', textContent: '×',
  })
  clear.setAttribute('aria-label', 'Remove time')
  holder.replaceChildren(add, by, input, clear)

  const show = (editing) => {
    add.hidden = editing
    by.hidden = input.hidden = clear.hidden = !editing
  }
  const set = (time) => {
    input.value = time
    show(Boolean(time))
  }
  add.addEventListener('click', () => {
    show(true)
    input.focus()
  })
  // A half-typed time reads as empty, so only a full time is saved here.
  input.addEventListener('input', () => input.value && onChange?.(input.value))
  input.addEventListener('blur', () => {
    if (input.value) return
    onChange?.('')
    // Wait, so that a click on the remove button still lands.
    setTimeout(() => document.activeElement !== input && set(input.value), 150)
  })
  clear.addEventListener('click', () => {
    onChange?.('')
    set('')
    add.focus()
  })
  show(Boolean(value))
  return { get value() { return input.value }, set }
}

// ---- Task list ----

let rows = new Map()
let loadNumber = 0

function taskRow(task) {
  const item = document.createElement('li')
  item.className = 'task'
  const check = Object.assign(document.createElement('input'), {
    type: 'checkbox', checked: task.completed,
  })
  check.setAttribute('aria-label', 'Completed')
  const text = Object.assign(document.createElement('div'), { className: 'text' })
  const time = Object.assign(document.createElement('div'), { className: 'time' })
  const remove = Object.assign(document.createElement('button'), {
    type: 'button', className: 'remove', textContent: '×', title: 'Delete task',
  })
  remove.setAttribute('aria-label', 'Delete task')
  item.append(check, text, time, remove)
  item.classList.toggle('done', task.completed)

  check.addEventListener('change', () => {
    item.classList.toggle('done', check.checked)
    queueSave(task.id, { completed: check.checked })
  })

  let lastText = task.description_html
  const editor = richText(text, {
    label: 'Task',
    content: task.description_html,
    onUpdate(current) {
      if (!current.getText().trim()) return
      lastText = current.getHTML()
      queueSave(task.id, { description_html: lastText }, SAVE_DELAY)
    },
    onBlur(current) {
      // A task needs some text, so an emptied one gets its last text back.
      if (!current.getText().trim()) current.commands.setContent(lastText, { emitUpdate: false })
    },
  })

  timeField(time, task.due_time, (due_time) => queueSave(task.id, { due_time }))
  remove.addEventListener('click', () => deleteTask(task.id))
  return { item, editor }
}

function showTasks(tasks) {
  toolbar.hidden = true
  for (const { editor } of rows.values()) editor.destroy()
  rows = new Map(tasks.map((task) => [task.id, taskRow({ ...task, ...unsaved.get(task.id) })]))
  $('tasks').replaceChildren(...[...rows.values()].map((row) => row.item))
  $('empty').hidden = rows.size > 0
}

async function openDay(key) {
  selected = key
  shownMonth = key.slice(0, 7)
  showHeading()
  drawCalendar()
  const number = ++loadNumber
  await saveAll()
  try {
    const tasks = await api(`tasks?date=${key}`)
    if (number !== loadNumber) return
    showTasks(tasks)
    if (!unsaved.size) showProblem('')
  } catch (error) {
    if (number !== loadNumber) return
    showTasks([])
    $('empty').hidden = true
    showProblem(error.message)
    setTimeout(() => number === loadNumber && openDay(selected), RETRY_DELAY)
  }
  refreshDots()
}

function showHeading() {
  const names = { [today]: 'Today', [addDays(today, 1)]: 'Tomorrow', [addDays(today, -1)]: 'Yesterday' }
  const weekday = format(selected, { weekday: 'long' })
  $('day-name').textContent = names[selected] || weekday
  $('day-detail').textContent = format(selected, {
    weekday: names[selected] ? 'long' : undefined,
    month: 'long',
    day: 'numeric',
    year: selected.slice(0, 4) === today.slice(0, 4) ? undefined : 'numeric',
  })
  $('go-today').hidden = selected === today && shownMonth === today.slice(0, 7)
}

let toastTimer
async function deleteTask(id) {
  await save(id)
  try {
    await api(`tasks/${id}`, { method: 'DELETE' })
  } catch (error) {
    showProblem(`Not deleted. ${error.message}`)
    return
  }
  clearTimeout(timers.get(id))
  unsaved.delete(id)
  const row = rows.get(id)
  if (row) {
    row.editor.destroy()
    row.item.remove()
    rows.delete(id)
    $('empty').hidden = rows.size > 0
  }
  refreshDots()
  $('toast').hidden = false
  $('undo').onclick = async () => {
    $('toast').hidden = true
    try {
      const task = await api(`tasks/${id}/restore`, { method: 'POST' })
      await openDay(task.date)
    } catch (error) {
      showProblem(`Not restored. ${error.message}`)
    }
  }
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { $('toast').hidden = true }, UNDO_TIME)
}

// ---- Adding a task ----

const composerTime = timeField($('composer-time'), '')
let adding = false
const composer = richText($('composer-text'), {
  label: 'New task',
  placeholder: 'Add a task',
  onUpdate: (editor) => { $('add').disabled = !editor.getText().trim() },
  handleKeyDown(view, event) {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return false
    // Inside a list, Enter starts the next item and Cmd or Ctrl+Enter adds.
    if (composer.isActive('listItem') && !(event.metaKey || event.ctrlKey)) return false
    addTask()
    return true
  },
})

async function addTask() {
  if (adding || !composer.getText().trim()) return
  adding = true
  const date = selected
  try {
    const task = await api('tasks', {
      method: 'POST',
      data: { date, description_html: composer.getHTML(), due_time: composerTime.value },
    })
    composer.commands.clearContent(true)
    composerTime.set('')
    composer.commands.focus()
    if (date === selected && !rows.has(task.id)) {
      const row = taskRow(task)
      rows.set(task.id, row)
      $('tasks').append(row.item)
      $('empty').hidden = true
    }
    if (!unsaved.size) showProblem('')
    refreshDots()
  } catch (error) {
    showProblem(`Not added. ${error.message}`)
  } finally {
    adding = false
  }
}
$('composer').addEventListener('submit', (event) => {
  event.preventDefault()
  addTask()
})

// ---- Calendar ----

const locale = new Intl.Locale(navigator.language)
const weekInfo = locale.getWeekInfo?.() ?? locale.weekInfo
const firstWeekday = (weekInfo?.firstDay ?? 7) % 7

function drawCalendar() {
  const first = `${shownMonth}-01`
  $('month-name').textContent = format(first, { month: 'long', year: 'numeric' })
  const offset = (fromKey(first).getDay() - firstWeekday + 7) % 7

  // 1 February 2026 is a Sunday, which gives the weekday names.
  $('weekdays').replaceChildren(...Array.from({ length: 7 }, (_, i) =>
    Object.assign(document.createElement('span'), {
      textContent: format(addDays('2026-02-01', firstWeekday + i), { weekday: 'narrow' }),
    })))

  const buttons = []
  for (let key = first; key.startsWith(shownMonth); key = addDays(key, 1)) {
    const button = Object.assign(document.createElement('button'), {
      type: 'button', textContent: Number(key.slice(8)),
    })
    button.dataset.date = key
    button.classList.toggle('today', key === today)
    button.setAttribute('aria-pressed', key === selected)
    button.setAttribute('aria-label', format(key, { dateStyle: 'full' }))
    buttons.push(button)
  }
  buttons[0].style.gridColumnStart = offset + 1
  $('days').replaceChildren(...buttons)
}

async function refreshDots() {
  const month = shownMonth
  try {
    const days = new Set(await api(`days?month=${month}`))
    if (month !== shownMonth) return
    for (const button of $('days').children) {
      button.classList.toggle('has-tasks', days.has(button.dataset.date))
    }
  } catch {
    // The dots are only a hint. Loading the day reports any real problem.
  }
}

function changeMonth(count) {
  const d = fromKey(`${shownMonth}-01`)
  d.setMonth(d.getMonth() + count)
  shownMonth = toKey(d).slice(0, 7)
  drawCalendar()
  showHeading()
  refreshDots()
}

const focusDay = (key) => $('days').querySelector(`[data-date="${key}"]`)?.focus()

$('days').addEventListener('click', (event) => {
  const key = event.target.closest('button')?.dataset.date
  if (!key) return
  openDay(key)
  focusDay(key)
})
$('days').addEventListener('keydown', (event) => {
  const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key]
  if (!step) return
  event.preventDefault()
  const key = addDays(event.target.dataset.date, step)
  if (!key.startsWith(shownMonth)) changeMonth(step < 0 ? -1 : 1)
  focusDay(key)
})
$('prev-month').addEventListener('click', () => changeMonth(-1))
$('next-month').addEventListener('click', () => changeMonth(1))
$('go-today').addEventListener('click', () => openDay(today))

// ---- Midnight ----

function checkDate() {
  const now = toKey(new Date())
  if (now === today) return
  const wasToday = selected === today
  today = now
  // Do not pull the page away from someone who is typing.
  if (wasToday && !document.activeElement?.closest('.tiptap, .time')) {
    openDay(today)
  } else {
    showHeading()
    drawCalendar()
    refreshDots()
  }
}
setInterval(checkDate, 30000)
document.addEventListener('visibilitychange', () => document.hidden || checkDate())

openDay(today)
