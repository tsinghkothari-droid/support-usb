"""Run the guard in the official Debian installer before partitioning."""

import argparse
from hashlib import file_digest
from pathlib import Path
import runpy
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time


ROOT = Path(__file__).resolve().parents[1]
MACHINE = "fd025d6d-e616-45a2-88ae-3fd05337c2ce"
DISK_GUID = "7d940828-c5e1-4bd8-8676-b5f52487523d"
PART_GUID = "68d20702-0fa1-4284-be6e-b53c3690ec88"
SERIAL = "SUPPORTDEBIANTARGET"
SIZE = 256 * 1024**2
INSTALL_SIZE = 16 * 1024**3

BOOT_CHECK = """#!/bin/sh
set -eu
. /etc/os-release
test "$ID" = debian
test "$VERSION_ID" = 13
test "$(hostname)" = support-debian
getent passwd supportowner >/dev/null
test -d /sys/firmware/efi
test -f /usr/share/xsessions/xfce.desktop
systemctl is-active --quiet display-manager.service
partition=$(findmnt --noheadings --output SOURCE /)
disk=$(lsblk --noheadings --nodeps --output PKNAME "$partition")
test "$(lsblk --noheadings --nodeps --output SERIAL "/dev/$disk")" = SUPPORTDEBIANTARGET
echo SUPPORT_USB_DEBIAN_DESKTOP_BOOT_OK >/dev/ttyS0
systemctl --no-block poweroff
"""

BOOT_UNIT = """[Unit]
Description=Check the installed Debian desktop in the disposable VM
After=display-manager.service
Requires=display-manager.service

[Service]
Type=oneshot
ExecStart=/usr/local/bin/support-usb-debian-check
"""

