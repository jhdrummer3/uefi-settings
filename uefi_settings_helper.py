#!/usr/bin/env python3
"""The only part that runs as administrator. One job per run, then it ends.
A BIOS password, if any, arrives on standard input and is never saved."""
import json
import sys

from uefi_core import Firmware, FirmwareError


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit("Usage: uefi-settings-helper values | undo | ACTION ARGUMENTS")
    fw = Firmware()
    try:
        if args == ["values"]:
            print(json.dumps([[a["device"], a["name"], a["value"]] for a in fw.attributes()]))
            return
        password = "" if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
        if args == ["undo"]:
            fw.undo(password)
        else:
            fw.apply(args[0], args[1:], password)
        print("Done")
    except (FirmwareError, OSError) as e:
        sys.exit(str(e))


main()
