"""Show local network state without requiring a controller or an internet connection."""

import argparse
import os
from pathlib import Path
import platform
import re
import subprocess

from support_usb.process import run_bounded
from support_usb.transport import host_address


CHECKS = (
    ("NetworkManager", ["nmcli", "--colors", "no", "general", "status"]),
    ("Network devices", ["nmcli", "--terse", "--colors", "no", "-f", "DEVICE,TYPE,STATE", "device", "status"]),
    ("Wireless radio switches", ["rfkill", "--raw", "--noheadings", "--output", "TYPE,SOFT,HARD"]),
    ("PCI network devices and drivers", ["lspci", "-Dnnk", "-d", "::02xx"]),
    ("USB devices", ["lsusb"]),
    ("USB drivers", ["lsusb", "-t"]),
    ("Local addresses", ["ip", "-brief", "address"]),
    ("IPv4 routes", ["ip", "route"]),
    ("IPv6 routes", ["ip", "-6", "route"]),
)


def network_summary(devices, radios, ipv4_routes, ipv6_routes, controller_route):
    notes = []
    if devices is None:
        notes.append("NetworkManager could not list network devices. Check its status in the details below.")
    else:
        links = [line.rsplit(":", 2)[1:] for line in devices.splitlines() if line.count(":") >= 2]
        wifi = [state for kind, state in links if kind == "wifi"]
        connected = [kind for kind, state in links if kind in {"wifi", "ethernet"} and state.startswith("connected")]
        if wifi and "wifi" not in connected:
            wireless = [row[1:] for line in (radios or "").splitlines()
                        if len(row := line.split()) == 3 and row[0] == "wlan"]
            if any(hard == "blocked" for _soft, hard in wireless):
                notes.append("A Wi-Fi radio is blocked by a hardware switch or firmware. Check the wireless switch or key.")
            elif any(soft == "blocked" for soft, _hard in wireless):
                notes.append("A Wi-Fi radio is disabled. Turn on Wi-Fi or turn off airplane mode in the desktop network menu.")
            elif any(state.startswith(("unavailable", "unmanaged")) for state in wifi):
                notes.append("NetworkManager sees Wi-Fi but cannot use it. Check the driver details or try Ethernet.")
            else:
                notes.append("Wi-Fi has no active connection. Select your network and enter its password on this computer.")
        elif not wifi and not connected:
            notes.append("NetworkManager sees no Wi-Fi adapter or connected Ethernet. Try Ethernet or a supported USB Wi-Fi adapter.")
        if connected:
            kinds = {"ethernet": "Ethernet", "wifi": "Wi-Fi"}
            notes.append("Connected through " + " and ".join(kinds[kind] for kind in sorted(set(connected))) + ".")
    routes = (ipv4_routes, ipv6_routes)
    if all(route is not None for route in routes) and not any(
            line.startswith("default ") for route in routes for line in route.splitlines()):
        notes.append("The main routing tables show no default route. Local support can still work on the same network.")
    if controller_route is False:
        notes.append("Linux found no route to the controller address. Check the address and join the expected network or VPN.")
    elif controller_route is True:
        notes.append("Linux has a route to the controller address. If pairing fails, check peer access on the router or hotspot.")
    return notes


def output(results, title):
    result = results.get(title)
    if result and result.get("exit_code") == 0 and not result.get("truncated"):
        return result["stdout"]
    return None


def count_pci_devices_without_driver(pci):
    # lspci starts each entry at a PCI address and indents its driver information.
    devices = re.split(r"(?m)(?=^[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7] )", pci)
    return sum(bool(re.match(r"[0-9a-fA-F]{4}:", device)) and
               not re.search(r"(?m)^\s*Kernel driver in use: ", device) for device in devices)


