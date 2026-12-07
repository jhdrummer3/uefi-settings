"""A pretend computer, for practice and for tests. Nothing real is touched."""
import os
import struct

from uefi_core import GUID, Firmware


def make_demo(root):
    def put(path, data, mode=0o644):
        p = os.path.join(root, "sys", path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data.encode() if isinstance(data, str) else data)
        os.chmod(p, mode)

    for k, v in dict(sys_vendor="Practice", product_name="Pretend Computer",
                     bios_vendor="Demo", bios_version="1.0", bios_date="01/01/2026",
                     board_name="Demo").items():
        put("class/dmi/id/" + k, v)

    def var(n, d):
        put(f"firmware/efi/efivars/{n}-{GUID}", struct.pack("<I", 7) + d)
    for i, n in enumerate(("Linux", "USB Drive")):
        var(f"Boot{i:04X}", struct.pack("<IH", 1, 0) + (n + "\0").encode("utf-16-le"))
    var("BootOrder", struct.pack("<HH", 0, 1))
    var("BootCurrent", struct.pack("<H", 0))
    var("Timeout", struct.pack("<H", 5))
    var("SecureBoot", b"\0")
    var("OsIndicationsSupported", struct.pack("<Q", 1))

    a = "class/firmware-attributes/demo/attributes/"

    def attr(name, kind, value, mode=0o644, **kw):
        for k, v in dict(type=kind, current_value=value, **kw).items():
            put(f"{a}{name}/{k}", v, mode if k == "current_value" else 0o644)
    attr("WakeOnLan", "enumeration", "Disabled", display_name="Wake on LAN",
         possible_values="Disabled;Enabled")
    attr("FanPercent", "integer", "50", display_name="Fan speed percent",
         min_value="0", max_value="100")
    attr("AssetTag", "string", "None", display_name="Asset tag", max_length="20")
    attr("SerialNumber", "string", "12345", 0o444, display_name="Serial number")
    attr("ClearTpm", "enumeration", "Disabled", possible_values="Disabled;Enabled")
    attr("\x0e", "string", "junk")
    auth = "class/firmware-attributes/demo/authentication/Admin/"
    put(auth + "role", "bios-admin")
    put(auth + "is_enabled", "0")
    put(auth + "current_password", "", 0o600)
    return Firmware(os.path.join(root, "sys"), os.path.join(root, "state"))
