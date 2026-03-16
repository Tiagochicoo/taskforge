#!/usr/bin/env python3
"""
TaskForge - A terminal task list manager.
No dependencies required. Uses Python's built-in curses library.
Data is stored in tasks.json in the same directory.
"""

import curses
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

DB_PATH = Path(__file__).parent / "tasks.json"

PRIORITY_LABELS = {1: "LOW", 2: "MED", 3: "HIGH"}
PRIORITY_CYCLE = {1: 2, 2: 3, 3: 1}

# ─── Data layer ───────────────────────────────────────────────────────────────


def load_tasks():
    if DB_PATH.exists():
        with open(DB_PATH, "r") as f:
            return json.load(f)
    return []


def save_tasks(tasks):
    with open(DB_PATH, "w") as f:
        json.dump(tasks, f, indent=2)


def new_task(title, priority=1):
    return {
        "id": int(time.time() * 1000),
        "title": title,
        "done": False,
        "priority": priority,
        "created": datetime.now().isoformat(),
    }


# ─── ASCII Art ────────────────────────────────────────────────────────────────

LOGO = r"""
  _____         _    ______
 |_   _|_ _ ___| | _|  ____|__  _ __ __ _  ___
   | |/ _` / __| |/ / |__ / _ \| '__/ _` |/ _ \
   | | (_| \__ \   <|  __| (_) | | | (_| |  __/
   |_|\__,_|___/_|\_\_|  \___/|_|  \__, |\___|
                                    |___/
"""

HELP_BAR = " [a]dd  [d]one  [x]delete  [e]dit  [p]riority  [/]search  [s]ort  [q]uit "
EMPTY_ART = r"""
     .--------.
    / .------. \
   / /        \ \
   | |        | |
   | |  EMPTY | |
   \ \        / /
    \ '------' /
     '--------'

   No tasks yet!
   Press [a] to add one.
"""


# ─── UI Helpers ───────────────────────────────────────────────────────────────


def init_colors():
    curses.start_color()
    curses.use_default_colors()
    # 1: title/logo (cyan)
    curses.init_pair(1, curses.COLOR_CYAN, -1)
    # 2: done tasks (green)
    curses.init_pair(2, curses.COLOR_GREEN, -1)
    # 3: high priority (red)
    curses.init_pair(3, curses.COLOR_RED, -1)
    # 4: medium priority (yellow)
    curses.init_pair(4, curses.COLOR_YELLOW, -1)
    # 5: low priority (blue)
    curses.init_pair(5, curses.COLOR_BLUE, -1)
    # 6: selected row (black on cyan)
    curses.init_pair(6, curses.COLOR_BLACK, curses.COLOR_CYAN)
    # 7: help bar (black on white)
    curses.init_pair(7, curses.COLOR_BLACK, curses.COLOR_WHITE)
    # 8: search match highlight (black on yellow)
    curses.init_pair(8, curses.COLOR_BLACK, curses.COLOR_YELLOW)
    # 9: border/box (white)
    curses.init_pair(9, curses.COLOR_WHITE, -1)
    # 10: status message (magenta)
    curses.init_pair(10, curses.COLOR_MAGENTA, -1)


def priority_color(priority):
    return {3: 3, 2: 4, 1: 5}.get(priority, 9)


def draw_box(win, y, x, h, w, color_pair=9):
    """Draw a box using unicode box-drawing characters."""
    cp = curses.color_pair(color_pair)
    win.addstr(y, x, "+" + "-" * (w - 2) + "+", cp)
    for row in range(y + 1, y + h - 1):
        win.addstr(row, x, "|", cp)
        win.addstr(row, x + w - 1, "|", cp)
    try:
        win.addstr(y + h - 1, x, "+" + "-" * (w - 2) + "+", cp)
    except curses.error:
        pass


