#!/usr/bin/env python3
"""UEFI Settings: find this computer's BIOS and change what it allows."""
import json
import os
import subprocess
import sys
import tempfile
import threading

from uefi_core import RISKY, Firmware, FirmwareError

HELPER = os.environ.get("UEFI_SETTINGS_HELPER", "")
HELP = """UEFI Settings

  uefi-settings            open the window
  uefi-settings --demo     open the window on a pretend computer, to practice
  uefi-settings --report   print what was found, changing nothing
"""

if "--help" in sys.argv:
    print(HELP)
    sys.exit()
if "--report" in sys.argv:
    print(Firmware().report(), end="")
    sys.exit()

import gi  # noqa: E402
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402


class Window(Gtk.ApplicationWindow):
    def __init__(self, app, fw, demo):
        super().__init__(application=app, title="UEFI Settings" + (", practice" if demo else ""))
        self.fw, self.demo, self.hidden = fw, demo, {}
        self.busy = False
        self.set_default_size(800, 600)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, border_width=10)
        self.add(box)
        self.store = Gtk.ListStore(str, str, str, object)
        self.view = Gtk.TreeView(model=self.store)
        self.view.get_accessible().set_name("Firmware settings. Press Enter to change one.")
        self.view.set_search_column(0)
        for i, title in enumerate(("Setting", "Value", "Can change")):
            self.view.append_column(Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=i))
        self.view.connect("row-activated", lambda *_: self.change())
        sw = Gtk.ScrolledWindow(vexpand=True)
        sw.add(self.view)
        box.pack_start(sw, True, True, 0)
        buttons = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6)
        self.buttons = buttons
        for text, fn in (("_Change", self.change), ("_Refresh", self.refresh),
                         ("_Undo last change", self.undo),
                         ("Read _hidden values", self.read_hidden),
                         ("_Save report", self.save_report)):
            b = Gtk.Button(label=text, use_underline=True)
            b.connect("clicked", lambda _b, f=fn: f())
            child = Gtk.FlowBoxChild(can_focus=False)
            child.add(b)
            buttons.add(child)
        box.pack_start(buttons, False, False, 0)
        self.status = Gtk.Label(xalign=0, wrap=True, selectable=True)
        box.pack_start(self.status, False, False, 0)
        self.connect("key-press-event", self.on_key)
        self.refresh()
        self.view.grab_focus()

    def on_key(self, _w, ev):
        if ev.keyval == 0xFFC2:     # F5
            self.refresh()
            return True
        return False

    # ----- list -----
    def refresh(self):
        fw = self.fw
        path, _ = self.view.get_cursor()
        self.store.clear()

        def row(name, value, kind=None, data=None):
            self.store.append([name, value, "Yes" if kind else "No", (kind, data)])
        for k, v in fw.detect():
            row(k, v)
        if fw.is_uefi():
            row("Started from", fw.boot_name(fw.boot_current()))
            order = fw.boot_order()
            row("Boot order", "; ".join(fw.boot_name(n) for n in order) or "Empty",
                "order" if len(order) > 1 else None)
            row("Next start only, boot from", fw.boot_name(fw.boot_next()),
                "next" if fw.boot_entries() else None)
            t = fw.timeout()
            row("Firmware wait time", "Not available" if t is None else f"{t} seconds",
                None if t is None else "timeout")
            row("Open BIOS setup at next restart",
                ("Yes" if fw.setup_requested() else "No") if fw.setup_supported()
                else "Not supported", "setup" if fw.setup_supported() else None)
        for a in fw.attributes():
            if not a["readable"]:
                a["value"] = self.hidden.get((a["device"], a["name"]), "")
            known = a["readable"] or (a["device"], a["name"]) in self.hidden
            row(a["label"], a["value"] if known else "Hidden. Use Read hidden values",
                "attr" if a["writable"] and known else None, a)
        if path and path.get_indices()[0] < len(self.store):
            self.view.set_cursor(path)
        elif len(self.store):
            self.view.set_cursor(Gtk.TreePath.new_first())
        self.status.set_text(f"{len(self.store)} items. Items marked Yes can be changed.")

    # ----- dialogs -----
    def message(self, text, kind=Gtk.MessageType.INFO, ask=False):
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=kind, text=text,
                              buttons=Gtk.ButtonsType.YES_NO if ask else Gtk.ButtonsType.OK)
        if ask:
            d.set_default_response(Gtk.ResponseType.NO)
        r = d.run()
        d.destroy()
        return r == Gtk.ResponseType.YES

    def dialog(self, title, label, widget, extra=None):
        """Show one control with OK and Cancel. True means OK."""
        d = Gtk.Dialog(title=title, transient_for=self, modal=True)
        d.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_OK", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        c = d.get_content_area()
        c.set_spacing(8)
        c.set_border_width(10)
        lab = Gtk.Label(label=label, xalign=0, wrap=True, mnemonic_widget=widget)
        c.add(lab)
        c.add(widget)
        for w in extra or []:
            c.add(w)
        if isinstance(widget, Gtk.Entry):
            widget.set_activates_default(True)
        c.show_all()
        widget.grab_focus()
        ok = d.run() == Gtk.ResponseType.OK
        return ok, d

    def choose(self, title, label, options, current):
        combo = Gtk.ComboBoxText()
        for key, text in options:
            combo.append(key, text)
        combo.set_active_id(current)
        ok, d = self.dialog(title, label, combo)
        got = combo.get_active_id()
        d.destroy()
        return got if ok else None

    def enter(self, title, label, text="", secret=False):
        e = Gtk.Entry(text=text, visibility=not secret)
        ok, d = self.dialog(title, label, e)
        got = e.get_text()
        d.destroy()
        return got if ok else None

    def choose_order(self):
        store = Gtk.ListStore(str, str)
        for n in self.fw.boot_order():
            store.append([self.fw.boot_name(n), n])
        view = Gtk.TreeView(model=store)
        view.append_column(Gtk.TreeViewColumn("Boot entry", Gtk.CellRendererText(), text=0))
        view.get_accessible().set_name("Boot order, first one starts first")
        view.set_cursor(Gtk.TreePath.new_first())
        said = Gtk.Label(xalign=0, selectable=True)

        def move(step):
            path, _ = view.get_cursor()
            if not path:
                return
            i = path.get_indices()[0]
            j = i + step
            if not 0 <= j < len(store):
                said.set_text("Already at the end.")
                return
            store.swap(store.get_iter(i), store.get_iter(j))
            view.set_cursor(Gtk.TreePath(j))
            said.set_text(f"{store[j][0]} is now number {j + 1} of {len(store)}.")
        up = Gtk.Button(label="Move _up", use_underline=True)
        down = Gtk.Button(label="Move _down", use_underline=True)
        up.connect("clicked", lambda _b: move(-1))
        down.connect("clicked", lambda _b: move(1))
        ok, d = self.dialog("Boot order", "The first entry starts first.", view,
                            [up, down, said])
        got = ",".join(r[1] for r in store)
        d.destroy()
        return got if ok else None

    # ----- changes -----
    def change(self):
        if self.busy:
            return
        model, it = self.view.get_selection().get_selected()
        if it is None:
            return
        name, _value, _c, (kind, a) = model[it]
        fw, pw = self.fw, ""
        if not kind:
            self.message(f"{name} cannot be changed from here.")
            return
        if kind == "order":
            v = self.choose_order()
            old, job = ",".join(fw.boot_order()), ["boot-order", v]
            warn = "A wrong boot order can start a different system."
            shown = "; ".join(fw.boot_name(n) for n in (v or "").split(","))
        elif kind == "next":
            old = fw.boot_next() or "none"
            v = self.choose(name, "Start from this once:",
                            [("none", "Not set")] + [(n, fw.boot_name(n))
                                                     for n in fw.boot_entries()], old)
            job, warn, shown = ["boot-next", v], "", "Not set" if v == "none" else fw.boot_name(v)
        elif kind == "timeout":
            old = str(fw.timeout())
            v = self.enter(name, "Seconds, 0 to 300:", old)
            job, shown = ["timeout", v], f"{v} seconds"
            warn = "Your system's own start menu may use a different wait time."
        elif kind == "setup":
            old = "on" if fw.setup_requested() else "off"
            v = self.choose(name, "Open BIOS setup at next restart:",
                            [("on", "Yes"), ("off", "No")], old)
            job, shown = ["open-setup", v], "Yes" if v == "on" else "No"
            warn = ("The BIOS setup screen does not talk. A screen reader cannot run there, "
                    "so you may need sighted help.") if v == "on" else ""
        else:
            old = a["value"]
            if a["choices"]:
                v = self.choose(name, name + ":", [(c, c) for c in a["choices"]], old)
            else:
                lim = ", ".join(f"{k.replace('_', ' ')} {x}" for k, x in a["limits"].items() if x)
                v = self.enter(name, f"{name}{' (' + lim + ')' if lim else ''}:", old)
            job, shown = ["attribute", a["device"], a["name"], v], v
            warn = ("This kind of setting can stop the computer from starting, or lock "
                    "devices. Be sure before you go on.") if RISKY.search(a["name"]) else ""
        if v is None or v == old:
            self.status.set_text("Nothing changed.")
            return
        if kind == "attr":
            try:
                fw.check_value(a, v)
            except FirmwareError as e:
                self.message(str(e), Gtk.MessageType.ERROR)
                return
            if fw.password_set(a["device"]):
                pw = self.enter("BIOS password", "BIOS administrator password:", secret=True)
                if pw is None:
                    return
        if not self.message(f"Change {name} to: {shown}?\n\n{warn}".strip(),
                            Gtk.MessageType.WARNING if warn else Gtk.MessageType.QUESTION, True):
            self.status.set_text("Nothing changed.")
            return

        def done(_out):
            self.hidden.pop((a["device"], a["name"]), None) if a else None
            self.refresh()
            self.status.set_text(f"{name} changed. ")
            self.message(f"{name} changed. Some changes start working after a restart.")
        self.run(job, pw, done)

    def undo(self):
        pw = ""
        if any(self.fw.password_set(d) for d in self.fw.devices()):
            pw = self.enter("BIOS password", "BIOS administrator password:", secret=True)
            if pw is None:
                return
        if self.message("Undo the last change made with this program?",
                        Gtk.MessageType.QUESTION, True):
            self.run(["undo"], pw, lambda _o: (self.hidden.clear(), self.refresh(),
                                               self.message("The last change was undone.")))

    def read_hidden(self):
        if all(a["readable"] for a in self.fw.attributes()):
            self.message("There are no hidden values on this computer.")
            return

        def done(out):
            self.hidden = {(d, n): v for d, n, v in json.loads(out)}
            self.refresh()
        self.run(["values"], "", done)

    def run(self, job, pw, done):
        """Do a job as administrator, away from the window so it never freezes."""
        if self.busy:
            return
        if not self.demo and not (HELPER and os.path.exists(HELPER)
                                  and os.stat(HELPER).st_uid == 0):
            self.message("Changes only work from the installed program.", Gtk.MessageType.ERROR)
            return
        self.busy = True
        self.buttons.set_sensitive(False)
        self.status.set_text("Working. You may be asked for your password.")

        def work():
            out = err = ""
            try:
                if self.demo:
                    if job == ["undo"]:
                        self.fw.undo(pw)
                    elif job != ["values"]:
                        self.fw.apply(job[0], job[1:], pw)
                    else:
                        out = "[]"
                else:
                    r = subprocess.run(["pkexec", HELPER, *job], input=pw + "\n", text=True,
                                       capture_output=True)
                    out = r.stdout
                    if r.returncode in (126, 127):
                        err = "Administrator permission was not given. Nothing changed."
                    elif r.returncode:
                        err = r.stderr.strip() or "The change failed."
            except (FirmwareError, OSError) as e:
                err = str(e)
            GLib.idle_add(finish, out, err)

        def finish(out, err):
            self.busy = False
            self.buttons.set_sensitive(True)
            self.view.grab_focus()
            if err:
                self.refresh()
                self.status.set_text(err)
                self.message(err, Gtk.MessageType.ERROR)
            else:
                done(out)
            return False
        threading.Thread(target=work, daemon=True).start()

    def save_report(self):
        d = Gtk.FileChooserDialog(title="Save report", transient_for=self,
                                  action=Gtk.FileChooserAction.SAVE)
        d.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Save", Gtk.ResponseType.OK)
        d.set_do_overwrite_confirmation(True)
        d.set_current_name("uefi-settings-report.txt")
        path = d.get_filename() if d.run() == Gtk.ResponseType.OK else None
        d.destroy()
        if path:
            try:
                with open(path, "w") as f:
                    f.write(self.fw.report())
                self.status.set_text("Report saved.")
            except OSError as e:
                self.message(f"Could not save: {e.strerror}.", Gtk.MessageType.ERROR)


def main():
    demo = "--demo" in sys.argv
    tmp = tempfile.TemporaryDirectory() if demo else None
    if demo:
        from uefi_demo import make_demo
        fw = make_demo(tmp.name)
    else:
        fw = Firmware()
    app = Gtk.Application(application_id=None)
    app.connect("activate", lambda a: Window(a, fw, demo).show_all())
    app.run([])
    if tmp:
        tmp.cleanup()


if __name__ == "__main__":
    main()
