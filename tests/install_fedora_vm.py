"""Install Fedora Workstation in an isolated VM and verify both virtual disks."""

import argparse
from pathlib import Path
import re
import runpy
import shutil
import subprocess
from tempfile import TemporaryDirectory
from textwrap import indent

from install_ubuntu_vm import BOOT_UNIT, DISK_BYTES, DISK_GUID, MACHINE, PARTITION_GUID, ROOT, SERIAL, run_vm


BOOT_CHECK = """#!/bin/bash
set -euxo pipefail
. /etc/os-release
test "$ID" = fedora
test "$VERSION_ID" = 44
test "$(hostname)" = support-fedora
id supportowner >/dev/null
test "$(findmnt -n -o FSTYPE /)" = ext4
lsblk --raw --inverse --noheadings --output SERIAL "$(findmnt -n -o SOURCE /)" | grep -Fx SUPPORT_USB_TARGET >/dev/null
test "$(systemctl get-default)" = graphical.target
systemctl is-active --quiet display-manager.service
echo SUPPORT_USB_INSTALLED_BOOT_OK
systemctl --no-block poweroff
"""


def seed_volume(work, *, reject_mismatch=False):
    recipe = runpy.run_path(ROOT / "usb" / "Fedora-Kickstart.py")
    record = {
        "version": 1, "source": "windows", "machine": MACHINE,
        "disk": {"serial": SERIAL, "size": DISK_BYTES,
                 "partition_table": DISK_GUID, "partitions": [PARTITION_GUID]},
    }
    if reject_mismatch:
        record["machine"] = "a90a76f6-c2a8-469d-a662-873988efeeab"
    hash_value = subprocess.check_output(
        ["openssl", "passwd", "-6", "-stdin"], input="disposable-vm-only\n", text=True,
    ).strip()
    recipe_text = recipe["kickstart"](record, "support-fedora", "supportowner", hash_value)
    recipe_text = recipe_text.replace("graphical\n", "cmdline\n", 1)
    before, pre = recipe_text.split("%pre ", 1)
    options, guard = pre.split("\n", 1)
    guard, after = guard.split("\n%end", 1)
    recipe_text = f"""{before}%pre {options}
import subprocess
import traceback

with open("/dev/ttyS0", "w", buffering=1) as serial:
    serial.write("SUPPORT_USB_DISK_CHECK_STARTED\\n")
    try:
{indent(guard, "        ")}
    except (Exception, SystemExit) as error:
        traceback.print_exc(file=serial)
        if isinstance(error, SystemExit) and "different computer" in str(error):
            serial.write("SUPPORT_USB_DISK_CHECK_REJECTED\\n")
        else:
            subprocess.run(
                ["lsblk", "--bytes", "--output", "PATH,SIZE,SERIAL,TRAN,RM,RO,PTUUID,PARTUUID,MOUNTPOINTS"],
                stdout=serial, stderr=serial, timeout=15,
            )
        serial.write("SUPPORT_USB_INSTALL_ERROR\\n")
        raise
    serial.write("SUPPORT_USB_DISK_CHECK_PASSED\\n")
%end{after}"""
    recipe_text += f"""
%post --erroronfail --log=/root/support-usb-test-post.log
set -eu
cat >/usr/local/bin/support-usb-test-boot <<'BOOT'
{BOOT_CHECK}
BOOT
chmod 0755 /usr/local/bin/support-usb-test-boot
restorecon /usr/local/bin/support-usb-test-boot
cat >/etc/systemd/system/support-usb-test-boot.service <<'UNIT'
{BOOT_UNIT}
UNIT
restorecon /etc/systemd/system/support-usb-test-boot.service
systemctl enable support-usb-test-boot.service
%end
%post --nochroot --erroronfail
echo SUPPORT_USB_INSTALL_COMPLETE >/dev/ttyS0
%end
%onerror
for log in /tmp/support-usb-disk-check.log /tmp/anaconda.log /tmp/storage.log /tmp/packaging.log; do
    if test -f "$log"; then tail -n 20 "$log" >/dev/ttyS0; fi
done
echo SUPPORT_USB_INSTALL_ERROR >/dev/ttyS0
%end
"""
    seed = work / "ks.cfg"
    seed.write_text(recipe_text)
    volume = work / "supportks.img"
    with volume.open("xb") as stream:
        stream.truncate(64 * 1024**2)
    subprocess.run(["mformat", "-i", str(volume), "-T", "131072", "-F", "-v", "SUPPORTKS", "::"], check=True)
    subprocess.run(["mcopy", "-i", str(volume), str(seed), "::ks.cfg"], check=True)
    return volume