def text_input(stdscr, prompt, y, x, max_width, prefill=""):
    """Simple single-line text input with editing."""
    curses.curs_set(1)
    buf = list(prefill)
    cursor = len(buf)
    scroll_offset = 0
    field_w = max_width - len(prompt) - 2

    while True:
        # Clear line
        stdscr.move(y, x)
        stdscr.clrtoeol()

        stdscr.addstr(y, x, prompt, curses.color_pair(1) | curses.A_BOLD)

        # Adjust scroll so cursor is visible
        if cursor < scroll_offset:
            scroll_offset = cursor
        if cursor >= scroll_offset + field_w:
            scroll_offset = cursor - field_w + 1

        visible = "".join(buf[scroll_offset : scroll_offset + field_w])
        stdscr.addstr(y, x + len(prompt), visible)
        stdscr.move(y, x + len(prompt) + cursor - scroll_offset)
        stdscr.refresh()

        ch = stdscr.get_wch()

        if ch in ("\n", "\r", curses.KEY_ENTER):
            curses.curs_set(0)
            return "".join(buf)
        elif ch == "\x1b":  # Escape
            curses.curs_set(0)
            return None
        elif ch in ("\x7f", "\b", curses.KEY_BACKSPACE):
            if cursor > 0:
                buf.pop(cursor - 1)
                cursor -= 1
        elif ch == curses.KEY_DC:
            if cursor < len(buf):
                buf.pop(cursor)
        elif ch == curses.KEY_LEFT:
            cursor = max(0, cursor - 1)
        elif ch == curses.KEY_RIGHT:
            cursor = min(len(buf), cursor + 1)
        elif ch == curses.KEY_HOME or ch == "\x01":  # Ctrl+A
            cursor = 0
        elif ch == curses.KEY_END or ch == "\x05":  # Ctrl+E
            cursor = len(buf)
        elif ch == "\x15":  # Ctrl+U — clear line
            buf.clear()
            cursor = 0
        elif isinstance(ch, str) and len(ch) == 1 and ch.isprintable():
            buf.insert(cursor, ch)
            cursor += 1


