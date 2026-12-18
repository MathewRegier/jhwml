"""JHWML - Mod Launcher.

Tk window friends actually run. Finds Steam Happy Wheels, pulls the public
mod catalog, then calls packager.install() to patch the game in place.

  welcome → locate game → pick mods → write the asar → done

A self-update check can jump in before install. Network work stays on
background threads; anything that touches widgets hops back with after(0, ...).

installer/build.ps1 turns this file into the one-file EXE.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
import threading
import time
import traceback
import webbrowser

import tkinter as tk
from tkinter import filedialog, ttk

# Frozen EXE: PyInstaller unpacks data files to sys._MEIPASS (a temp folder).
# Running from source, this file lives in installer/, so the repo root is
# one level up. tools/ has to be on sys.path either way for the imports below.
if getattr(sys, 'frozen', False):
    BUNDLE = pathlib.Path(sys._MEIPASS)
    sys.path.insert(0, str(BUNDLE / 'tools'))
    sys.path.insert(0, str(BUNDLE))
else:
    BUNDLE = pathlib.Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(BUNDLE / 'tools'))

from packager import find_happy_wheels, install, looks_like_game, project_root  # noqa: E402
from launcher_diag import Activity, append_log, diagnostic_report  # noqa: E402
from launcher_update import apply_and_restart, check_for_update, download_update  # noqa: E402
from launcher_version import NAME, VERSION  # noqa: E402
from mod_store import DEFAULT_CATALOG_URL, sync_mods, is_newer  # noqa: E402

# Named so the layout code isn't a pile of hex. Steel/rail/coral is the look.
INK = '#f3ead6'
MUTED = '#b7c0b6'
STEEL = '#121916'
RAIL = '#161e1b'
CARD = '#141c19'
CORAL = '#fd7f7c'
MINT = '#c8e6c0'
LINE = '#3b4a44'
PATH_BG = '#0d1210'
STEPS = ('welcome', 'locate', 'mods', 'install', 'done')
STEP_LABELS = ('Welcome', 'Find the game', 'Choose mods', 'Install', 'Ready')
DISCORD_INVITE = 'https://discord.gg/XcZePBgDBJ'
CREDITS = 'Created by Jimbob'


def log_path() -> pathlib.Path:
    # Friends can send this file without digging through Steam. Same folder
    # the catalog cache uses (see tools/mod_store.py).
    root = pathlib.Path(os.environ.get('LOCALAPPDATA') or pathlib.Path.home() / 'AppData' / 'Local')
    folder = root / 'HappyWheelsModLauncher'
    folder.mkdir(parents=True, exist_ok=True)
    return folder / 'launcher.log'


def write_log(text: str) -> None:
    try:
        append_log(log_path(), text)
    except OSError:
        pass  # logging must never take the window down


class Launcher(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f'{NAME} {VERSION}')
        icon = BUNDLE / 'installer' / 'icon.ico'
        if icon.is_file():
            try:
                self.iconbitmap(default=str(icon))
            except Exception:
                # Tk on Windows is picky: default= works in some builds, the
                # positional call in others. Taskbar icon is the PNG below.
                try:
                    self.iconbitmap(str(icon))
                except Exception:
                    pass
        png = BUNDLE / 'installer' / 'icon.png'
        if png.is_file():
            try:
                self._icon_photo = tk.PhotoImage(file=str(png))
                self.iconphoto(True, self._icon_photo)
            except Exception:
                pass
        self.configure(bg=STEEL)
        self.minsize(880, 600)
        self.geometry('980x680')
        self.game_path = tk.StringVar()
        self.game_status = tk.StringVar()
        self.install_status = tk.StringVar(value='Starting…')
        self.store_status = tk.StringVar(value='Checking the online mod library…')
        self.update_status = tk.StringVar(value='Checking for launcher updates…')
        self.done_path = tk.StringVar()
        self.step = 'welcome'
        self.mod_vars: list[tuple[dict, tk.BooleanVar]] = []
        self.catalog_url = DEFAULT_CATALOG_URL
        self.pages: dict[str, tk.Frame] = {}
        self.step_labels: list[tk.Label] = []
        self._update_info: dict | None = None
        self._update_path: pathlib.Path | None = None
        self._activity = Activity()
        self._stall_noted = False
        self._shown_state = ''
        self._notice_until = 0.0
        self._build()
        write_log(f'Started {NAME} {VERSION}')
        # Registry + GitHub after the window is actually drawn, so the first
        # paint isn't waiting on Steam or the network.
        self.after(50, self._detect)
        self.after(80, self._check_launcher_update)
        self.after(400, self._pulse)

    def _build(self) -> None:
        root = tk.Frame(self, bg=STEEL)
        root.pack(fill='both', expand=True)
        root.grid_columnconfigure(1, weight=1)
        root.grid_rowconfigure(0, weight=1)

        rail = tk.Frame(root, bg=RAIL, width=250, padx=22, pady=28)
        rail.grid(row=0, column=0, sticky='nsw')
        rail.grid_propagate(False)  # pin the rail at 250px even if labels are short

        stamp = tk.Label(
            rail, text=f'VERSION {VERSION}', fg=CORAL, bg=RAIL,
            font=('Georgia', 9, 'bold'), bd=2, relief='solid', highlightthickness=0,
            padx=10, pady=8,
        )
        stamp.configure(highlightbackground=CORAL)
        stamp.pack(anchor='w')

        tk.Label(rail, text='JHWML', fg=INK, bg=RAIL, font=('Georgia', 22, 'bold')).pack(anchor='w', pady=(18, 0))
        tk.Label(rail, text='Mod Launcher', fg=CORAL, bg=RAIL, font=('Georgia', 12)).pack(anchor='w', pady=(2, 6))
        tk.Label(rail, text=f'v{VERSION}', fg=MINT, bg=RAIL, font=('Georgia', 11, 'bold')).pack(anchor='w', pady=(0, 16))

        for index, label in enumerate(STEP_LABELS, start=1):
            row = tk.Label(
                rail, text=f'{index:02}  {label}', fg=MUTED, bg=RAIL,
                font=('Georgia', 11), anchor='w',
            )
            row.pack(fill='x', pady=6)
            self.step_labels.append(row)

        credits = tk.Frame(rail, bg=RAIL)
        credits.pack(side='bottom', anchor='w')
        tk.Label(
            credits,
            text=CREDITS,
            fg=MINT, bg=RAIL, font=('Georgia', 9, 'bold'), wraplength=200, justify='left',
        ).pack(anchor='w')
        self._discord_link(credits, bg=RAIL)
        # side='bottom' stacks last-packed on top, so this note sits above credits.
        tk.Label(
            rail,
            text='Keep this launcher. It updates itself and can re-patch the game after a Steam update.',
            fg='#8b968e', bg=RAIL, font=('Georgia', 9), wraplength=200, justify='left',
        ).pack(side='bottom', anchor='w', pady=(0, 10))

        stage = tk.Frame(root, bg=STEEL, padx=36, pady=18)
        stage.grid(row=0, column=1, sticky='nsew')
        stage.grid_rowconfigure(0, weight=1)
        stage.grid_columnconfigure(0, weight=1)
        self._activity_bar(stage)
        self.bind_all('<MouseWheel>', self._on_wheel)

        # All pages exist from the start; show() just grids the current one.
        self.pages['update'] = self._page_update(stage)
        self.pages['welcome'] = self._page_welcome(stage)
        self.pages['locate'] = self._page_locate(stage)
        self.pages['mods'] = self._page_mods(stage)
        self.pages['install'] = self._page_install(stage)
        self.pages['done'] = self._page_done(stage)
        self.show('welcome')

    def _activity_bar(self, stage: tk.Widget) -> None:
        # One row under every page, so the log buttons stay inside the
        # window the launcher opens at instead of pushing the page buttons off.
        bar = tk.Frame(stage, bg=STEEL)
        bar.grid(row=1, column=0, sticky='ew', pady=(10, 0))
        buttons = tk.Frame(bar, bg=STEEL)
        buttons.pack(side='right', anchor='e')
        self.activity_var = tk.StringVar(value='Ready.')
        self.activity_label = tk.Label(
            bar, textvariable=self.activity_var, fg=MINT, bg=STEEL,
            font=('Georgia', 11), wraplength=430, justify='left', anchor='w',
        )
        self.activity_label.pack(side='left', fill='x', expand=True, padx=(0, 12))
        self._copy_log = tk.Button(
            buttons, text='Copy log', command=self.copy_log, bg=STEEL, fg='#d7eee6',
            activebackground='#24312c', activeforeground=INK,
            font=('Georgia', 10, 'bold'), relief='solid', bd=1, padx=10, pady=4, cursor='hand2',
        )
        self._copy_log.pack(side='left')
        tk.Button(
            buttons, text='Open log', command=self.open_log, bg=STEEL, fg='#d7eee6',
            activebackground='#24312c', activeforeground=INK,
            font=('Georgia', 10, 'bold'), relief='solid', bd=1, padx=10, pady=4, cursor='hand2',
        ).pack(side='left', padx=(8, 0))

    def _heading(self, parent: tk.Widget, title: str, lede: str) -> None:
        tk.Label(parent, text=title, fg=INK, bg=STEEL, font=('Georgia', 24, 'bold'), justify='left', wraplength=600).pack(anchor='w')
        tk.Label(parent, text=lede, fg=MUTED, bg=STEEL, font=('Georgia', 12), justify='left', wraplength=600).pack(anchor='w', pady=(6, 12))

    def _discord_link(self, parent: tk.Widget, bg: str, **pack) -> None:
        # Tk has no real hyperlink widget. This is a label that opens the browser.
        link = tk.Label(
            parent,
            text='Join Discord',
            fg=MINT,
            bg=bg,
            font=('Georgia', 9, 'bold'),
            cursor='hand2',
            justify='left',
        )
        link.pack(anchor='w', **pack)
        link.bind('<Button-1>', lambda _event: webbrowser.open(DISCORD_INVITE))

    def _card(self, parent: tk.Widget) -> tk.Frame:
        card = tk.Frame(parent, bg=CARD, highlightbackground=LINE, highlightthickness=1, padx=16, pady=16)
        card.pack(fill='x')
        return card

    def _page(self, parent: tk.Widget, actions: bool = True) -> tuple[tk.Frame, tk.Frame, tk.Frame | None]:
        # The button row keeps its real height. The body above it scrolls
        # only when a page is taller than the window the launcher opens at.
        page = tk.Frame(parent, bg=STEEL)
        page.grid_rowconfigure(0, weight=1)
        page.grid_columnconfigure(0, weight=1)
        body = self._fit_body(page)
        button_row = None
        if actions:
            button_row = tk.Frame(page, bg=STEEL)
            button_row.grid(row=1, column=0, sticky='ew', pady=(12, 0))
        return page, body, button_row

    def _fit_body(self, page: tk.Frame) -> tk.Frame:
        holder = tk.Frame(page, bg=STEEL)
        holder.grid(row=0, column=0, sticky='nsew')
        holder.grid_rowconfigure(0, weight=1)
        holder.grid_columnconfigure(0, weight=1)
        canvas = tk.Canvas(holder, bg=STEEL, highlightthickness=0, bd=0)
        canvas.grid(row=0, column=0, sticky='nsew')
        bar = tk.Scrollbar(holder, orient='vertical', command=canvas.yview, bg=RAIL, troughcolor=STEEL, activebackground=LINE)
        canvas.configure(yscrollcommand=bar.set)
        inner = tk.Frame(canvas, bg=STEEL)
        window = canvas.create_window((0, 0), window=inner, anchor='nw')

        def fit(_event=None) -> None:
            canvas.configure(scrollregion=canvas.bbox('all') or (0, 0, 0, 0))
            if inner.winfo_reqheight() > canvas.winfo_height() + 1:
                bar.grid(row=0, column=1, sticky='ns')
            elif bar.winfo_ismapped():
                bar.grid_remove()

        def widen(event) -> None:
            canvas.itemconfigure(window, width=event.width)
            fit()

        inner.bind('<Configure>', fit)
        canvas.bind('<Configure>', widen)
        page._fit_canvas = canvas  # type: ignore[attr-defined]
        page._fit_inner = inner  # type: ignore[attr-defined]
        return inner

    def _on_wheel(self, event) -> None:
        page = self.pages.get(self.step)
        canvas = getattr(page, '_fit_canvas', None)
        inner = getattr(page, '_fit_inner', None)
        if canvas is None or inner is None or not canvas.winfo_ismapped():
            return
        if inner.winfo_reqheight() <= canvas.winfo_height():
            return
        x, y = event.x_root, event.y_root
        inside = (
            canvas.winfo_rootx() <= x <= canvas.winfo_rootx() + canvas.winfo_width()
            and canvas.winfo_rooty() <= y <= canvas.winfo_rooty() + canvas.winfo_height()
        )
        if inside:
            canvas.yview_scroll(int(-event.delta / 120), 'units')

    def _button(self, parent: tk.Widget, text: str, command, primary: bool = False) -> tk.Button:
        if primary:
            button = tk.Button(
                parent, text=text, command=command, bg=CORAL, fg='#2a1210',
                activebackground='#ff9b97', activeforeground='#2a1210',
                font=('Georgia', 12, 'bold'), relief='flat', padx=16, pady=10, cursor='hand2',
            )
        else:
            button = tk.Button(
                parent, text=text, command=command, bg=STEEL, fg='#d7eee6',
                activebackground='#24312c', activeforeground=INK,
                font=('Georgia', 12, 'bold'), relief='solid', bd=1, padx=16, pady=10, cursor='hand2',
            )
        button.pack(side='left', padx=(0, 10))
        return button

    def _page_welcome(self, parent: tk.Widget) -> tk.Frame:
        page, body, actions = self._page(parent)
        self._heading(
            body,
            'Install mods\ninto Happy Wheels.',
            'Close Happy Wheels first, then continue.',
        )
        note = self._card(body)
        tk.Label(
            note,
            text='Happy Wheels mod launcher by Jimbob.\n\nKeep this launcher and open it for future mod or launcher updates.\n\nAfter a Steam update, reopen this launcher to check compatibility. Press Install when the game build is verified.',
            fg='#9aa79e', bg=CARD, font=('Georgia', 11), justify='left', wraplength=600,
        ).pack(anchor='w')
        self._button(actions, 'Continue', lambda: self.show('locate'), primary=True)
        return page

    def _page_locate(self, parent: tk.Widget) -> tk.Frame:
        page, body, actions = self._page(parent)
        self._heading(
            body,
            'Where is Happy Wheels?',
            'We look in the usual Steam folders first. If your library is on another drive, point us to the folder that contains Happy Wheels.exe.',
        )
        card = self._card(body)
        tk.Label(card, text='GAME FOLDER', fg=MINT, bg=CARD, font=('Georgia', 9, 'bold')).pack(anchor='w')
        row = tk.Frame(card, bg=CARD)
        row.pack(fill='x', pady=(8, 0))
        tk.Entry(
            row, textvariable=self.game_path, state='readonly', readonlybackground=PATH_BG,
            fg=INK, font=('Consolas', 11), relief='flat',
        ).pack(side='left', fill='x', expand=True, ipady=8, padx=(0, 10))
        tk.Button(
            row, text='Browse', command=self.browse_game, bg=CARD, fg='#d7eee6',
            font=('Georgia', 11, 'bold'), relief='solid', bd=1, padx=12, pady=6, cursor='hand2',
        ).pack(side='left')
        tk.Label(card, textvariable=self.game_status, fg=MINT, bg=CARD, font=('Georgia', 11), wraplength=560, justify='left').pack(anchor='w', pady=(10, 0))
        self._button(actions, 'Back', lambda: self.show('welcome'))
        self._button(actions, 'Continue', self.go_mods, primary=True)
        return page

    def _page_mods(self, parent: tk.Widget) -> tk.Frame:
        page, body, actions = self._page(parent)
        self._heading(body, 'Manage mods', 'Checked mods are enabled. Uncheck a mod to keep its files disabled.')
        tk.Label(body, textvariable=self.store_status, fg=MINT, bg=STEEL, font=('Georgia', 11), wraplength=600, justify='left').pack(anchor='w', pady=(0, 10))
        self.mod_list = tk.Frame(body, bg=STEEL)
        self.mod_list.pack(fill='both', expand=True)
        self._button(actions, 'Back', lambda: self.show('locate'))
        self._button(actions, 'Check again', self.refresh_library)
        self._button(actions, 'Install', self.start_install, primary=True)
        return page

    def _page_install(self, parent: tk.Widget) -> tk.Frame:
        page, body, _actions = self._page(parent, actions=False)
        self._heading(body, 'Installing', 'The line at the bottom counts seconds while this runs. If it says Frozen, copy the log and send it to Jimbob.')
        card = self._card(body)
        style = ttk.Style()
        style.theme_use('clam')  # default ttk looks like Windows 95; clam lets us color the bar
        style.configure('Mod.Horizontal.TProgressbar', troughcolor=PATH_BG, background=CORAL, bordercolor=LINE, lightcolor=CORAL, darkcolor=CORAL)
        self.bar = ttk.Progressbar(card, style='Mod.Horizontal.TProgressbar', maximum=100, mode='determinate')
        self.bar.pack(fill='x')
        tk.Label(card, textvariable=self.install_status, fg=MINT, bg=CARD, font=('Georgia', 11), wraplength=560, justify='left').pack(anchor='w', pady=(10, 0))
        return page

    def _page_update(self, parent: tk.Widget) -> tk.Frame:
        page, body, actions = self._page(parent)
        self._heading(
            body,
            'Update available.',
            'A newer launcher is ready. Install it now? The line at the bottom counts seconds while the download runs.',
        )
        card = self._card(body)
        style = ttk.Style()
        style.theme_use('clam')  # default ttk looks like Windows 95; clam lets us color the bar
        style.configure('Mod.Horizontal.TProgressbar', troughcolor=PATH_BG, background=CORAL, bordercolor=LINE, lightcolor=CORAL, darkcolor=CORAL)
        self.update_bar = ttk.Progressbar(card, style='Mod.Horizontal.TProgressbar', maximum=100, mode='determinate')
        self.update_bar.pack(fill='x')
        tk.Label(card, textvariable=self.update_status, fg=MINT, bg=CARD, font=('Georgia', 11), wraplength=560, justify='left').pack(anchor='w', pady=(10, 0))
        self._update_yes = self._button(actions, 'Yes, install update', self._accept_self_update, primary=True)
        self._update_no = self._button(actions, 'No, not now', self._decline_self_update)
        return page

    def _page_done(self, parent: tk.Widget) -> tk.Frame:
        page, body, actions = self._page(parent)
        tk.Label(body, text='OK', fg=CORAL, bg=STEEL, font=('Georgia', 36, 'bold')).pack(anchor='w')
        self._heading(
            body,
            'Ready to play.',
            'Keep this launcher and open it for future mod or launcher updates. If Happy Wheels updates, open the launcher again so it can update itself and re-patch the game.\n\nCreated by Jimbob · https://discord.gg/XcZePBgDBJ',
        )
        tk.Label(body, textvariable=self.done_path, fg='#9aa79e', bg=STEEL, font=('Consolas', 10), wraplength=600, justify='left').pack(anchor='w')
        self._button(actions, 'Play', self.play, primary=True)
        self._button(actions, 'Open folder', self.open_folder)
        return page

    def show(self, name: str) -> None:
        self.step = name
        for page in self.pages.values():
            page.grid_forget()
        self.pages[name].grid(row=0, column=0, sticky='nsew')
        # 'update' isn't in STEPS, so the rail stays on Welcome (index 0).
        index = STEPS.index(name) if name in STEPS else 0
        for i, label in enumerate(self.step_labels):
            label.configure(fg=INK if i <= index else MUTED)

    def _touch(self, task: str, message: str) -> None:
        self._activity.touch(task, message)
        self._stall_noted = False
        write_log(f'{task}: {message}')

    def _finish(self, message: str, task: str = '') -> None:
        # A slow check must not clear a newer step, such as an install the
        # user already started.
        if task and self._activity.task != task:
            write_log(f'{task}: {message}')
            return
        self._activity.finish(message)
        self._stall_noted = False
        write_log(message)

    def _pulse(self) -> None:
        try:
            if time.monotonic() < self._notice_until:
                return
            snap = self._activity.snapshot()
            self.activity_var.set(snap['line'])
            self.activity_label.configure(fg=CORAL if snap['state'] == 'stalled' else MINT)
            if snap['state'] != self._shown_state:
                self._shown_state = snap['state']
                stalled = snap['state'] == 'stalled'
                self._copy_log.configure(
                    bg=CORAL if stalled else STEEL,
                    fg='#2a1210' if stalled else '#d7eee6',
                    text='Copy frozen log' if stalled else 'Copy log',
                )
            if snap['state'] == 'stalled':
                if self.step == 'install':
                    self.install_status.set(snap['line'])
                elif self.step == 'update':
                    self.update_status.set(snap['line'])
                if not self._stall_noted:
                    write_log('Looks frozen. ' + snap['line'])
                    self._stall_noted = True
        finally:
            self.after(400, self._pulse)

    def copy_log(self) -> None:
        report = diagnostic_report(VERSION, self.step, self.game_path.get(), log_path(), self._activity.snapshot())
        self.clipboard_clear()
        self.clipboard_append(report)
        self.activity_var.set('Copied. Paste it to Jimbob on Discord.')
        self._notice_until = time.monotonic() + 4

    def open_log(self) -> None:
        folder = log_path().parent
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(folder)  # type: ignore[attr-defined]

    def _check_launcher_update(self) -> None:
        self._touch('launcher-update', 'Checking for a launcher update…')

        def run():
            try:
                info = check_for_update(VERSION)
                if info:
                    self.after(0, lambda: self._offer_self_update(info))
                else:
                    self.after(0, lambda: self._finish('Launcher is up to date.', 'launcher-update'))
            except Exception:
                write_log(traceback.format_exc())
                self.after(0, lambda: self._finish('Could not check for a launcher update. Copy the log if this keeps happening.', 'launcher-update'))

        # daemon so a hung GitHub request doesn't keep the process alive
        threading.Thread(target=run, daemon=True).start()

    def _offer_self_update(self, info: dict) -> None:
        if self.step in ('install', 'done'):
            return  # don't yank them off the progress / ready screens
        self._update_info = info
        notes = info.get('notes') or ''
        extra = (' ' + notes) if notes else ''
        self.update_status.set(f'{NAME} v{info["version"]} is available.{extra}\nInstall this update now?')
        self.update_bar['value'] = 0
        self._update_yes.configure(state='normal')
        self._update_no.configure(state='normal')
        self.show('update')
        self._touch('launcher-update', f'Downloading v{info["version"]}…')
        # Start the zip download while they're still reading the prompt.
        threading.Thread(target=self._prefetch_update, args=(info,), daemon=True).start()

    def _prefetch_update(self, info: dict) -> None:
        version = str(info.get('version') or '')

        def report(message: str) -> None:
            self.after(0, lambda m=message: self._touch('launcher-update', m))

        try:
            path = download_update(info, progress=report)
            self._update_path = path
            self.after(0, lambda: self._download_ready(version))
        except Exception as error:
            write_log(traceback.format_exc())
            self.after(0, lambda: self._download_failed(str(error)))

    def _download_ready(self, version: str) -> None:
        if self.step == 'update':
            self.update_bar.configure(value=40)
        if 'Installing' in self._activity.message:
            return
        self._finish(f'Downloaded v{version}. Press “Yes, install update” when you are ready.', 'launcher-update')

    def _download_failed(self, error: str) -> None:
        message = 'Could not download the launcher update: ' + error + ' Copy the log and send it to Jimbob.'
        self._finish(message, 'launcher-update')
        if self.step == 'update':
            self.update_status.set(message)

    def _decline_self_update(self) -> None:
        self.show('welcome')

    def _accept_self_update(self) -> None:
        info = self._update_info
        if not info:
            self.show('welcome')
            return
        self._update_yes.configure(state='disabled')
        self._update_no.configure(state='disabled')
        self.update_bar['value'] = 20
        self.update_status.set(f'Downloading v{info["version"]}…')
        self._touch('launcher-update', f'Downloading v{info["version"]}…')

        def report(message: str) -> None:
            self.after(0, lambda m=message: self._note_download(m))

        def run():
            try:
                if not getattr(sys, 'frozen', False):
                    # python installer\app.py has no EXE sitting on disk to overwrite.
                    raise RuntimeError('This is a source build, so it cannot replace an EXE.')
                path = self._update_path or download_update(info, progress=report)
                self.after(0, lambda: self._apply_self_update(path, info))
            except Exception as error:
                write_log(traceback.format_exc())
                self.after(0, lambda: self._self_update_failed(str(error)))

        threading.Thread(target=run, daemon=True).start()

    def _note_download(self, message: str) -> None:
        self._touch('launcher-update', message)
        if self.step == 'update':
            self.update_status.set(message)

    def _apply_self_update(self, path: pathlib.Path, info: dict) -> None:
        self.update_bar['value'] = 90
        self.update_status.set(f'Installing v{info["version"]} and restarting…')
        self._touch('launcher-update', f'Installing v{info["version"]} and restarting…')
        try:
            self.withdraw()  # hide first; wscript swaps the EXE after we exit
            apply_and_restart(path)
        except Exception as error:
            write_log(traceback.format_exc())
            self.deiconify()
            self._self_update_failed(str(error))

    def _self_update_failed(self, error: str) -> None:
        self.update_bar['value'] = 0
        message = 'Could not install the update: ' + error + ' Copy the log and send it to Jimbob. You can keep using this launcher.'
        self.update_status.set(message)
        self._finish(message, 'launcher-update')
        self._update_yes.configure(state='normal')
        self._update_no.configure(state='normal')

    def _detect(self) -> None:
        self._touch('game-folder', 'Looking for your Happy Wheels folder…')

        def run():
            try:
                found = find_happy_wheels()
                self.after(0, lambda: self._detect_done(found, ''))
            except Exception as error:
                write_log(traceback.format_exc())
                self.after(0, lambda: self._detect_done(None, str(error)))

        threading.Thread(target=run, daemon=True).start()

    def _detect_done(self, found, error: str) -> None:
        if error:
            self.game_status.set('Could not scan for Happy Wheels: ' + error)
            self._finish('Could not scan for Happy Wheels: ' + error, 'game-folder')
        else:
            self.game_path.set(str(found) if found else '')
            self.game_status.set('Found your Steam Happy Wheels folder.' if found else 'We could not find it automatically.')
            self._finish('Found your Happy Wheels folder.' if found else 'Happy Wheels was not found automatically.', 'game-folder')
        self.refresh_library()  # catalog fetch doesn't need the game path, but badges do

    def _installed_mods_dir(self) -> pathlib.Path | None:
        path = self.game_path.get()
        if not path:
            return None
        return pathlib.Path(path) / 'mods'

    def refresh_library(self) -> None:
        self.build_status=''
        self.store_status.set('Checking the online mod library…')
        self._touch('library', 'Checking the online mod library…')
        installed = self._installed_mods_dir()

        def run():
            try:
                # Compare the GitHub catalog against whatever is already in
                # Happy Wheels\mods so we can badge New / Update / Up to date.
                catalog = sync_mods(
                    self.catalog_url,
                    bundled=project_root() / 'mods',
                    installed=installed,
                    progress=lambda message: self.after(0, lambda m=message: self._library_note(m)),
                )
                from build_compat import inspect_build, recovery_dir
                game = installed.parent if installed else pathlib.Path(self.game_path.get())
                try:
                    if (recovery_dir(game)/'pending.json').exists():
                        raise ValueError('Interrupted install. Press Install to recover.')
                    check = inspect_build(game)
                    for mod in catalog:
                        minimum = (check['mods'] or {}).get(mod['id'])
                        mod['incompatible'] = check['mods'] is not None and (not minimum or all(is_newer(minimum,mod.get(k)) for k in ('version','installed_version')))
                        mod['compat'] = 'Not verified' if mod['incompatible'] else ('Requires v'+minimum if minimum else 'Verified build')
                    self.build_status = 'Happy Wheels '+check['version']+(' · Loader installed' if check['patched'] else ' · Original game')
                except Exception as error:
                    self.build_status = str(error)
                    for mod in catalog: mod['compat']='Unchecked'
                self.after(0, lambda: self._library_ready(catalog))
            except Exception as error:
                write_log(traceback.format_exc())
                self.after(0, lambda reason=str(error): self._library_ready([], reason))

        threading.Thread(target=run, daemon=True).start()

    def _library_note(self, message: str) -> None:
        self.store_status.set(message)
        self._touch('library', message)

    def _library_ready(self, catalog: list[dict], error: str = '') -> None:
        if error:
            message = 'Could not check the online library: ' + error
        elif any(mod.get('status') in ('new', 'update') for mod in catalog):
            message = 'Found new or updated mods. They will be copied when you press Install.'
        elif catalog:
            message = 'Mod library is up to date.'
        else:
            message = 'No mods were found online or in this launcher.'
        self.store_status.set(getattr(self,'build_status','')+'  '+message)
        self._finish(message, 'library')
        self._render_mods(catalog)

    def _render_mods(self, catalog: list[dict]) -> None:
        for child in self.mod_list.winfo_children():
            child.destroy()
        self.mod_vars = []  # (catalog entry, checkbox) — start_install reads this
        if not catalog:
            tk.Label(self.mod_list, text='No mods were found.', fg='#9aa79e', bg=STEEL, font=('Georgia', 11)).pack(anchor='w')
            return
        for mod in catalog:
            parked = pathlib.Path(self.game_path.get())/'mods'/'.disabled'/mod['id']
            chosen = tk.BooleanVar(value=not parked.exists() and not mod.get('incompatible'))
            self.mod_vars.append((mod, chosen))
            card = tk.Frame(self.mod_list, bg=CARD, highlightbackground=LINE, highlightthickness=1, padx=14, pady=8)
            card.pack(fill='x', pady=(0, 8))
            tk.Checkbutton(
                card, variable=chosen, bg=CARD, activebackground=CARD, selectcolor=PATH_BG,
                fg=CORAL, activeforeground=CORAL, highlightthickness=0,
            ).pack(side='left', padx=(0, 12))
            body = tk.Frame(card, bg=CARD)
            body.pack(side='left', fill='x', expand=True)
            title = mod['name'] + (f'  ·  v{mod["version"]}' if mod.get('version') else '')
            title += '  ·  '+mod.get('compat','Unchecked')
            tk.Label(body, text=title, fg=INK, bg=CARD, font=('Georgia', 14, 'bold')).pack(anchor='w')
            if mod.get('badge'):
                tk.Label(body, text=mod['badge'], fg=CORAL if mod.get('status') in ('new', 'update') else MINT, bg=CARD, font=('Georgia', 10, 'bold')).pack(anchor='w')
            extra = (mod.get('description') or '') + (('  ·  ' + mod['author']) if mod.get('author') else '')
            if extra.strip():
                tk.Label(body, text=extra, fg=MUTED, bg=CARD, font=('Georgia', 11), wraplength=520, justify='left').pack(anchor='w')

    def browse_game(self) -> None:
        initial = self.game_path.get() or str(pathlib.Path.home())
        path = filedialog.askdirectory(parent=self, title='Select the Happy Wheels folder', initialdir=initial)
        if not path:
            return
        self.game_path.set(path)
        if looks_like_game(pathlib.Path(path)):
            self.game_status.set('Using the folder you chose.')
            self.refresh_library()
        else:
            self.game_status.set('That folder does not look like Happy Wheels. Choose the one with Happy Wheels.exe.')

    def go_mods(self) -> None:
        path = self.game_path.get()
        if not path or not looks_like_game(pathlib.Path(path)):
            self.game_status.set('Choose the folder that contains Happy Wheels.exe.')
            return
        self.refresh_library()
        self.show('mods')

    def start_install(self) -> None:
        source = self.game_path.get()
        mods = [mod['id'] for mod, chosen in self.mod_vars if chosen.get()]
        self.install_status.set('Starting…')
        self._touch('install', 'Starting the install…')
        self.bar['value'] = 4
        self.show('install')

        def run():
            try:
                # packager.install is the whole patch: verify Steam files, copy
                # selected mods, rewrite app.asar, fix the EXE hash.
                game = install(
                    pathlib.Path(source),
                    enabled_ids=mods,
                    progress=lambda percent, message: self.after(0, lambda p=percent, m=message: self._progress(p, m)),
                )
                self.after(0, lambda: self._install_done(True, '', str(game)))
            except Exception as error:
                write_log(traceback.format_exc())
                self.after(0, lambda reason=str(error): self._install_done(False, reason, source))

        threading.Thread(target=run, daemon=True).start()

    def _progress(self, percent: int, message: str) -> None:
        self.bar['value'] = percent
        self.install_status.set(message)
        self._touch('install', message)

    def _install_done(self, ok: bool, error: str, dest: str) -> None:
        if not ok:
            message = (error or 'Install failed.') + ' Copy the log and send it to Jimbob.'
            self.install_status.set(message)
            self._finish(message, 'install')
            return
        self.done_path.set(dest)
        self._finish('Install finished.', 'install')
        self.show('done')

    def play(self) -> None:
        exe = pathlib.Path(self.game_path.get()) / 'Happy Wheels.exe'
        if exe.exists():
            subprocess.Popen([str(exe)], cwd=str(exe.parent))

    def open_folder(self) -> None:
        folder = pathlib.Path(self.game_path.get())
        if folder.exists():
            os.startfile(folder)  # type: ignore[attr-defined]  # Windows Explorer; not on posix


def main() -> None:
    try:
        if sys.platform == 'win32':
            try:
                from ctypes import windll
                windll.shcore.SetProcessDpiAwareness(1)  # otherwise Tk is blurry on scaled displays
            except Exception:
                pass
        app = Launcher()
        app.mainloop()
    except Exception:
        write_log(traceback.format_exc())
        raise


if __name__ == '__main__':
    sys.excepthook = lambda *_args: write_log(traceback.format_exc())
    main()
