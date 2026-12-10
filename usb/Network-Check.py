"""Show local network state without requiring a controller or an internet connection."""

import os

from support_usb.process import run_bounded


CHECKS = (
    ("NetworkManager", ["nmcli", "--colors", "no", "general", "status"]),
    ("Network devices", ["nmcli", "--colors", "no", "-f", "DEVICE,TYPE,STATE", "device", "status"]),
    ("Wireless radio switches", ["rfkill", "list"]),
    ("PCI network devices and drivers", ["lspci", "-Dnnk", "-d", "::02xx"]),
    ("USB devices", ["lsusb"]),
    ("USB drivers", ["lsusb", "-t"]),
    ("Local addresses", ["ip", "-brief", "address"]),
    ("IPv4 routes", ["ip", "route"]),
    ("IPv6 routes", ["ip", "-6", "route"]),
)


def main():
    print("Support USB network check")
    for title, command in CHECKS:
        print(f"\n{title}")
        try:
            result = run_bounded(command, 5, group=True)
        except OSError as error:
            print(f"Unavailable: {error.strerror}")
            continue
        if result["stdout"]:
            print(result["stdout"].rstrip())
        elif result["exit_code"] == 0:
            print("No entries")
        if result["exit_code"] != 0:
            print(result["stderr"].strip() or f"Check exited with status {result['exit_code']}")
        if result["truncated"]:
            print("Output was truncated")
    print("\nIf the controller is unreachable, check that both computers can reach each other.")
    print("This report includes local network details. Review them before sharing.")


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"
    main()
