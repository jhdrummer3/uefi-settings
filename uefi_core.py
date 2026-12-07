"""Finds the firmware (BIOS) and reads or changes its settings. No window code here.

Only two safe routes are used:
  1. Standard UEFI variables: boot order, one-time boot, wait time, open setup.
  2. The kernel's firmware-attributes class, which Dell, Lenovo, HP and other
     makers' drivers fill with the real BIOS settings, names and allowed values.
Raw "Setup" variables are never written. Their layout is secret and differs per
BIOS version, and a wrong byte can stop a computer from starting.
"""
import json
import os
import re
import struct
import time

GUID = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
RISKY = re.compile(r"secure.?boot|tpm|password|storage|sata|raid|vmd|nvme|legacy|csm|"
                   r"uefi|boot|virtuali|keyboard|usb|sure.?start|erase|wipe|reset|default|"
                   r"key|security|clear", re.I)
DESTRUCTIVE = re.compile(r"erase|wipe|clear|reset.*(tpm|key)|password|absolute|computrace|"
                         r"permanent", re.I)


class FirmwareError(Exception):
    """A problem to tell the user about, in plain words."""


def read_text(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace").replace("\0", "").strip()
    except OSError:
        return ""


def good_name(name):
    """Some BIOSes give the driver garbage names. Refuse those and path tricks."""
    return bool(re.fullmatch(r"[A-Za-z0-9][\x20-\x2e\x30-\x7e]{1,200}", name))


class Firmware:
    def __init__(self, sys_root="/sys", state_dir="/var/lib/uefi-settings"):
        self.sys = sys_root
        self.efi = os.path.join(sys_root, "firmware/efi/efivars")
        self.cls = os.path.join(sys_root, "class/firmware-attributes")
        self.history = os.path.join(state_dir, "history.jsonl")

    # ----- detection -----
    def is_uefi(self):
        return os.path.isdir(os.path.join(self.sys, "firmware/efi"))

    def detect(self):
        dmi = os.path.join(self.sys, "class/dmi/id")
        items = [("Firmware type", "UEFI" if self.is_uefi() else "Legacy BIOS, or not visible")]
        for label, name in (("Computer maker", "sys_vendor"), ("Computer model", "product_name"),
                            ("BIOS maker", "bios_vendor"), ("BIOS version", "bios_version"),
                            ("BIOS date", "bios_date"), ("Main board", "board_name")):
            items.append((label, read_text(os.path.join(dmi, name)) or "Unknown"))
        for label, var in (("Secure Boot", "SecureBoot"), ("Secure Boot setup mode", "SetupMode")):
            d = self.var(var)
            items.append((label, "Unknown" if not d else "On" if d[0] else "Off"))
        drivers = self.devices()
        items.append(("Maker's settings driver", ", ".join(drivers) or "None found"))
        n, bad = len(self.attributes()), self.bad_attributes()
        items.append(("BIOS settings the maker lets Linux change", str(n)))
        if bad:
            items.append(("Unreadable settings ignored", str(bad)))
        return items

    # ----- UEFI variables -----
    def _path(self, name):
        return os.path.join(self.efi, f"{name}-{GUID}")

    def _raw(self, name):
        try:
            with open(self._path(name), "rb") as f:
                return f.read()
        except OSError:
            return b""

    def var(self, name):
        return self._raw(name)[4:]

    def _write_var(self, name, data):
        """None deletes. The kernel needs attributes and data in one single write."""
        path = self._path(name)
        try:
            if data is None:
                if os.path.exists(path):
                    os.unlink(path)
                return
            raw = self._raw(name)
            attrs = raw[:4] if len(raw) >= 4 else struct.pack("<I", 7)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
            try:
                os.write(fd, attrs + data)
            finally:
                os.close(fd)
        except OSError as e:
            raise FirmwareError(f"The firmware refused the change: {e.strerror}.")
        if self.var(name) != data:
            raise FirmwareError("The firmware did not keep the change.")

    def _num(self, name):
        d = self.var(name)
        return f"{struct.unpack('<H', d[:2])[0]:04X}" if len(d) >= 2 else None

    def boot_order(self):
        d = self.var("BootOrder")
        return [f"{x:04X}" for (x,) in struct.iter_unpack("<H", d[:len(d) // 2 * 2])]

    def boot_entries(self):
        out = {}
        try:
            names = os.listdir(self.efi)
        except OSError:
            return out
        for n in sorted(names):
            m = re.fullmatch(r"Boot([0-9A-Fa-f]{4})-" + GUID, n)
            if not m:
                continue
            d = self.var("Boot" + m[1])
            if len(d) < 8:
                continue
            text = d[6:len(d) // 2 * 2].decode("utf-16-le", "replace").split("\0")[0].strip()
            out[m[1].upper()] = (text or "Unnamed", bool(d[0] & 1))
        return out

    def boot_name(self, num):
        if num is None:
            return "Not set"
        e = self.boot_entries().get(num)
        return f"{e[0]}, entry {num}" if e else f"Missing entry {num}"

    def boot_current(self):
        return self._num("BootCurrent")

    def boot_next(self):
        return self._num("BootNext")

    def timeout(self):
        d = self.var("Timeout")
        return struct.unpack("<H", d[:2])[0] if len(d) >= 2 else None

    def setup_supported(self):
        d = self.var("OsIndicationsSupported")
        return bool(d and d[0] & 1)

    def setup_requested(self):
        d = self.var("OsIndications")
        return bool(d and d[0] & 1)

    # ----- maker's settings -----
    def devices(self):
        try:
            return sorted(os.listdir(self.cls))
        except OSError:
            return []

    def _attr_names(self, dev):
        try:
            base = os.path.join(self.cls, dev, "attributes")
            return sorted(n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n)))
        except OSError:
            return []

    def bad_attributes(self):
        return sum(not good_name(n) for d in self.devices() for n in self._attr_names(d))

    def attribute(self, dev, name):
        if dev not in self.devices() or not good_name(name) or name not in self._attr_names(dev):
            raise FirmwareError("That setting does not exist on this computer.")
        p = os.path.join(self.cls, dev, "attributes", name)
        cur = os.path.join(p, "current_value")
        if not os.path.exists(cur):
            return None
        kind = read_text(os.path.join(p, "type")) or "string"
        # Judge by the file's write bits: root's os.access is always yes.
        writable = bool(os.stat(cur).st_mode & 0o222) and \
            read_text(os.path.join(p, "is_readonly")) != "1" and kind != "ordered-list"
        return {"device": dev, "name": name, "type": kind, "path": p,
                "label": read_text(os.path.join(p, "display_name")) or name.replace("_", " "),
                # Reading values is root-only with some makers' drivers.
                "readable": os.access(cur, os.R_OK),
                "value": read_text(cur), "writable": writable,
                "choices": [c.strip() for c in re.split(
                    r"[;\n]", read_text(os.path.join(p, "possible_values"))) if c.strip()],
                "limits": {k: read_text(os.path.join(p, k)) for k in
                           ("min_value", "max_value", "scalar_increment",
                            "min_length", "max_length")}}

    def attributes(self):
        out = []
        for dev in self.devices():
            for n in self._attr_names(dev):
                if good_name(n):
                    a = self.attribute(dev, n)
                    if a:
                        out.append(a)
        return out

    def _admin_auth(self, dev):
        base = os.path.join(self.cls, dev, "authentication")
        try:
            for n in sorted(os.listdir(base)):
                p = os.path.join(base, n)
                if read_text(os.path.join(p, "role")) == "bios-admin":
                    return p
        except OSError:
            pass
        return None

    def password_set(self, dev):
        p = self._admin_auth(dev)
        return bool(p) and read_text(os.path.join(p, "is_enabled")) == "1"

    @staticmethod
    def check_value(a, value):
        if not a["writable"]:
            raise FirmwareError("The firmware marks this setting as read only.")
        if DESTRUCTIVE.search(a["name"]):
            raise FirmwareError("This setting can erase data or lock you out, so this "
                                "program will not change it.")
        if any(ord(c) < 32 for c in value):
            raise FirmwareError("The value has characters that are not allowed.")
        if a["type"] == "enumeration" and value not in a["choices"]:
            raise FirmwareError("That is not one of the allowed choices.")
        lim = {k: int(v) for k, v in a["limits"].items() if re.fullmatch(r"-?\d+", v)}
        if a["type"] == "integer":
            if not re.fullmatch(r"-?\d+", value):
                raise FirmwareError("The value must be a whole number.")
            if "min_value" in lim and int(value) < lim["min_value"] or \
                    "max_value" in lim and int(value) > lim["max_value"]:
                raise FirmwareError("The number is outside the allowed range.")
            step = lim.get("scalar_increment", 1)
            if step > 1 and (int(value) - lim.get("min_value", 0)) % step:
                raise FirmwareError(f"The number must go up in steps of {step}.")
        elif a["type"] == "string":
            if len(value) < lim.get("min_length", 0) or \
                    lim.get("max_length", 0) and len(value) > lim["max_length"]:
                raise FirmwareError("The text is too short or too long.")

    # ----- changes: every one is checked here, even when asked by the window -----
    def apply(self, action, args, password=""):
        old = self._do(action, list(args), password)
        self._log({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "action": action,
                   "args": list(args), "undo": old})

    def _do(self, action, a, password=""):
        """Make one change. Returns the [action, args] that would reverse it."""
        wanted = {"boot-order": 1, "boot-next": 1, "timeout": 1, "open-setup": 1, "attribute": 3}
        if len(a) != wanted.get(action, -1):
            raise FirmwareError("Unknown change.")
        if action == "boot-order":
            new, old = a[0].upper().split(","), self.boot_order()
            if sorted(new) != sorted(old):
                raise FirmwareError("The new boot order must hold the same entries as now.")
            self._write_var("BootOrder", b"".join(struct.pack("<H", int(x, 16)) for x in new))
            return [action, [",".join(old)]]
        if action == "boot-next":
            old = self.boot_next()
            if a[0] != "none" and a[0] not in self.boot_entries():
                raise FirmwareError("That boot entry does not exist.")
            self._write_var("BootNext", None if a[0] == "none" else
                            struct.pack("<H", int(a[0], 16)))
            return [action, [old or "none"]]
        if action == "timeout":
            old = self.timeout()
            if old is None:
                raise FirmwareError("This firmware has no wait time setting.")
            if not re.fullmatch(r"\d{1,3}", a[0]) or int(a[0]) > 300:
                raise FirmwareError("The wait time must be 0 to 300 seconds.")
            self._write_var("Timeout", struct.pack("<H", int(a[0])))
            return [action, [str(old)]] if old <= 300 else None
        if action == "open-setup":
            if not self.setup_supported():
                raise FirmwareError("This firmware cannot be told to open its setup screen.")
            if a[0] not in ("on", "off"):
                raise FirmwareError("Use on or off.")
            was = self.setup_requested()
            bits = int.from_bytes(self.var("OsIndications")[:8], "little")
            bits = bits | 1 if a[0] == "on" else bits & ~1
            self._write_var("OsIndications", bits.to_bytes(8, "little"))
            return [action, ["on" if was else "off"]]
        dev, name, value = a
        at = self.attribute(dev, name)
        if not at:
            raise FirmwareError("That setting has no value to change.")
        self.check_value(at, value)
        auth = self._admin_auth(dev)
        pwfile = os.path.join(auth, "current_password") if auth else None
        use_pw = bool(password and pwfile)
        if self.password_set(dev) and not use_pw:
            raise FirmwareError("This computer needs its BIOS administrator password.")
        try:
            try:
                if use_pw:
                    self._put(pwfile, password)
                self._put(os.path.join(at["path"], "current_value"), value)
            finally:
                if use_pw:
                    try:
                        self._put(pwfile, "\n")     # forget the password again
                    except OSError:
                        pass
        except OSError as e:
            raise FirmwareError(f"The firmware refused the change: {e.strerror}.")
        return [action, [dev, name, at["value"]]]

    @staticmethod
    def _put(path, text):
        fd = os.open(path, os.O_WRONLY | os.O_TRUNC)     # never creates, unlike open(path, "w")
        try:
            os.write(fd, text.encode())
        finally:
            os.close(fd)

    # ----- history and undo -----
    def _entries(self):
        try:
            with open(self.history) as f:
                return [json.loads(x) for x in f if x.strip()]
        except (OSError, ValueError):
            return []

    def _log(self, entry):
        # The change is already made, so a log failure must not read as "not changed".
        try:
            os.makedirs(os.path.dirname(self.history), 0o755, exist_ok=True)
            fd = os.open(self.history, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as e:
            raise FirmwareError(f"The change was made, but undo could not be saved: {e.strerror}.")

    def undo(self, password=""):
        entries = self._entries()
        if not entries:
            raise FirmwareError("There is nothing to undo.")
        u = entries[-1].get("undo")
        if not u:
            raise FirmwareError("The last change cannot be undone.")
        self._do(u[0], u[1], password)
        tmp = self.history + ".new"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.writelines(json.dumps(x) + "\n" for x in entries[:-1])
        os.replace(tmp, self.history)

    # ----- report -----
    def report(self):
        out = ["UEFI Settings report", ""]
        out += [f"{k}: {v}" for k, v in self.detect()]
        if self.is_uefi():
            out += ["", "Boot order:"]
            out += [f"{i}. {self.boot_name(n)}" for i, n in enumerate(self.boot_order(), 1)]
            t = self.timeout()
            out += ["", f"Started from: {self.boot_name(self.boot_current())}",
                    f"Start once from: {self.boot_name(self.boot_next())}",
                    f"Firmware wait time: {'Not set' if t is None else str(t) + ' seconds'}",
                    f"Can open setup on restart: {'Yes' if self.setup_supported() else 'No'}"]
        out += ["", "BIOS settings from the maker:"]
        out += [f"{a['label']}: {a['value'] if a['readable'] else 'Hidden, needs administrator'}"
                + ("" if a["writable"] else " (read only)")
                for a in self.attributes()] or ["None available on this computer."]
        return "\n".join(out) + "\n"
