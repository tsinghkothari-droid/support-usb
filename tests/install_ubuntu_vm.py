"""Install Ubuntu Desktop in an isolated VM, then boot its installed disk."""

import argparse
import json
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
import sys
import time


MACHINE = "fd025d6d-e616-45a2-88ae-3fd05337c2ce"
SERIAL = "SUPPORT_USB_TARGET"
DISK_GUID = "7d940828-c5e1-4bd8-8676-b5f52487523d"
PARTITION_GUID = "68d20702-0fa1-4284-be6e-b53c3690ec88"
DISK_BYTES = 32 * 1024**3
ROOT = Path(__file__).resolve().parents[1]


BOOT_CHECK = """#!/bin/sh
set -eu
test -f /etc/os-release
. /etc/os-release
test "$ID" = ubuntu
test "$VERSION_ID" = 24.04
test "$(hostname)" = support-vm
getent passwd supportowner >/dev/null
test "$(findmnt -n -o FSTYPE /)" = ext4
root_device=$(findmnt -n -o SOURCE /)
disk=$(lsblk -n -o PKNAME "$root_device")
test "$(lsblk -dn -o SERIAL "/dev/$disk")" = SUPPORT_USB_TARGET
systemctl is-active --quiet display-manager.service
systemctl is-enabled --quiet support-usb-hermes-bootstrap.timer
test -s /usr/local/lib/support-usb-hermes/install.sh
test -r /usr/local/share/applications/support-usb-hermes-setup.desktop
test -s /usr/local/bin/support-usb-hermes-desktop
status=$(/usr/bin/python3 /usr/local/bin/support-usb-hermes-desktop status) || test "$?" -eq 1
echo "$status" | grep -Eq '^(Setup is waiting to start|Setup is running|Setup stopped|The Hermes service is|Hermes is running)'
systemctl is-enabled --quiet support-usb-ssh.timer
test -r /usr/local/share/applications/support-usb-ubuntu-connection.desktop
card=$(runuser -u supportowner -- python3 /usr/local/lib/support-usb-ssh/Ubuntu-Connection.py supportowner) || test "$?" -eq 1
echo "$card" | grep -qx 'Account: supportowner'
echo "$card" | grep -qx 'Port: 22'
grep -qx 'AuthenticationMethods publickey' /etc/ssh/sshd_config.d/00-support-usb.conf
test "$(DCONF_PROFILE=gdm dconf read /org/gnome/settings-daemon/plugins/power/sleep-inactive-ac-type)" = "'nothing'"
grep -qx 'HandleLidSwitchExternalPower=ignore' /etc/systemd/logind.conf.d/70-support-usb-ac.conf
echo SUPPORT_USB_INSTALLED_BOOT_OK
systemctl --no-block poweroff
"""

BOOT_UNIT = """[Unit]
Description=Verify Support USB installation in its disposable VM
After=display-manager.service
Requires=display-manager.service

[Service]
Type=oneshot
ExecStart=/usr/local/bin/support-usb-test-boot
StandardOutput=tty
StandardError=tty
TTYPath=/dev/ttyS0

[Install]
WantedBy=graphical.target
"""


def qmp_execute(monitor, command):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(3)
        connection.connect(str(monitor))
        with connection.makefile("rwb") as stream:
            if "QMP" not in json.loads(stream.readline()):
                raise RuntimeError("Unexpected QMP greeting")
            for operation in ({"execute": "qmp_capabilities"}, command):
                stream.write(json.dumps(operation).encode() + b"\n")
                stream.flush()
                while response := stream.readline():
                    result = json.loads(response)
                    if "error" in result:
                        raise RuntimeError(f"QMP {operation['execute']} failed: {result['error']}")
                    if "return" in result:
                        break
                else:
                    if operation["execute"] != "quit":
                        raise RuntimeError("QMP closed before replying")


def capture_screen(monitor, path):
    try:
        qmp_execute(monitor, {"execute": "screendump",
                              "arguments": {"filename": str(path.resolve()), "format": "png"}})
    except (OSError, ValueError, RuntimeError):
        print("Could not capture the guest display.", file=sys.stderr)


