"""Drives the practice window. Run on a hidden screen:
NO_AT_BRIDGE=1 xvfb-run -a dbus-run-session python3 tests/window_check.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.argv = ["x"]
import uefi_settings as u
from uefi_settings import Gtk, GLib
from uefi_demo import make_demo

tmp = tempfile.TemporaryDirectory()
fw = make_demo(tmp.name)
seen, ok = [], []


def walk(w):
    yield w
    if isinstance(w, Gtk.Container):
        for c in w.get_children(): yield from walk(c)


def robot():        # answers whichever dialog is open
    ds = [w for w in Gtk.Window.list_toplevels() if isinstance(w, Gtk.Dialog) and w.get_visible()]
    for d in ds:
        if isinstance(d, Gtk.MessageDialog):
            seen.append(d.props.text)
            yes = d.get_widget_for_response(Gtk.ResponseType.YES)
            d.response(Gtk.ResponseType.YES if yes else Gtk.ResponseType.OK)
        else:
            for w in walk(d.get_content_area()):
                if isinstance(w, Gtk.ComboBoxText): w.set_active(1)
                elif isinstance(w, Gtk.Entry) and not isinstance(w.get_parent(), Gtk.ComboBox): w.set_text("9")
                elif isinstance(w, Gtk.Button) and w.get_label() == "Move _down":
                    w.clicked()
            d.response(Gtk.ResponseType.OK)
    return True


def steps(win):
    for name in ("Boot order", "Next start only, boot from", "Firmware wait time",
                 "Wake on LAN", "Fan speed percent", "Serial number"):
        i = [r[0] for r in win.store].index(name)
        win.view.set_cursor(Gtk.TreePath(i)); win.change()
        while win.busy: yield
        yield
    win.undo()
    while win.busy: yield
    yield
    assert fw.boot_order() == ["0001", "0000"], fw.boot_order()
    assert fw.boot_next() == "0000", fw.boot_next()
    assert fw.timeout() == 9
    assert fw.attribute("demo", "WakeOnLan")["value"] == "Enabled"
    assert fw.attribute("demo", "FanPercent")["value"] == "50", "undo"
    assert any("cannot be changed" in s for s in seen)
    ok.append(1)


def go(app):
    win = u.Window(app, fw, True); win.show_all()
    s = steps(win); inside = [False]
    def tick():
        if inside[0]: return True
        inside[0] = True
        try: next(s)
        except StopIteration: app.quit()
        except Exception: import traceback; traceback.print_exc(); app.quit()
        inside[0] = False
        return True
    GLib.timeout_add(100, tick); GLib.timeout_add(80, robot)
    GLib.timeout_add_seconds(40, app.quit)


app = Gtk.Application(); app.connect("activate", go); app.run([])
print("\n".join(seen)); print("PASS" if ok else "FAIL"); sys.exit(not ok)
