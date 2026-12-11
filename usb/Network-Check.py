"""Show local network state without requiring a controller or an internet connection."""

import argparse
import os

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controller", type=host_address, help="Check the local route to this controller IP")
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

    def output(title):
        result = results.get(title)
        if result and result.get("exit_code") == 0 and not result["truncated"]:
            return result["stdout"]
        return None

    route = results.get("Route to controller", {})
    route_found = None
    if route.get("exit_code") == 0:
        route_found = True
    elif "Network is unreachable" in route.get("stderr", "") or "No route to host" in route.get("stderr", ""):
        route_found = False
    print("Support USB network check")
    for note in network_summary(output("Network devices"), output("Wireless radio switches"),
                                output("IPv4 routes"), output("IPv6 routes"), route_found):
        print(note)
    for title, result in results.items():
        print(f"\n{title}")
        if "error" in result:
            print(f"Unavailable: {result['error']}")
            continue
        if result["stdout"]:
            print(result["stdout"].rstrip())
        elif result["exit_code"] == 0:
            print("No entries")
        if result["exit_code"] != 0:
            print(result["stderr"].strip() or f"Check exited with status {result['exit_code']}")
        if result["truncated"]:
            print("Output was truncated")
    if not args.controller:
        print("\nFor a local route check, run this script with --controller and the controller's IP address.")
    print("This report includes local network details. Review them before sharing.")


if __name__ == "__main__":
    os.environ["LC_ALL"] = "C"
    main()
