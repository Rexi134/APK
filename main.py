"""
REXI TERMINAL — Android APK
Bottom tabs: Terminal | Files
Terminal: real shell execution (popen, streams live)
Files: upload / edit / delete / rename / open folder
"""

import os
import shlex
import subprocess
import threading
import time
from pathlib import Path

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle
from kivy.properties import StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

# ---- Android / Termux paths ----
if os.path.exists("/sdcard"):
    ROOT = "/sdcard"
else:
    ROOT = str(Path.home())

BG = (0.043, 0.059, 0.078, 1)
PANEL = (0.067, 0.094, 0.129, 1)
BORDER = (0.114, 0.157, 0.204, 1)
TX = (0.902, 0.929, 0.953, 1)
DIM = (0.392, 0.455, 0.529, 1)
GREEN = (0.239, 0.863, 0.592, 1)
ACCENT = (0.424, 0.435, 0.961, 1)
RED = (1.0, 0.361, 0.467, 1)


def styled_btn(text, color=ACCENT, h=(None, 46)):
    b = Button(
        text=text,
        background_normal="",
        background_color=color,
        color=(1, 1, 1, 1),
        bold=True,
        size_hint_y=None,
        height=46,
    )
    return b


class TerminalTab(BoxLayout):
    def __init__(self, **kw):
        super().__init__(orientation="vertical", **kw)
        self.cwd = ROOT
        self.proc = None
        self._build_ui()

    def _build_ui(self):
        # Output area
        self.scroll = ScrollView()
        self.out = Label(
            text="[color=3ddc97][REXI][/color] Terminal ready.\n"
                 "Working dir: " + self.cwd + "\n",
            markup=True,
            size_hint_y=None,
            halign="left",
            valign="top",
            color=TX,
            font_name="RobotoMono-Regular",
            padding=(10, 10),
        )
        self.out.bind(texture_size=self._grow_out)
        self.scroll.add_widget(self.out)
        self.add_widget(self.scroll)

        # Command row
        row = BoxLayout(size_hint_y=None, height=48, padding=6, spacing=6)
        self.cmd = TextInput(
            hint_text="python Cud.py  /  ls -la  /  cd /sdcard",
            multiline=False,
            background_color=PANEL,
            foreground_color=TX,
            cursor_color=GREEN,
        )
        run_btn = styled_btn("RUN")
        run_btn.size_hint_x = None
        run_btn.width = 80
        run_btn.bind(on_release=lambda *_: self.run_cmd())
        stop_btn = styled_btn("STOP", RED)
        stop_btn.size_hint_x = None
        stop_btn.width = 80
        stop_btn.bind(on_release=lambda *_: self.stop_cmd())
        row.add_widget(self.cmd)
        row.add_widget(run_btn)
        row.add_widget(stop_btn)
        self.add_widget(row)

    def _grow_out(self, instance, value):
        instance.height = max(value[1], self.scroll.height)
        instance.width = max(value[0], self.scroll.width)

    def _append(self, text):
        Clock.schedule_once(lambda dt: self._do_append(text))

    def _do_append(self, text):
        cur = self.out.text
        self.out.text = cur + text
        self.scroll.scroll_y = 0

    def run_cmd(self):
        cmd = self.cmd.text.strip()
        self.cmd.text = ""
        if not cmd:
            return
        self._append(f"\n[color=6c6ff5]$ {cmd}[/color]\n")

        def _run():
            try:
                if cmd.startswith("cd "):
                    target = cmd[3:].strip()
                    newdir = os.path.expanduser(target)
                    if not os.path.isabs(newdir):
                        newdir = os.path.join(self.cwd, newdir)
                    if os.path.isdir(newdir):
                        self.cwd = newdir
                        self._append(f"[color=3ddc97]cwd → {self.cwd}[/color]\n")
                    else:
                        self._append(f"[color=ff5c77]no such dir: {target}[/color]\n")
                    return

                self.proc = subprocess.Popen(
                    cmd,
                    shell=True,
                    cwd=self.cwd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                for line in self.proc.stdout:
                    self._append(line)
                self.proc.wait()
                self._append(f"[color=647487]exit {self.proc.returncode}[/color]\n")
            except Exception as e:
                self._append(f"[color=ff5c77]err: {e}[/color]\n")

        threading.Thread(target=_run, daemon=True).start()

    def stop_cmd(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self._append("[color=ff5c77]terminated[/color]\n")
            except Exception:
                pass


class FilesTab(BoxLayout):
    def __init__(self, **kw):
        super().__init__(orientation="vertical", **kw)
        self.current_dir = ROOT
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        top = BoxLayout(size_hint_y=None, height=44, padding=6, spacing=6)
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
                except Exception as e:
                    print("create err", e)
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
                except Exception as e:
                    print("rename err", e)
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
                    import shutil
                    shutil.rmtree(full)
                else:
                    os.remove(full)
            except Exception as e:
                print("del err", e)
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
            except Exception as e:
                print("save err", e)
            pop.dismiss()

        save.bind(on_release=_save)
        cancel.bind(on_release=lambda *_: pop.dismiss())
        pop.open()


class RexiRoot(BoxLayout):
    def __init__(self, **kw):
        super().__init__(orientation="vertical", **kw)
        with self.canvas.before:
            Color(*BG)
            self._bg = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._update_bg, size=self._update_bg)

        # content holder
        self.content = BoxLayout(orientation="vertical")
        self.add_widget(self.content)

        # bottom tabs
        tabs = BoxLayout(size_hint_y=None, height=56, spacing=1)
        self.tab_term = self._tab_btn("Terminal", True)
        self.tab_files = self._tab_btn("Files", False)
        self.tab_term.bind(on_release=lambda *_: self.show("terminal"))
        self.tab_files.bind(on_release=lambda *_: self.show("files"))
        tabs.add_widget(self.tab_term)
        tabs.add_widget(self.tab_files)
        self.add_widget(tabs)

        self.term_view = TerminalTab()
        self.files_view = FilesTab()
        self.current = None
        self.show("terminal")

    def _update_bg(self, *args):
        self._bg.pos = self.pos
        self._bg.size = self.size

    def _tab_btn(self, text, active):
        b = Button(
            text=text,
            background_normal="",
            background_color=ACCENT if active else PANEL,
            color=(1, 1, 1, 1),
            bold=True,
        )
        return b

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
        self.current = name


class RexiTerminalApp(App):
    def build(self):
        Window.clearcolor = BG
        self.title = "REXI TERMINAL"
        return RexiRoot()


if __name__ == "__main__":
    RexiTerminalApp().run()