def fedora_target_unmounted(serial):
    _, marker, shutdown = serial.rpartition(b"SUPPORT_USB_INSTALL_COMPLETE")
    if not marker:
        return False
    shutdown = re.sub(rb"\x1b\[[0-?]*[ -/]*[@-~]", b"", shutdown)
    unmounted = {path for path in re.findall(rb"Unmounted [^\r\n]* - (/mnt/[^\r\n ]+)\.", shutdown)}
    return {b"/mnt/sysroot", b"/mnt/sysroot/boot", b"/mnt/sysroot/boot/efi", b"/mnt/sysimage"} <= unmounted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    parser.add_argument("--logs", type=Path, required=True)
    parser.add_argument("--reject-mismatch", action="store_true")
    args = parser.parse_args()
    iso = args.iso.resolve(strict=True)
    args.logs.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="support-fedora-") as directory:
        work = Path(directory)
        installer = ["xorriso", "-indev", str(iso)]
        for filename in ("vmlinuz", "initrd.img"):
            subprocess.run(installer + ["-osirrox", "on", "-extract", f"/images/pxeboot/{filename}",
                                        str(work / filename)], check=True)
        with iso.open("rb") as image:
            image.seek(16 * 2048)
            descriptor = image.read(2048)
        if descriptor[:7] != b"\x01CD001\x01":
            raise ValueError("The Fedora ISO lacks the expected primary volume descriptor")
        label = descriptor[40:72].decode("ascii").strip()
        if label != "Fedora-E-dvd-x86_64-44":
            raise ValueError(f"Unexpected Fedora ISO label: {label!r}")
        seed = seed_volume(work, reject_mismatch=args.reject_mismatch)
        nvram = work / "vars.fd"
        monitor = work / "qmp.sock"
        shutil.copyfile("/usr/share/OVMF/OVMF_VARS_4M.fd", nvram)
        target = work / "target.raw"
        with target.open("xb") as stream:
            stream.truncate(DISK_BYTES)
        subprocess.run(["sgdisk", f"--disk-guid={DISK_GUID}", "--new=1:2048:+256M",
                        "--typecode=1:0700", f"--partition-guid=1:{PARTITION_GUID}", str(target)], check=True)
        spare, blank = (work / f"{name}.qcow2" for name in ("spare", "blank"))
        for image in (spare, blank):
            subprocess.run(["qemu-img", "create", "-f", "qcow2", str(image), str(DISK_BYTES)], check=True)
        qemu = [
            "qemu-system-x86_64", "-machine", "q35", "-accel", "kvm", "-smp", "4", "-m", "6144",
            "-uuid", MACHINE, "-vga", "virtio", "-display", "none", "-monitor", "none", "-serial", "stdio",
            "-no-reboot", "-qmp", f"unix:{monitor},server=on,wait=off",
            "-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
            "-drive", f"if=pflash,format=raw,file={nvram}",
            "-drive", f"if=none,format=qcow2,id=spare,file={spare}",
            "-device", "nvme,drive=spare,serial=SUPPORT_USB_OTHER",
            "-drive", f"if=none,format=raw,id=target,file={target}",
            "-device", f"nvme,drive=target,serial={SERIAL},bootindex=1",
        ]
        media_label = label.replace(" ", r"\x20")
        install = qemu + [
            "-nic", "user,model=virtio-net-pci",
            "-kernel", str(work / "vmlinuz"), "-initrd", str(work / "initrd.img"),
            "-append", f"inst.stage2=hd:LABEL={media_label} inst.ks=hd:LABEL=SUPPORTKS:/ks.cfg "
                       "ip=dhcp inst.noshell console=tty0 console=ttyS0,115200",
            "-drive", f"if=none,id=installer,format=raw,media=cdrom,readonly=on,file={str(iso).replace(',', ',,')}",
            "-device", "ide-cd,bus=ide.0,drive=installer",
            "-device", "qemu-xhci,id=xhci",
            "-drive", f"if=none,id=seed,format=raw,readonly=on,file={seed}",
            "-device", "usb-storage,bus=xhci.0,drive=seed,removable=on",
        ]
        if args.reject_mismatch:
            original = work / "original.qcow2"
            subprocess.run(["qemu-img", "convert", "-f", "raw", "-O", "qcow2", str(target), str(original)], check=True)
            log = args.logs / "fedora-rejected.log"
            try:
                run_vm(install, log, 420, "SUPPORT_USB_INSTALL_COMPLETE", monitor=monitor, expect_installer=True)
            except RuntimeError:
                serial = log.read_bytes()
                if (b"SUPPORT_USB_DISK_CHECK_REJECTED" not in serial
                        or b"SUPPORT_USB_DISK_CHECK_PASSED" in serial
                        or b"SUPPORT_USB_INSTALL_COMPLETE" in serial):
                    raise
            else:
                raise RuntimeError("The installer accepted a disk record for another machine")
            subprocess.run(["qemu-img", "compare", str(original), str(target)], check=True)
            subprocess.run(["qemu-img", "compare", str(blank), str(spare)], check=True)
            print("PASS: Fedora rejected the wrong machine and both virtual disks remained unchanged")
            return
        run_vm(install, args.logs / "fedora-install.log", 2200, "SUPPORT_USB_INSTALL_COMPLETE",
               monitor=monitor, expect_installer=True, stop_when=fedora_target_unmounted)
        subprocess.run(["qemu-img", "compare", str(blank), str(spare)], check=True)
        print("PASS: Fedora left the spare disk unchanged during installation", flush=True)
        monitor.unlink(missing_ok=True)
        run_vm(qemu + ["-nic", "none"], args.logs / "fedora-first-boot.log", 350,
               "SUPPORT_USB_INSTALLED_BOOT_OK", monitor=monitor)
        print("PASS: Fedora Workstation started its graphical login from the chosen disk")


if __name__ == "__main__":
    main()