def format_report(results, has_controller, *, shareable=False):
    route = results.get("Route to controller", {})
    route_found = None
    if route.get("exit_code") == 0:
        route_found = True
    elif "Network is unreachable" in route.get("stderr", "") or "No route to host" in route.get("stderr", ""):
        route_found = False

    notes = network_summary(output(results, "Network devices"), output(results, "Wireless radio switches"),
                            output(results, "IPv4 routes"), output(results, "IPv6 routes"), route_found)
    pci = output(results, "PCI network devices and drivers") or ""
    missing = count_pci_devices_without_driver(pci)
    if missing:
        label = "PCI network device has" if missing == 1 else "PCI network devices have"
        notes.append(f"{missing} {label} no active driver. Check the driver or use another network adapter.")
    title = "Support USB shareable network check" if shareable else "Support USB network check"
    lines = [title, *notes]
    if shareable:
        usb = output(results, "USB devices") or ""
        hardware = (
            ("PCI network device IDs", r"\[([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\]", pci),
            ("PCI network drivers", r"(?m)^\s*Kernel driver in use: ([A-Za-z0-9_.-]{1,64})\s*$", pci),
            ("USB device IDs", r"(?m)^Bus [0-9]+ Device [0-9]+: ID ([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\b", usb),
        )
        lines.append("")
        release = platform.release()
        if re.fullmatch(r"[A-Za-z0-9_.+-]{1,100}", release):
            lines.append("Linux kernel " + release)
        for label, pattern, raw in hardware:
            found = sorted(set(re.findall(pattern, raw)))
            lines.append(label + ": " + (", ".join(found) or "none reported"))
        lines.append("")
        lines.append("Unavailable checks")
        unavailable = [name for name in results if output(results, name) is None]
        lines.extend(unavailable or ["None"])
        return "\n".join(lines) + "\n"

    for label, result in results.items():
        lines.extend(("", label))
        if "error" in result:
            lines.append(f"Unavailable: {result['error']}")
            continue
        if result["stdout"]:
            lines.append(result["stdout"].rstrip())
        elif result["exit_code"] == 0:
            lines.append("No entries")
        if result["exit_code"] != 0:
            lines.append(result["stderr"].strip() or f"Check exited with status {result['exit_code']}")
        if result["truncated"]:
            lines.append("Output was truncated")
    if not has_controller:
        lines.extend(("", "For a local route check, run this script with --controller and the controller's IP address."))
    lines.append("This report includes local network details. Review them before sharing.")
    return "\n".join(lines) + "\n"


def save_report(path, report):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output_file:
        output_file.write(report)


def desktop_report(report, shareable):
    title = "Support USB network check"
    save = "Save shareable report"
    result = subprocess.run(
        ["zenity", "--text-info", "--title", title, "--width=680", "--height=520", "--extra-button", save],
        input=report, capture_output=True, text=True,
    )
    if result.stdout.strip() != save:
        return
    while True:
        selection = subprocess.run(
            ["zenity", "--file-selection", "--save", "--title", save,
             "--filename", str(Path.home() / "support-usb-network.txt")],
            capture_output=True, text=True,
        )
        if selection.returncode:
            return
        try:
            save_report(Path(selection.stdout.removesuffix("\n")), shareable)
        except OSError:
            subprocess.run(["zenity", "--error", "--text", "Choose a new filename in a writable folder."],
                           check=False)
            continue
        subprocess.run(["zenity", "--info", "--text", "The shareable network report is saved."], check=False)
        return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controller", type=host_address, help="Check the local route to this controller IP")
    display = parser.add_mutually_exclusive_group()
    display.add_argument("--shareable", action="store_true", help="Show a report without network addresses")
    display.add_argument("--save", type=Path, help="Save a shareable report to a new file")
    display.add_argument("--desktop", action="store_true", help="Show the report with an option to save it")
    args = parser.parse_args()
    checks = list(CHECKS)
    if args.controller:
        checks.append(("Route to controller", ["ip", "route", "get", args.controller]))
    results = {}
    for title, command in checks:
        try:
            results[title] = run_bounded(command, 5, group=True)
        except OSError as error:
            results[title] = {"error": error.strerror}

    try:
        if args.desktop:
            desktop_report(format_report(results, args.controller),
                           format_report(results, args.controller, shareable=True))
        elif args.save:
            save_report(args.save, format_report(results, args.controller, shareable=True))
        else:
            print(format_report(results, args.controller, shareable=args.shareable), end="")
    except OSError as error:
        parser.exit(1, f"Could not show or save the report: {error}\n")


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"
    main()
