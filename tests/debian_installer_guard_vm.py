"""Run the guard in the official Debian installer before partitioning."""

import argparse
from hashlib import sha256
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import time


ROOT = Path(__file__).resolve().parents[1]
MACHINE = "fd025d6d-e616-45a2-88ae-3fd05337c2ce"
DISK_GUID = "7d940828-c5e1-4bd8-8676-b5f52487523d"
PART_GUID = "68d20702-0fa1-4284-be6e-b53c3690ec88"
SERIAL = "SUPPORTDEBIANTARGET"
SIZE = 256 * 1024**2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path)
    parser.add_argument("--reject", action="store_true")
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    recipe = runpy.run_path(ROOT / "usb" / "Debian-Preseed.py")
    with TemporaryDirectory(prefix="support-usb-debian-") as directory:
        work = Path(directory)
        target, spare = work / "target.img", work / "spare.img"
        for disk in (target, spare):
            with disk.open("xb") as stream:
                stream.truncate(SIZE)
        subprocess.run(["sgdisk", "--clear", f"--disk-guid={DISK_GUID}", "--new=1:2048:+32M",
                        f"--partition-guid=1:{PART_GUID}", str(target)], check=True)
        before = [sha256(disk.read_bytes()).hexdigest() for disk in (target, spare)]
        record = {
            "version": 1, "source": "windows",
            "machine": MACHINE if not args.reject else "57bdb2e0-377c-4318-ab86-4c71f74090a1",
            "disk": {"serial": SERIAL, "size": SIZE, "partition_table": DISK_GUID, "partitions": [PART_GUID]},
        }
        guard = work / "guard.sh"
        guard.write_text(recipe["guard_for"](record))
        digest = subprocess.check_output(["openssl", "passwd", "-6", "-stdin"], text=True,
                                         input="fixture-only-password\n").strip()
        seed = work / "preseed.cfg"
        # The real installer executes the guard and must stop before writes in this fixture.
        hook = (
            "d-i partman/early_command string "
            "if /bin/sh /cdrom/support-usb-debian-guard.sh apply >/tmp/support-usb-selected; "
            "then echo SUPPORT_USB_DEBIAN_SELECTED $(cat /tmp/support-usb-selected) >/dev/ttyS0; "
            "else echo SUPPORT_USB_DEBIAN_REJECTED >/dev/ttyS0; fi; while :; do sleep 60; done"
        )
        config = recipe["seed"]("support-debian", "supportowner", digest, "xfce")
        seed.write_text("\n".join(hook if line.startswith("d-i partman/early_command ") else line
                                  for line in config.splitlines()) + "\n")
        for name in ("vmlinuz", "initrd.gz"):
            subprocess.run(["xorriso", "-indev", str(args.iso.resolve()), "-osirrox", "on",
                            "-extract", f"/install.amd/{name}", str(work / name)], check=True)
        image = work / "installer.iso"
        subprocess.run(["xorriso", "-indev", str(args.iso.resolve()), "-outdev", str(image),
                        "-boot_image", "any", "replay", "-map", str(seed), "/preseed.cfg",
                        "-map", str(guard), "/support-usb-debian-guard.sh"], check=True)
        command = [
            "qemu-system-x86_64", "-accel", "kvm", "-m", "2048", "-smp", "2",
            "-display", "none", "-serial", "stdio", "-monitor", "none", "-no-reboot",
            "-smbios", f"type=1,uuid={MACHINE}", "-nic", "user,model=e1000", "-cdrom", str(image),
            "-kernel", str(work / "vmlinuz"), "-initrd", str(work / "initrd.gz"),
            "-append", "auto=true priority=critical preseed/file=/cdrom/preseed.cfg console=ttyS0,115200n8",
            "-drive", f"if=none,id=target,format=raw,file={target}",
            "-device", f"nvme,drive=target,serial={SERIAL}",
            "-drive", f"if=none,id=spare,format=raw,file={spare}",
            "-device", "nvme,drive=spare,serial=SUPPORTDEBIANSPARE",
        ]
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
        assert [sha256(disk.read_bytes()).hexdigest() for disk in (target, spare)] == before
        print(wanted.decode() + "; both disks stayed unchanged while the guard ran")


if __name__ == "__main__":
    main()
