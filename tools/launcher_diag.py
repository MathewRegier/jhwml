"""Activity clock and launcher log for stuck checks and downloads.

The window calls touch() whenever a step reports progress. snapshot() turns
the silence between those reports into a line the user can see: still working,
or frozen with a message they can send.
"""
from __future__ import annotations

import pathlib
import time

SLOW_AFTER = 8
STALL_AFTER = 25
LARGE_STALL_AFTER = 90
LOG_LIMIT = 200_000
LOG_KEEP = 150_000
FRAMES = ('●', '◐', '○', '◑')


def stall_limit(message: str) -> float:
    text = message.lower()
    if any(mark in text for mark in ('app.asar', 'happy wheels.exe', 'large', 'game archive')):
        return LARGE_STALL_AFTER
    return STALL_AFTER


def format_transfer(label: str, got: int, total: int) -> str:
    got_mb = got / (1024 * 1024)
    if total > 0:
        return f'{label}… {got_mb:.1f} MB of {total / (1024 * 1024):.1f} MB'
    return f'{label}… {got_mb:.1f} MB'


class Activity:
    def __init__(self, now=None):
        self._now = now or time.monotonic
        self.task = ''
        self.message = 'Ready.'
        self.touched = self._now()
        self.started = self.touched
        self.active = False

    def touch(self, task: str, message: str) -> None:
        self.task = task
        self.message = message
        self.touched = self._now()
        self.started = self.touched
        self.active = True

    def finish(self, message: str) -> None:
        self.active = False
        self.message = message
        self.touched = self._now()

    def snapshot(self) -> dict:
        now = self._now()
        idle = max(0.0, now - self.touched)
        elapsed = max(0.0, now - self.started)
        frame = FRAMES[int(now * 2) % len(FRAMES)]
        if not self.active:
            return {'state': 'idle', 'line': self.message, 'idle': idle, 'message': self.message, 'task': self.task}
        if idle >= stall_limit(self.message):
            line = f'{frame} Frozen. No progress for {int(idle)}s: {self.message} Copy the log and send it to Jimbob.'
            state = 'stalled'
        elif idle >= SLOW_AFTER:
            line = f'{frame} Still working · {self.message} · {int(idle)}s'
            state = 'slow'
        else:
            line = f'{frame} Working · {self.message} · {int(elapsed)}s'
            state = 'working'
        return {'state': state, 'line': line, 'idle': idle, 'message': self.message, 'task': self.task}


def append_log(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y-%m-%d %H:%M:%S')
    line = f'[{stamp}] {text.rstrip()}\n'
    with path.open('a', encoding='utf-8') as handle:
        handle.write(line)
    if path.stat().st_size <= LOG_LIMIT:
        return
    body = path.read_text(encoding='utf-8', errors='replace')
    body = body[-LOG_KEEP:]
    cut = body.find('\n')
    if cut >= 0:
        body = body[cut + 1:]
    path.write_text(body, encoding='utf-8')


def recent_log(path: pathlib.Path, lines: int = 40) -> str:
    if not path.exists():
        return ''
    body = path.read_text(encoding='utf-8', errors='replace')
    return '\n'.join(body.splitlines()[-lines:])


def diagnostic_report(version: str, step: str, game: str, log_file: pathlib.Path, snap: dict) -> str:
    return '\n'.join([
        f'JHWML {version}',
        f'Screen: {step}',
        f'State: {snap.get("state") or "idle"}',
        f'Last step: {snap.get("message") or ""}',
        f'Game folder: {game or "(not chosen)"}',
        f'Log file: {log_file}',
        '',
        'Recent log:',
        recent_log(log_file) or '(no log yet)',
        '',
        'Send this to Jimbob on Discord.',
    ])
