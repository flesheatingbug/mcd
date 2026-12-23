"""The Windows side of the host agent. Same functions as the Linux modules one folder up; see osapi.py.

The host runs as the person who turned hosting on (a scheduled task that starts with the PC), so devices get
exactly that account's files and rights. Needs psutil and cryptography, which the packaged app includes."""