def show_status(stdscr, msg, max_y, max_x):
    """Flash a status message at the bottom."""
    line = f" {msg} "
    stdscr.addstr(
        max_y - 2,
        max(0, (max_x - len(line)) // 2),
        line,
        curses.color_pair(10) | curses.A_BOLD,
    )
    stdscr.refresh()


def confirm(stdscr, msg, y, max_x):
    """Show a y/n confirmation prompt."""
    prompt = f" {msg} [y/n] "
    stdscr.addstr(
        y, max(0, (max_x - len(prompt)) // 2), prompt, curses.color_pair(3) | curses.A_BOLD
    )
    stdscr.refresh()
    while True:
        ch = stdscr.getch()
        if ch in (ord("y"), ord("Y")):
            return True
        if ch in (ord("n"), ord("N"), 27):
            return False


# ─── Main App ────────────────────────────────────────────────────────────────


def main(stdscr):
    curses.curs_set(0)
    stdscr.keypad(True)
    stdscr.timeout(-1)
    init_colors()

    tasks = load_tasks()
    cursor_pos = 0
    scroll_top = 0
    search_query = ""
    sort_mode = 0  # 0=created, 1=priority, 2=status
    sort_labels = ["created", "priority", "status"]
    status_msg = ""
    status_time = 0

    def filtered_tasks():
        if not search_query:
            return tasks
        q = search_query.lower()
        return [t for t in tasks if q in t["title"].lower()]

    def sorted_tasks(tlist):
        if sort_mode == 1:
            return sorted(tlist, key=lambda t: -t["priority"])
        elif sort_mode == 2:
            return sorted(tlist, key=lambda t: t["done"])
        return tlist

    def display_tasks():
        return sorted_tasks(filtered_tasks())

    while True:
        stdscr.erase()
        max_y, max_x = stdscr.getmaxyx()

        if max_y < 10 or max_x < 40:
            stdscr.addstr(0, 0, "Terminal too small! Resize to at least 40x10.")
            stdscr.refresh()
            stdscr.getch()
            continue

        # ── Logo ──
        logo_lines = LOGO.strip("\n").split("\n")
        for i, line in enumerate(logo_lines):
            if i + 1 < max_y:
                x = max(0, (max_x - len(line)) // 2)
                stdscr.addstr(i, x, line[: max_x - 1], curses.color_pair(1) | curses.A_BOLD)

        header_y = len(logo_lines) + 1

        # ── Stats bar ──
        total = len(tasks)
        done = sum(1 for t in tasks if t["done"])
        pending = total - done

        stats = f" Tasks: {total} | Done: {done} | Pending: {pending} "
        if search_query:
            stats += f'| Search: "{search_query}" '
        stats += f"| Sort: {sort_labels[sort_mode]} "

        stats_x = max(0, (max_x - len(stats)) // 2)
        if header_y < max_y:
            stdscr.addstr(header_y, stats_x, stats, curses.color_pair(9) | curses.A_DIM)

        # ── Separator ──
        sep_y = header_y + 1
        if sep_y < max_y:
            sep = "-" * min(max_x - 2, 78)
            stdscr.addstr(sep_y, max(0, (max_x - len(sep)) // 2), sep, curses.color_pair(9) | curses.A_DIM)

        list_start_y = sep_y + 1
        # Reserve 2 lines at bottom for help bar + status
        list_height = max_y - list_start_y - 3

        dtasks = display_tasks()

        # ── Empty state ──
        if not dtasks:
            empty_lines = EMPTY_ART.strip("\n").split("\n")
            start = list_start_y + 1
            for i, line in enumerate(empty_lines):
                row = start + i
                if row >= max_y - 3:
                    break
                x = max(0, (max_x - len(line)) // 2)
                stdscr.addstr(row, x, line[: max_x - 1], curses.color_pair(9))
        else:
            # Clamp cursor
            cursor_pos = max(0, min(cursor_pos, len(dtasks) - 1))

            # Scrolling
            if cursor_pos < scroll_top:
                scroll_top = cursor_pos
            if cursor_pos >= scroll_top + list_height:
                scroll_top = cursor_pos - list_height + 1

            # ── Column headers ──
            if list_start_y < max_y:
                hdr = "  #   STATUS  PRI    TITLE"
                hdr_x = max(0, (max_x - min(max_x - 4, 78)) // 2)
                stdscr.addstr(list_start_y, hdr_x, hdr[: max_x - hdr_x - 1], curses.color_pair(9) | curses.A_DIM)

            row_y = list_start_y + 1
            for idx in range(scroll_top, min(scroll_top + list_height, len(dtasks))):
                t = dtasks[idx]
                is_selected = idx == cursor_pos

                # Build row
                num = f"{idx + 1:>3}"
                check = "[x]" if t["done"] else "[ ]"
                pri_label = PRIORITY_LABELS.get(t["priority"], "???")
                pri_padded = f"{pri_label:>4}"

                # Calculate available title space
                prefix = f"  {num}   {check}   {pri_padded}   "
                row_width = min(max_x - 4, 78)
                title_space = row_width - len(prefix)
                title = t["title"][:title_space] if title_space > 0 else ""

                row_str = f"  {num}   {check}   {pri_padded}   {title}"
                row_x = max(0, (max_x - row_width) // 2)

                if row_y >= max_y - 3:
                    break

                if is_selected:
                    # Selected row: full highlight
                    padded = row_str.ljust(row_width)
                    stdscr.addstr(row_y, row_x, padded[: max_x - row_x - 1], curses.color_pair(6) | curses.A_BOLD)
                else:
                    # Number
                    col = row_x
                    stdscr.addstr(row_y, col, f"  {num}   ", curses.color_pair(9))
                    col += len(f"  {num}   ")

                    # Status
                    if t["done"]:
                        stdscr.addstr(row_y, col, check, curses.color_pair(2) | curses.A_BOLD)
                    else:
                        stdscr.addstr(row_y, col, check, curses.color_pair(9))
                    col += len(check)

                    stdscr.addstr(row_y, col, "   ", curses.color_pair(9))
                    col += 3

                    # Priority
                    stdscr.addstr(row_y, col, pri_padded, curses.color_pair(priority_color(t["priority"])) | curses.A_BOLD)
                    col += len(pri_padded)

                    stdscr.addstr(row_y, col, "   ", curses.color_pair(9))
                    col += 3

                    # Title
                    if t["done"]:
                        stdscr.addstr(row_y, col, title, curses.color_pair(2) | curses.A_DIM)
                    else:
                        stdscr.addstr(row_y, col, title, curses.color_pair(9))

                row_y += 1

            # ── Scroll indicator ──
            if len(dtasks) > list_height and list_height > 0:
                pct = int((scroll_top + list_height) / len(dtasks) * 100)
                pct = min(pct, 100)
                indicator = f" {scroll_top + 1}-{min(scroll_top + list_height, len(dtasks))}/{len(dtasks)} ({pct}%) "
                ind_x = max(0, (max_x - len(indicator)) // 2)
                if row_y < max_y - 3:
                    stdscr.addstr(row_y, ind_x, indicator, curses.color_pair(9) | curses.A_DIM)

        # ── Status message ──
        if status_msg and (time.time() - status_time < 3):
            show_status(stdscr, status_msg, max_y, max_x)

        # ── Help bar ──
        help_y = max_y - 1
        try:
            help_text = HELP_BAR[:max_x - 1].center(max_x - 1)
            stdscr.addstr(help_y, 0, help_text, curses.color_pair(7))
        except curses.error:
            pass

        stdscr.refresh()

        # ── Input ──
        try:
            ch = stdscr.get_wch()
        except curses.error:
            continue

        dtasks = display_tasks()

        # Navigation
        if ch == curses.KEY_UP or ch == "k":
            cursor_pos = max(0, cursor_pos - 1)
        elif ch == curses.KEY_DOWN or ch == "j":
            cursor_pos = min(len(dtasks) - 1, cursor_pos + 1) if dtasks else 0
        elif ch == "g":
            cursor_pos = 0
            scroll_top = 0
        elif ch == "G":
            cursor_pos = max(0, len(dtasks) - 1)
        elif ch == curses.KEY_PPAGE:  # Page up
            cursor_pos = max(0, cursor_pos - list_height)
        elif ch == curses.KEY_NPAGE:  # Page down
            cursor_pos = min(len(dtasks) - 1, cursor_pos + list_height) if dtasks else 0

        # Add task
        elif ch == "a":
            input_y = max_y - 3
            title = text_input(stdscr, "New task: ", input_y, 2, max_x - 4)
            if title and title.strip():
                tasks.append(new_task(title.strip()))
                save_tasks(tasks)
                cursor_pos = len(display_tasks()) - 1
                status_msg = f"Added: {title.strip()}"
                status_time = time.time()

        # Toggle done
        elif ch in ("d", "\n", "\r", " "):
            if dtasks:
                task = dtasks[cursor_pos]
                task["done"] = not task["done"]
                save_tasks(tasks)
                label = "completed" if task["done"] else "reopened"
                status_msg = f"Task {label}: {task['title']}"
                status_time = time.time()

        # Delete task
        elif ch == "x":
            if dtasks:
                task = dtasks[cursor_pos]
                if confirm(stdscr, f'Delete "{task["title"][:30]}"?', max_y - 3, max_x):
                    tasks.remove(task)
                    save_tasks(tasks)
                    cursor_pos = min(cursor_pos, len(display_tasks()) - 1)
                    status_msg = f"Deleted: {task['title']}"
                    status_time = time.time()

        # Edit task
        elif ch == "e":
            if dtasks:
                task = dtasks[cursor_pos]
                input_y = max_y - 3
                new_title = text_input(stdscr, "Edit: ", input_y, 2, max_x - 4, prefill=task["title"])
                if new_title and new_title.strip():
                    task["title"] = new_title.strip()
                    save_tasks(tasks)
                    status_msg = f"Updated task"
                    status_time = time.time()

        # Cycle priority
        elif ch == "p":
            if dtasks:
                task = dtasks[cursor_pos]
                task["priority"] = PRIORITY_CYCLE[task.get("priority", 1)]
                save_tasks(tasks)
                status_msg = f"Priority -> {PRIORITY_LABELS[task['priority']]}"
                status_time = time.time()

        # Search
        elif ch == "/":
            input_y = max_y - 3
            query = text_input(stdscr, "Search: ", input_y, 2, max_x - 4, prefill=search_query)
            if query is not None:
                search_query = query
                cursor_pos = 0
                scroll_top = 0

        # Clear search
        elif ch == "\x1b":  # Escape
            if search_query:
                search_query = ""
                cursor_pos = 0
                scroll_top = 0

        # Sort
        elif ch == "s":
            sort_mode = (sort_mode + 1) % 3
            status_msg = f"Sort: {sort_labels[sort_mode]}"
            status_time = time.time()

        # Quit
        elif ch == "q":
            break


if __name__ == "__main__":
    try:
        curses.wrapper(main)
    except KeyboardInterrupt:
        pass