def run_vm(command, log, timeout, marker, *, monitor, expect_installer=False, stop_when=None):
    try:
        print(f"Starting {log.stem} with a {timeout}s limit", flush=True)
        deadline = time.monotonic() + timeout
        stage_deadline = time.monotonic() + 360
        with log.open("wb") as output, subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT) as guest:
            try:
                while time.monotonic() < deadline:
                    try:
                        guest.wait(timeout=min(30, max(0.1, deadline - time.monotonic())))
                    except subprocess.TimeoutExpired:
                        print(f"{log.stem}: VM running, {log.stat().st_size} serial bytes captured", flush=True)
                        if expect_installer or stop_when:
                            serial = log.read_bytes()
                            if expect_installer:
                                if b"SUPPORT_USB_INSTALL_ERROR" in serial:
                                    raise RuntimeError("The guest reported an installer error.")
                                if time.monotonic() >= stage_deadline and b"SUPPORT_USB_DISK_CHECK_STARTED" not in serial:
                                    seed = b"SUPPORT_USB_SEED_LOADED" in serial
                                    raise RuntimeError(f"The guest did not start disk verification. NoCloud seed loaded: {seed}")
                            if stop_when and stop_when(serial) and guest.poll() is None:
                                print("The installer completed and unmounted its target. Stopping the VM through QMP.",
                                      flush=True)
                                try:
                                    qmp_execute(monitor, {"execute": "quit"})
                                except (OSError, ValueError, RuntimeError) as error:
                                    print(f"Could not stop the VM through QMP: {error}", file=sys.stderr)
                        continue
                    if guest.returncode:
                        raise subprocess.CalledProcessError(guest.returncode, command)
                    break
                else:
                    raise subprocess.TimeoutExpired(command, timeout)
            except (RuntimeError, subprocess.SubprocessError):
                if guest.poll() is None:
                    capture_screen(monitor, log.with_suffix(".png"))
                raise
            finally:
                if guest.poll() is None:
                    guest.kill()
        if marker.encode() not in log.read_bytes():
            raise RuntimeError(f"VM exited without {marker}. See {log}")
    except (subprocess.SubprocessError, RuntimeError):
        with log.open("rb") as output:
            output.seek(max(0, log.stat().st_size - 12000))
            print(output.read().decode(errors="replace"), file=sys.stderr)
        raise


