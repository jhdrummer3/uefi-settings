import os, struct, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from uefi_core import FirmwareError
from uefi_demo import make_demo


class T(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.fw = make_demo(self.t.name)

    def bad(self, *a, **k):
        before = self.fw.report()
        with self.assertRaises(FirmwareError): self.fw.apply(*a, **k)
        self.assertEqual(before, self.fw.report())

    def test_detect(self):
        self.assertEqual(dict(self.fw.detect())["Firmware type"], "UEFI")
        self.assertEqual(dict(self.fw.detect())["Unreadable settings ignored"], "1")

    def test_order_and_undo(self):
        self.fw.apply("boot-order", ["0001,0000"])
        self.assertEqual(self.fw.boot_order(), ["0001", "0000"])
        self.fw.undo(); self.assertEqual(self.fw.boot_order(), ["0000", "0001"])
        with self.assertRaises(FirmwareError): self.fw.undo()

    def test_bad_order(self):
        for o in ("0000", "0000,0000", "0000,0009", "", "junk"): self.bad("boot-order", [o])

    def test_next(self):
        self.fw.apply("boot-next", ["0001"]); self.assertEqual(self.fw.boot_next(), "0001")
        self.fw.undo(); self.assertIsNone(self.fw.boot_next())
        self.bad("boot-next", ["0009"])

    def test_timeout(self):
        self.fw.apply("timeout", ["9"]); self.assertEqual(self.fw.timeout(), 9)
        for t in ("-1", "301", "x", ""): self.bad("timeout", [t])

    def test_attrs_kept(self):
        self.fw.apply("timeout", ["9"])
        self.assertEqual(self.fw._raw("Timeout")[:4], struct.pack("<I", 7))

    def test_setup(self):
        self.fw.apply("open-setup", ["on"]); self.assertTrue(self.fw.setup_requested())
        self.fw.undo(); self.assertFalse(self.fw.setup_requested())

    def test_attribute(self):
        self.fw.apply("attribute", ["demo", "WakeOnLan", "Enabled"])
        self.assertEqual(self.fw.attribute("demo", "WakeOnLan")["value"], "Enabled")
        self.fw.undo(); self.assertEqual(self.fw.attribute("demo", "WakeOnLan")["value"], "Disabled")

    def test_attribute_refused(self):
        for a in (["demo", "WakeOnLan", "Maybe"], ["demo", "FanPercent", "101"],
                  ["demo", "FanPercent", "x"], ["demo", "SerialNumber", "1"],
                  ["demo", "../../x", "1"], ["..", "WakeOnLan", "Enabled"],
                  ["demo", "ClearTpm", "Enabled"], ["demo", "AssetTag", "a\nb"]):
            self.bad("attribute", a)

    def test_password(self):
        base = os.path.join(self.fw.cls, "demo/authentication/Admin")
        with open(os.path.join(base, "is_enabled"), "w") as f: f.write("1")
        self.bad("attribute", ["demo", "WakeOnLan", "Enabled"])
        self.fw.apply("attribute", ["demo", "WakeOnLan", "Enabled"], "pw-secret")
        with open(self.fw.history) as f: self.assertNotIn("pw-secret", f.read())

    def test_unknown(self):
        self.bad("nonsense", []); self.bad("timeout", [])


unittest.main()
