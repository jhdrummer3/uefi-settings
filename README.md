# UEFI Settings

An accessible program for Linux that finds your computer's BIOS and changes the settings it allows.
Made for Sona, NixOS, and screen readers.

## What it can change

- On UEFI computers, where the firmware supports it: boot order, what to start from next time only, the firmware's wait time, and opening BIOS setup at the next restart.
- On computers whose maker's Linux driver offers them: the maker's own BIOS settings. This is mostly Dell, Lenovo ThinkPad and HP business computers.

## What it cannot do

No program can change every setting on every UEFI computer. Many makers keep their settings secret. This program never guesses at secret settings, because a wrong guess can stop a computer from starting. It also refuses settings that look able to erase data or lock you out.

The BIOS setup screen itself does not talk.

## Install on Sona or NixOS

Run ./install-local.sh, then open UEFI Settings from the menu.

## Use

Arrow through the list and press Enter on an item to change it. F5 refreshes. Every change asks first, then asks for your administrator password. Undo last change reverses the latest one.

- uefi-settings --demo practices on a pretend computer.
- uefi-settings --report prints what was found.

Tests: python3 tests/test_core.py