def build_seed(work):
    seed_dir = work / "seed"
    recipe = runpy.run_path(ROOT / "usb" / "Ubuntu-Autoinstall.py")
    record = {
        "version": 1, "source": "windows", "machine": MACHINE,
        "disk": {"serial": SERIAL, "size": DISK_BYTES,
                 "partition_table": DISK_GUID, "partitions": [PARTITION_GUID]},
    }
    password = subprocess.check_output(
        ["openssl", "passwd", "-6", "-stdin"], input="disposable-vm-only\n", text=True,
    ).strip()
    key_path = work / "test-controller"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key_path)], check=True)
    document = recipe["seed"](record, "support-vm", "supportowner", password, with_hermes=True, keep_awake_on_ac=True,
                              ssh_public_key=key_path.with_suffix(".pub").read_text())
    document["bootcmd"] = [["sh", "-c", "echo SUPPORT_USB_SEED_LOADED >/dev/ttyS0"]]
    document["autoinstall"]["early-commands"].insert(
        0, ["sh", "-c", "echo SUPPORT_USB_DISK_CHECK_STARTED >/dev/ttyS0"])
    document["autoinstall"]["early-commands"].append(
        ["sh", "-c", "echo SUPPORT_USB_DISK_CHECK_PASSED >/dev/ttyS0"])
    document["autoinstall"]["error-commands"] = [
        ["sh", "-c", "tail -n 35 /var/log/installer/subiquity-server-debug.log >/dev/ttyS0 2>&1"],
        ["sh", "-c", "tail -n 20 /var/log/installer/curtin-install.log >/dev/ttyS0 2>&1"],
        ["sh", "-c", "echo SUPPORT_USB_INSTALL_ERROR >/dev/ttyS0"],
    ]
    document["autoinstall"]["late-commands"] += [
        ["python3", "-c",
         "from pathlib import Path; import sys; p = Path(sys.argv[1]); "
         "p.write_text(sys.argv[2]); p.chmod(int(sys.argv[3], 8))",
         "/target/usr/local/bin/support-usb-test-boot", BOOT_CHECK, "0755"],
        ["python3", "-c",
         "from pathlib import Path; import sys; Path(sys.argv[1]).write_text(sys.argv[2])",
         "/target/etc/systemd/system/support-usb-test-boot.service", BOOT_UNIT],
        ["systemctl", "--root=/target", "enable", "support-usb-test-boot.service"],
        ["sh", "-c", "echo SUPPORT_USB_INSTALL_COMPLETE >/dev/ttyS0"],
    ]
    recipe["write_seed"](seed_dir, document, nocloud=True)
    seed_iso = work / "seed.iso"
    subprocess.run(["xorriso", "-as", "mkisofs", "-quiet", "-V", "CIDATA", "-J", "-R",
                    "-o", str(seed_iso), str(seed_dir)], check=True)
    return seed_iso


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    parser.add_argument("--logs", type=Path, required=True)
    parser.add_argument("--accel", choices=["kvm", "tcg"], default="kvm")
    args = parser.parse_args()
    iso = args.iso.resolve(strict=True)
    args.logs.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="support-install-") as directory:
        work = Path(directory)
        for filename in ("vmlinuz", "initrd"):
            subprocess.run(["xorriso", "-osirrox", "on", "-indev", str(iso), "-extract",
                            f"/casper/{filename}", str(work / filename)], check=True)
        seed_iso = build_seed(work)
        nvram = work / "vars.fd"
        monitor = work / "qmp.sock"
        shutil.copyfile("/usr/share/OVMF/OVMF_VARS_4M.fd", nvram)
        target = work / "target.raw"
        with target.open("xb") as image:
            image.truncate(DISK_BYTES)
        # Prepare the Windows-style record's disk in a disposable regular file.
        subprocess.run(["sgdisk", f"--disk-guid={DISK_GUID}", "--new=1:2048:+256M",
                        "--typecode=1:0700", f"--partition-guid=1:{PARTITION_GUID}", str(target)], check=True)
        other, blank = (work / f"{name}.qcow2" for name in ("other", "blank"))
        for image in (other, blank):
            subprocess.run(["qemu-img", "create", "-f", "qcow2", str(image), str(DISK_BYTES)], check=True)
        qemu = [
            "qemu-system-x86_64", "-machine", "q35", "-accel", args.accel, "-smp", "4", "-m", "6144",
            "-uuid", MACHINE, "-vga", "virtio", "-display", "none", "-monitor", "none", "-serial", "stdio",
            "-nic", "none", "-qmp", f"unix:{monitor},server=on,wait=off",
            "-no-reboot", "-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
            "-drive", f"if=pflash,format=raw,file={nvram}",
            "-drive", f"if=none,format=qcow2,id=other,file={other}",
            "-device", "nvme,drive=other,serial=SUPPORT_USB_OTHER",
            "-drive", f"if=none,format=raw,id=target,file={target}",
            "-device", f"nvme,drive=target,serial={SERIAL},bootindex=1",
        ]
        install = qemu + [
            "-kernel", str(work / "vmlinuz"), "-initrd", str(work / "initrd"),
            "-append", "boot=casper layerfs-path=minimal.standard.live.squashfs "
            "autoinstall ds=nocloud console=tty0 console=ttyS0,115200 ---",
            "-drive", f"if=none,id=installer,format=raw,media=cdrom,readonly=on,file={str(iso).replace(',', ',,')}",
            "-device", "ide-cd,bus=ide.0,drive=installer",
            "-drive", f"if=none,id=seed,format=raw,media=cdrom,readonly=on,file={seed_iso}",
            "-device", "ide-cd,bus=ide.1,drive=seed",
        ]
        run_vm(install, args.logs / "ubuntu-install.log", 1500, "SUPPORT_USB_INSTALL_COMPLETE",
               monitor=monitor, expect_installer=True)
        monitor.unlink(missing_ok=True)
        run_vm(qemu, args.logs / "ubuntu-first-boot.log", 300, "SUPPORT_USB_INSTALLED_BOOT_OK", monitor=monitor)
        subprocess.run(["qemu-img", "compare", str(blank), str(other)], check=True)
        print("PASS: installed Ubuntu Desktop booted from the intended disk and left the other disk blank")


if __name__ == "__main__":
    main()