LATE_COMMAND = (
    "d-i preseed/late_command string "
    "cp /cdrom/support-usb-debian-check /target/usr/local/bin/support-usb-debian-check && "
    "chmod 0755 /target/usr/local/bin/support-usb-debian-check && "
    "cp /cdrom/support-usb-debian-test.service /target/etc/systemd/system/ && "
    "mkdir -p /target/etc/systemd/system/graphical.target.wants /target/etc/default/grub.d && "
    "ln -s ../support-usb-debian-test.service "
    "/target/etc/systemd/system/graphical.target.wants/support-usb-debian-test.service && "
    "cp /cdrom/support-usb-grub.cfg /target/etc/default/grub.d/99-support-usb-test.cfg && "
    "in-target update-grub"
)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def run_install(command, disk_boot, output, logs, spare_before, spare):
    deadline = time.monotonic() + 1800
    with subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT) as guest:
        try:
            while time.monotonic() < deadline:
                try:
                    status = guest.wait(timeout=min(15, max(0.1, deadline - time.monotonic())))
                except subprocess.TimeoutExpired:
                    serial = logs.read_bytes()
                    for error in (b"Your installation media couldn't be mounted",
                                  b"Support USB stopped before partitioning",
                                  b"Installation step failed"):
                        if error in serial:
                            raise RuntimeError(f"Debian reported {error.decode()}. See {logs}")
                    continue
                if status:
                    raise subprocess.CalledProcessError(status, command)
                break
            else:
                raise subprocess.TimeoutExpired(command, 1800)
        finally:
            if guest.poll() is None:
                guest.kill()
                guest.wait()
    output.flush()
    with logs.with_suffix(".desktop.log").open("wb") as desktop:
        subprocess.run(disk_boot, stdout=desktop, stderr=subprocess.STDOUT, check=True, timeout=240)
    assert b"SUPPORT_USB_DEBIAN_DESKTOP_BOOT_OK" in logs.with_suffix(".desktop.log").read_bytes()
    assert digest(spare) == spare_before, "The disposable spare disk changed"
    print("PASS Debian booted into a graphical desktop from the selected disk. The spare disk stayed unchanged.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reject", action="store_true")
    mode.add_argument("--install", action="store_true")
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    recipe = runpy.run_path(ROOT / "usb" / "Debian-Preseed.py")
    with TemporaryDirectory(prefix="support-usb-debian-") as directory:
        work = Path(directory)
        target, spare = work / "target.img", work / "spare.img"
        size = INSTALL_SIZE if args.install else SIZE
        for disk in (target, spare):
            with disk.open("xb") as stream:
                stream.truncate(size)
        subprocess.run(["sgdisk", "--clear", f"--disk-guid={DISK_GUID}", "--new=1:2048:+32M",
                        f"--partition-guid=1:{PART_GUID}", str(target)], check=True)
        spare_before = digest(spare)
        target_before = None if args.install else digest(target)
        record = {
            "version": 1, "source": "windows",
            "machine": MACHINE if not args.reject else "57bdb2e0-377c-4318-ab86-4c71f74090a1",
            "disk": {"serial": SERIAL, "size": size, "partition_table": DISK_GUID, "partitions": [PART_GUID]},
        }
        guard = work / "guard.sh"
        guard.write_text(recipe["guard_for"](record))
        password_hash = subprocess.check_output(["openssl", "passwd", "-6", "-stdin"], text=True,
                                         input="fixture-only-password\n").strip()
        seed = work / "preseed.cfg"
        # The real installer executes the guard and must stop before writes in this fixture.
        hook = (
            "d-i partman/early_command string "
            "if /bin/sh /cdrom/support-usb-debian-guard.sh apply >/tmp/support-usb-selected; "
            "then echo SUPPORT_USB_DEBIAN_SELECTED $(cat /tmp/support-usb-selected) >/dev/ttyS0; "
            "else echo SUPPORT_USB_DEBIAN_REJECTED >/dev/ttyS0; fi; while :; do sleep 60; done"
        )
        config = recipe["seed"]("support-debian", "supportowner", password_hash, "xfce")
        extra = []
        if args.install:
            for name, content in (
                ("support-usb-debian-check", BOOT_CHECK),
                ("support-usb-debian-test.service", BOOT_UNIT),
                ("support-usb-grub.cfg", 'GRUB_CMDLINE_LINUX="console=ttyS0,115200n8"\n'),
            ):
                file = work / name
                file.write_text(content)
                extra.extend(("-map", str(file), "/" + name))
            seed.write_text(config + LATE_COMMAND + "\nd-i debian-installer/exit/poweroff boolean true\n")
        else:
            seed.write_text("\n".join(hook if line.startswith("d-i partman/early_command ") else line
                                      for line in config.splitlines()) + "\n")
        for name in ("vmlinuz", "initrd.gz"):
            subprocess.run(["xorriso", "-indev", str(args.iso.resolve()), "-osirrox", "on",
                            "-extract", f"/install.amd/{name}", str(work / name)], check=True)
        image = work / "installer.iso"
        subprocess.run(["xorriso", "-indev", str(args.iso.resolve()), "-outdev", str(image),
                        "-boot_image", "any", "replay", "-map", str(seed), "/preseed.cfg",
                        "-map", str(guard), "/support-usb-debian-guard.sh", *extra], check=True)
        base = [
            "qemu-system-x86_64", "-accel", "kvm", "-m", "2048", "-smp", "2",
            "-display", "none", "-serial", "stdio", "-monitor", "none", "-no-reboot",
            "-smbios", f"type=1,uuid={MACHINE}", "-nic", "user,model=e1000",
            "-drive", f"if=none,id=target,format=raw,file={target}",
            "-device", f"nvme,drive=target,serial={SERIAL}",
            "-drive", f"if=none,id=spare,format=raw,file={spare}",
            "-device", "nvme,drive=spare,serial=SUPPORTDEBIANSPARE",
        ]
        if args.install:
            nvram = work / "ovmf-vars.fd"
            shutil.copyfile("/usr/share/OVMF/OVMF_VARS_4M.fd", nvram)
            base.extend(("-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
                         "-drive", f"if=pflash,format=raw,file={nvram}"))
        media = ["-cdrom", str(image)]
        if args.install:
            media = ["-device", "qemu-xhci,id=xhci",
                     "-drive", f"if=none,id=debian,readonly=on,format=raw,file={image}",
                     "-device", "usb-storage,bus=xhci.0,drive=debian,removable=on"]
        command = [*base, *media, "-kernel", str(work / "vmlinuz"),
                   "-initrd", str(work / "initrd.gz"), "-append",
                   "auto=true priority=critical preseed/file=/cdrom/preseed.cfg console=ttyS0,115200n8"]
        if args.install:
            with args.log.open("wb") as output:
                run_install(command, base, output, args.log, spare_before, spare)
            return
        with args.log.open("wb") as output, subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT) as vm:
            deadline = time.monotonic() + 420
            try:
                while time.monotonic() < deadline:
                    log = args.log.read_bytes()
                    if b"SUPPORT_USB_DEBIAN_SELECTED /dev/" in log or b"SUPPORT_USB_DEBIAN_REJECTED" in log:
                        break
                    if vm.poll() is not None:
                        raise RuntimeError("Debian exited before running the disk guard")
                    time.sleep(2)
                else:
                    raise RuntimeError(f"Debian did not run the disk guard. See {args.log}")
            finally:
                vm.terminate()
                vm.wait(timeout=15)
        wanted = b"SUPPORT_USB_DEBIAN_REJECTED" if args.reject else b"SUPPORT_USB_DEBIAN_SELECTED /dev/nvme0n1"
        assert wanted in log, log[-4096:]
        assert digest(target) == target_before
        assert digest(spare) == spare_before
        print(wanted.decode() + "; both disks stayed unchanged while the guard ran")


if __name__ == "__main__":
    main()
