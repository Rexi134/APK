#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
REXI TERMINAL — Android APK
- Real PTY shell (all commands work: pip, python, apt, ls, cd, etc.)
- 24/7 background foreground-service so scripts keep running after closing app
- Files tab: browse, edit, rename, delete, create
"""

import os
import pty
import select
import signal
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

# -------- Android bridge (optional jnius) --------
try:
    from jnius import autoclass, cast
    from android import mActivity
    ANDROID = True
except Exception:
    ANDROID = False

# ---- Paths / colors ----
ROOT = "/sdcard" if os.path.exists("/sdcard") else str(Path.home())
BG     = (0.043, 0.059, 0.078, 1)
PANEL  = (0.067, 0.094, 0.129, 1)
BORDER = (0.114, 0.157, 0.204, 1)
TX     = (0.902, 0.929, 0.953, 1)
DIM    = (0.392, 0.455, 0.529, 1)
GREEN  = (0.239, 0.863, 0.592, 1)
ACCENT = (0.424, 0.435, 0.961, 1)
RED    = (1.0, 0.361, 0.467, 1)


def styled_btn(text, color=ACCENT):
    return Button(
        text=text,
        background_normal="",
        background_color=color,
        color=(1, 1, 1, 1),
        bold=True,
        size_hint_y=None,
        height=46,
    )


# ============================================================
#  BACKGROUND SERVICE HELPER (24/7 keep-alive)
# ============================================================

class BackgroundRunner:
    """Keeps a foreground notification + WAKE_LOCK so script keeps running."""

    def __init__(self):
        self.notif_id = 4201
        self.has_notif = False
        self.wake_lock = None
        self._acquire()

    def _acquire(self):
        if not ANDROID:
            return
        try:
            Context = autoclass("android.content.Context")
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            activity = PythonActivity.mActivity

            PowerManager = autoclass("android.os.PowerManager")
            pm = activity.getSystemService(Context.POWER_SERVICE)
            flags = PowerManager.PARTIAL_WAKE_LOCK
            self.wake_lock = pm.newWakeLock(flags, "RexiTerminal:Daemon")
            self.wake_lock.acquire()
        except Exception as e:
            print("[bg] wake_lock err:", e)

    def start_notification(self, title="REXI TERMINAL", text="Script running in background..."):
        if not ANDROID:
            return
        try:
            Context = autoclass("android.content.Context")
            NotificationManager = autoclass("android.app.NotificationManager")
            NotificationBuilder = autoclass("android.app.Notification$Builder")
            NotificationChannel = autoclass("android.app.NotificationChannel")
            BuildVersion = autoclass("android.os.Build$VERSION")
            PythonActivity = autoclass("org.kivy.android.PythonActivity")

            activity = PythonActivity.mActivity
            nm = activity.getSystemService(Context.NOTIFICATION_SERVICE)

            if BuildVersion.SDK_INT >= 26:
                channel = NotificationChannel(
                    "rexi_bg",
                    "REXI Background",
                    NotificationManager.IMPORTANCE_LOW,
                )
                nm.createNotificationChannel(channel)
                builder = NotificationBuilder(activity, "rexi_bg")
            else:
                builder = NotificationBuilder(activity)

            builder.setContentTitle(title)
            builder.setContentText(text)
            builder.setSmallIcon(activity.getApplicationInfo().icon)
            builder.setOngoing(True)
            builder.setAutoCancel(False)

            nm.notify(self.notif_id, builder.build())
            self.has_notif = True
        except Exception as e:
            print("[bg] notif err:", e)

    def update_notification(self, text):
        if not ANDROID:
            return
        try:
            self.start_notification("REXI TERMINAL", text)
        except Exception:
            pass

    def stop_notification(self):
        if not ANDROID:
            return
        try:
            Context = autoclass("android.content.Context")
            NotificationManager = autoclass("android.app.NotificationManager")
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            activity = PythonActivity.mActivity
            nm = activity.getSystemService(Context.NOTIFICATION_SERVICE)
            nm.cancel(self.notif_id)
            self.has_notif = False
        except Exception:
            pass

    def release(self):
        try:
            if self.wake_lock is not None and self.wake_lock.isHeld():
                self.wake_lock.release()
        except Exception:
            pass


BG_RUNNER = BackgroundRunner()


# ============================================================
#  PTY SHELL
# ============================================================

class PtyShell:
    def __init__(self, callback):
        self.callback = callback
        self.master_fd = None
        self.slave_fd = None
        self.pid = None
        self.running = False
        self.reader = None

    def start(self, cwd=ROOT):
        if self.running:
            return
        self.master_fd, self.slave_fd = pty.openpty()
        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        env["PS1"] = "\\u@rexi:\\w# "
        self.pid = os.fork()
        if self.pid == 0:
            # child
            os.close(self.master_fd)
            os.setsid()
            try:
                os.chdir(cwd)
            except Exception:
                pass
            os.dup2(self.slave_fd, 0)
            os.dup2(self.slave_fd, 1)
            os.dup2(self.slave_fd, 2)
            os.close(self.slave_fd)
            os.execvpe("/system/bin/sh", ["sh"], env)
            os._exit(0)
        else:
            os.close(self.slave_fd)
            self.slave_fd = None
            self.running = True
            self.reader = threading.Thread(target=self._read_loop, daemon=True)
            self.reader.start()

    def _read_loop(self):
        while self.running:
            try:
                r, _, _ = select.select([self.master_fd], [], [], 0.1)
                if self.master_fd in r:
                    data = os.read(self.master_fd, 4096)
                    if not data:
                        break
                    self.callback(data)
            except Exception:
                break
        self.running = False

    def write(self, data: bytes):
        if self.running and self.master_fd is not None:
            try:
                os.write(self.master_fd, data)
            except Exception:
                pass

    def stop(self):
        self.running = False
        try:
            if self.pid:
                os.kill(self.pid, signal.SIGTERM)
        except Exception:
            pass
        try:
            if self.master_fd is not None:
                os.close(self.master_fd)
        except Exception:
            pass


# ============================================================
#  TERMINAL TAB
# ============================================================

class TerminalTab(BoxLayout):
    def __init__(self, **kw):
        super().__init__(orientation="vertical", **kw)
        self.buffer = ""
        self._build_ui()
        self.shell = PtyShell(self._on_data)

    def _build_ui(self):
        self.scroll = ScrollView()
        self.out = Label(
            text="",
            markup=False,
            size_hint_y=None,
            halign="left",
            valign="top",
            color=TX,
            font_name="RobotoMono-Regular",
            padding=(8, 8),
        )
        self.out.bind(texture_size=self._grow)
        self.scroll.add_widget(self.out)
        self.add_widget(self.scroll)

        row = BoxLayout(size_hint_y=None, height=48, padding=6, spacing=6)
        self.cmd = TextInput(
            hint_text="type command + Enter (e.g. pip install requests, python Cud.py)",
            multiline=False,
            background_color=PANEL,
            foreground_color=TX,
            cursor_color=GREEN,
            write_tab=False,
        )
        self.cmd.bind(on_text_validate=self._on_enter)
        send_btn = styled_btn("RUN")
        send_btn.size_hint_x = None
        send_btn.width = 80
        send_btn.bind(on_release=lambda *_: self._on_enter(None))
        clear_btn = styled_btn("CLR", PANEL)
        clear_btn.size_hint_x = None
        clear_btn.width = 70
        clear_btn.bind(on_release=lambda *_: self._clear())
        row.add_widget(self.cmd)
        row.add_widget(send_btn)
        row.add_widget(clear_btn)
        self.add_widget(row)

    def _grow(self, inst, val):
        inst.height = max(val[1], self.scroll.height)
        inst.width = max(val[0], self.scroll.width)

    def _on_data(self, data: bytes):
        try:
            txt = data.decode("utf-8", errors="ignore")
        except Exception:
            txt = str(data)
        Clock.schedule_once(lambda dt: self._append(txt))

    def _append(self, txt):
        self.buffer += txt
        # cap at 40k chars
        if len(self.buffer) > 40000:
            self.buffer = self.buffer[-40000:]
        self.out.text = self.buffer
        self.scroll.scroll_y = 0

    def _clear(self):
        self.buffer = ""
        self.out.text = ""

    def _on_enter(self, _inst):
        text = self.cmd.text
        self.cmd.text = ""
        if not self.shell.running:
            self.shell.start()
            Clock.schedule_once(lambda dt: self.shell.write(b"\n"), 0.3)
        if text:
            BG_RUNNER.start_notification("REXI TERMINAL", f"Running: {text[:60]}")
            BG_RUNNER.update_notification(f"Running: {text[:60]}")
            self.shell.write((text + "\n").encode("utf-8"))

    def start_shell(self):
        if not self.shell.running:
            self.shell.start()


# ============================================================
#  FILES TAB
# ============================================================

class FilesTab(BoxLayout):
    def __init__(self, **kw):
        super().__init__(orientation="vertical", **kw)
        self.current_dir = ROOT
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        top = BoxLayout(size_hint_y=None, height=46, padding=6, spacing=6)
        self.path_lbl = Label(text=self.current_dir, color=DIM, halign="left")
        self.path_lbl.bind(size=lambda *_: setattr(self.path_lbl, "text_size", self.path_lbl.size))
        up_btn = styled_btn("UP", PANEL)
        up_btn.size_hint_x = None
        up_btn.width = 60
        up_btn.bind(on_release=lambda *_: self.go_up())
        mk_btn = styled_btn("+", GREEN)
        mk_btn.size_hint_x = None
        mk_btn.width = 46
        mk_btn.bind(on_release=lambda *_: self.new_file_popup())
        top.add_widget(self.path_lbl)
        top.add_widget(up_btn)
        top.add_widget(mk_btn)
        self.add_widget(top)

        self.scroll = ScrollView()
        self.list = BoxLayout(orientation="vertical", size_hint_y=None, spacing=2, padding=4)
        self.list.bind(minimum_height=self.list.setter("height"))
        self.scroll.add_widget(self.list)
        self.add_widget(self.scroll)

    def refresh(self):
        self.list.clear_widgets()
        self.path_lbl.text = self.current_dir
        try:
            entries = sorted(os.listdir(self.current_dir))
        except Exception as e:
            self.list.add_widget(Label(text=f"err: {e}", color=RED, size_hint_y=None, height=40))
            return

        for name in entries:
            full = os.path.join(self.current_dir, name)
            is_dir = os.path.isdir(full)
            row = BoxLayout(size_hint_y=None, height=46, spacing=4)
            icon = "📁" if is_dir else "📄"
            b = Button(
                text=f"{icon}  {name}",
                background_normal="",
                background_color=PANEL,
                color=TX,
                halign="left",
                size_hint_x=0.55,
            )
            b.bind(size=lambda inst, *_: setattr(inst, "text_size", (inst.width - 10, None)))
            b.bind(on_release=lambda inst, n=name, d=is_dir: self.on_click(n, d))
            row.add_widget(b)

            ren = styled_btn("REN", PANEL)
            ren.size_hint_x = 0.15
            ren.bind(on_release=lambda *_, n=name: self.rename_popup(n))
            ed = styled_btn("EDIT", ACCENT if not is_dir else PANEL)
            ed.size_hint_x = 0.15
            ed.bind(on_release=lambda *_, n=name: self.edit_popup(n) if not is_dir else None)
            dl = styled_btn("DEL", RED)
            dl.size_hint_x = 0.15
            dl.bind(on_release=lambda *_, n=name: self.delete_confirm(n))
            row.add_widget(ren)
            row.add_widget(ed)
            row.add_widget(dl)
            self.list.add_widget(row)

    def on_click(self, name, is_dir):
        full = os.path.join(self.current_dir, name)
        if is_dir:
            self.current_dir = full
            self.refresh()
        else:
            self.edit_popup(name)

    def go_up(self):
        parent = os.path.dirname(self.current_dir)
        if parent and parent != self.current_dir:
            self.current_dir = parent
            self.refresh()

    def new_file_popup(self):
        box = BoxLayout(orientation="vertical", padding=10, spacing=10)
        name_in = TextInput(hint_text="file name", multiline=False)
        body_in = TextInput(hint_text="content", multiline=True)
        btns = BoxLayout(size_hint_y=None, height=46, spacing=8)
        ok = styled_btn("CREATE", GREEN)
        cancel = styled_btn("CANCEL", PANEL)
        btns.add_widget(ok)
        btns.add_widget(cancel)
        box.add_widget(name_in)
        box.add_widget(body_in)
        box.add_widget(btns)
        pop = Popup(title="New File", content=box, size_hint=(0.9, 0.7))

        def _create(*_):
            n = name_in.text.strip()
            if n:
                try:
                    with open(os.path.join(self.current_dir, n), "w") as f:
                        f.write(body_in.text)
                except Exception:
                    pass
            pop.dismiss()
            self.refresh()

        ok.bind(on_release=_create)
        cancel.bind(on_release=lambda *_: pop.dismiss())
        pop.open()

    def rename_popup(self, name):
        box = BoxLayout(orientation="vertical", padding=10, spacing=10)
        new_in = TextInput(text=name, multiline=False)
        btns = BoxLayout(size_hint_y=None, height=46, spacing=8)
        ok = styled_btn("RENAME", GREEN)
        cancel = styled_btn("CANCEL", PANEL)
        btns.add_widget(ok)
        btns.add_widget(cancel)
        box.add_widget(new_in)
        box.add_widget(btns)
        pop = Popup(title=f"Rename {name}", content=box, size_hint=(0.85, 0.4))

        def _rename(*_):
            new = new_in.text.strip()
            if new:
                try:
                    os.rename(os.path.join(self.current_dir, name),
                              os.path.join(self.current_dir, new))
                except Exception:
                    pass
            pop.dismiss()
            self.refresh()

        ok.bind(on_release=_rename)
        cancel.bind(on_release=lambda *_: pop.dismiss())
        pop.open()

    def delete_confirm(self, name):
        box = BoxLayout(orientation="vertical", padding=10, spacing=10)
        lbl = Label(text=f"Delete '{name}'?", color=TX)
        btns = BoxLayout(size_hint_y=None, height=46, spacing=8)
        yes = styled_btn("DELETE", RED)
        no = styled_btn("CANCEL", PANEL)
        btns.add_widget(yes)
        btns.add_widget(no)
        box.add_widget(lbl)
        box.add_widget(btns)
        pop = Popup(title="Confirm", content=box, size_hint=(0.85, 0.35))

        def _del(*_):
            full = os.path.join(self.current_dir, name)
            try:
                if os.path.isdir(full):
                    shutil.rmtree(full)
                else:
                    os.remove(full)
            except Exception:
                pass
            pop.dismiss()
            self.refresh()

        yes.bind(on_release=_del)
        no.bind(on_release=lambda *_: pop.dismiss())
        pop.open()

    def edit_popup(self, name):
        full = os.path.join(self.current_dir, name)
        try:
            with open(full, "r", errors="ignore") as f:
                content = f.read()
        except Exception:
            content = ""
        box = BoxLayout(orientation="vertical", padding=10, spacing=10)
        editor = TextInput(text=content, multiline=True)
        btns = BoxLayout(size_hint_y=None, height=46, spacing=8)
        save = styled_btn("SAVE", GREEN)
        cancel = styled_btn("CANCEL", PANEL)
        btns.add_widget(save)
        btns.add_widget(cancel)
        box.add_widget(editor)
        box.add_widget(btns)
        pop = Popup(title=name, content=box, size_hint=(0.95, 0.85))

        def _save(*_):
            try:
                with open(full, "w") as f:
                    f.write(editor.text)
            except Exception:
                pass
            pop.dismiss()

        save.bind(on_release=_save)
        cancel.bind(on_release=lambda *_: pop.dismiss())
        pop.open()


# ============================================================
#  ROOT
# ============================================================

class RexiRoot(BoxLayout):
    def __init__(self, **kw):
        super().__init__(orientation="vertical", **kw)
        with self.canvas.before:
            Color(*BG)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._upd, size=self._upd)

        # header
        hdr = BoxLayout(size_hint_y=None, height=54, padding=(14, 8))
        title = Label(text="REXI TERMINAL", color=GREEN, bold=True, font_size="18sp",
                      halign="left", valign="middle")
        title.bind(size=lambda i, *_: setattr(i, "text_size", i.size))
        hdr.add_widget(title)
        self.add_widget(hdr)

        # content
        self.content = BoxLayout(orientation="vertical")
        self.add_widget(self.content)

        # bottom tabs
        tabs = BoxLayout(size_hint_y=None, height=56, spacing=1)
        self.tab_term = Button(text="Terminal", background_normal="",
                               background_color=ACCENT, color=(1, 1, 1, 1), bold=True)
        self.tab_files = Button(text="Files", background_normal="",
                                background_color=PANEL, color=(1, 1, 1, 1), bold=True)
        self.tab_term.bind(on_release=lambda *_: self.show("terminal"))
        self.tab_files.bind(on_release=lambda *_: self.show("files"))
        tabs.add_widget(self.tab_term)
        tabs.add_widget(self.tab_files)
        self.add_widget(tabs)

        self.term_view = TerminalTab()
        self.files_view = FilesTab()
        self.show("terminal")

    def _upd(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size

    def show(self, name):
        self.content.clear_widgets()
        if name == "terminal":
            self.content.add_widget(self.term_view)
            self.tab_term.background_color = ACCENT
            self.tab_files.background_color = PANEL
        else:
            self.files_view.refresh()
            self.content.add_widget(self.files_view)
            self.tab_term.background_color = PANEL
            self.tab_files.background_color = ACCENT


class RexiTerminalApp(App):
    def build(self):
        Window.clearcolor = BG
        self.title = "REXI TERMINAL"
        root = RexiRoot()
        # auto-start shell immediately
        Clock.schedule_once(lambda dt: root.term_view.start_shell(), 0.4)
        return root

    def on_pause(self):
        # keep running in background
        return True

    def on_stop(self):
        try:
            BG_RUNNER.stop_notification()
            BG_RUNNER.release()
        except Exception:
            pass


if __name__ == "__main__":
    RexiTerminalApp().run()
