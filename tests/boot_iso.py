"""Boot the actual live ISO in an isolated QEMU guest, then exercise the support endpoint."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import select
import shutil
import socket
import subprocess
import tempfile
import time

OVMF_DIR = Path("/usr/share/OVMF")

GUEST_CHECK = r'''
import json, pathlib, subprocess, sys, time
sys.path.insert(0, '/opt/support-usb')
from support_usb import transport
def run(*args):
    return subprocess.check_output(args, text=True)
for attempt in range(60):
    if subprocess.run(['pgrep', '-x', 'xfce4-session'], stdout=subprocess.DEVNULL).returncode == 0:
        break
    time.sleep(2)
else:
    raise AssertionError('XFCE desktop did not start')
assert run('systemctl', 'is-active', 'lightdm').strip() == 'active'
assert run('systemctl', 'is-active', 'NetworkManager').strip() == 'active'
assert run('systemctl', 'show', 'ssh.service', '--property=LoadState', '--value').strip() == 'masked'
if sys.argv[3] == 'secure-boot':
    efivars = pathlib.Path('/sys/firmware/efi/efivars')
    efi_global = '8be4df61-93ca-11d2-aa0d-00e098032b8c'
    # efivarfs starts each file with four attribute bytes, followed by the value.
    assert (efivars / ('SecureBoot-' + efi_global)).read_bytes()[4:] == b'\x01', 'Secure Boot is disabled'
    assert (efivars / ('SetupMode-' + efi_global)).read_bytes()[4:] == b'\x00', 'UEFI is in setup mode'
if sys.argv[2] == 'check-network-report':
    output = run('runuser', '-u', 'support', '--', 'python3', '/opt/support-usb/Network-Check.py',
                 '--controller', '127.0.0.1')
    for section in ('Network devices', 'PCI network devices and drivers', 'USB devices', 'USB drivers', 'IPv4 routes'):
        assert section in output, output
    assert 'Kernel driver in use: e1000' in output and 'Mass Storage' in output, output
    assert 'Unavailable:' not in output, output
    assert 'Linux has a route to the controller address.' in output, output
    report = pathlib.Path('/tmp/support-usb-shareable-network.txt')
    run('runuser', '-u', 'support', '--', 'python3', '/opt/support-usb/Network-Check.py',
        '--controller', '127.0.0.1', '--save', str(report))
    saved = report.read_text()
    assert 'Linux has a route to the controller address.' in saved, saved
    assert 'PCI network device IDs' in saved and 'USB device IDs' in saved, saved
    assert '127.0.0.1' not in saved, saved
    assert report.stat().st_mode & 0o777 == 0o600
if sys.argv[1] == 'usb':
    media = run('findmnt', '--noheadings', '--output', 'SOURCE', '--types', 'iso9660').splitlines()
    assert len(media) == 1, media
    ancestry = run('lsblk', '--inverse', '--noheadings', '--output', 'TRAN', media[0].strip())
    assert 'usb' in ancestry.split(), ancestry
key = pathlib.Path('/tmp/boot-test-controller')
run('ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(key))
if sys.argv[2] == 'check-network-report':
    output = subprocess.run(
        ['runuser', '-u', 'support', '--', 'sh', '/opt/support-usb/Start-Linux.sh', '--terminal'],
        input=str(key) + '.pub\n127.0.0.1\n\ny\n', check=True, text=True, capture_output=True,
    ).stdout
    card = json.loads(output[output.index('{\n'):])
    assert card['mode'] == 'diagnostics', card
else:
    card = json.loads(run('python3', '/opt/support-usb/session.py', 'start', '--controller-ip', '127.0.0.1',
                         '--public-key', str(key)+'.pub', '--mode', 'diagnostics', '--minutes', '1'))
scanned = transport.scan('127.0.0.1', 22222)
assert card['fingerprint'] == scanned['fingerprint']
device = dict(scanned, username='root', transport='session', platform='linux')
result = transport.execute(device, key, {'operation':'diagnostic','name':'system'})
assert result['exit_code'] == 0 and 'Debian' in result['stdout'], result
denied = transport.execute(device, key, {'operation':'exec','command':'id'})
assert denied['exit_code'] == 126, denied
if sys.argv[2] == 'check-network-report':
    run('runuser', '-u', 'support', '--', 'sh', '/opt/support-usb/Stop-Linux.sh', '--terminal')
else:
    run('python3', '/opt/support-usb/session.py', 'stop')
print('SUPPORT_USB_BOOT_OK', flush=True)
'''


def attach_usb(monitor):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(10)
        connection.connect(str(monitor))
        with connection.makefile("rwb") as stream:
            assert "QMP" in json.loads(stream.readline())
            for command in (
                {"execute": "qmp_capabilities"},
                {"execute": "device_add", "arguments": {
                    "driver": "usb-storage", "bus": "xhci.0", "drive": "live", "removable": True,
                }},
            ):
                stream.write(json.dumps(command).encode() + b"\r\n")
                stream.flush()
                while True:
                    reply = json.loads(stream.readline())
                    if "error" in reply:
                        raise RuntimeError(f"QEMU USB attachment failed: {reply['error']}")
                    if "return" in reply:
                        break


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("iso", type=Path)
    firmware_modes = parser.add_mutually_exclusive_group()
    firmware_modes.add_argument("--uefi", action="store_true")
    firmware_modes.add_argument("--secure-boot", action="store_true")
    parser.add_argument("--uefi-code", type=Path)
    parser.add_argument("--uefi-vars", type=Path)
    parser.add_argument("--media", choices=("cdrom", "usb"), default="cdrom")
    parser.add_argument("--check-network-report", action="store_true")
    parser.add_argument("--late-usb", action="store_true", help="Connect the USB after local media scanning starts")
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    if args.late_usb and (args.media != "usb" or args.uefi or args.secure_boot):
        parser.error("--late-usb requires USB media and the direct-kernel boot test")
    with tempfile.TemporaryDirectory(prefix="support-usb-boot-") as directory:
        image = args.iso.resolve(strict=True)
        command = ["qemu-system-x86_64", "-accel", "tcg,thread=multi", "-m", "3072", "-smp", "2",
                   "-display", "none", "-serial", "stdio",
                   "-monitor", "none", "-no-reboot", "-nic", "user,model=e1000"]
        if args.media == "usb":
            drive_path = str(image).replace(",", ",,")
            command += ["-device", "qemu-xhci,id=xhci",
                        "-drive", f"if=none,id=live,format=raw,readonly=on,file={drive_path}"]
            if args.late_usb:
                work = Path(directory)
                monitor = work / "monitor.sock"
                for name in ("vmlinuz", "initrd.img"):
                    subprocess.run(["xorriso", "-indev", str(image), "-osirrox", "on",
                                    "-extract", f"/live/{name}", str(work / name)], check=True)
                command += ["-kernel", str(work / "vmlinuz"), "-initrd", str(work / "initrd.img"),
                            "-append", "boot=live components username=support hostname=support-usb "
                                       "locales=en_US.UTF-8 console=tty0 console=ttyS0,115200",
                            "-qmp", f"unix:{monitor},server=on,wait=off"]
            else:
                command += ["-device", "usb-storage,bus=xhci.0,drive=live,removable=on,bootindex=1"]
        else:
            command += ["-cdrom", str(image), "-boot", "d"]
        if args.uefi or args.secure_boot:
            nvram = Path(directory) / "vars.fd"
            code_name = "OVMF_CODE_4M.secboot.fd" if args.secure_boot else "OVMF_CODE_4M.fd"
            vars_name = "OVMF_VARS_4M.ms.fd" if args.secure_boot else "OVMF_VARS_4M.fd"
            shutil.copyfile(args.uefi_vars or OVMF_DIR / vars_name, nvram)
            code = args.uefi_code or OVMF_DIR / code_name
            code_path = str(code.resolve(strict=True)).replace(",", ",,")
            if args.secure_boot:
                command += ["-machine", "q35,smm=on", "-global", "driver=cfi.pflash01,property=secure,value=on"]
            command += ["-drive", f"if=pflash,format=raw,readonly=on,file={code_path}",
                        "-drive", f"if=pflash,format=raw,file={nvram}"]
        with args.log.open("wb") as log:
            guest = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            buffer = bytearray()

            def wait_for(pattern, timeout=360, *, required=True):
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    match = re.search(pattern, buffer)
                    if match:
                        matched = bytes(match.group())
                        del buffer[:match.end()]
                        return matched
                    if guest.poll() is not None:
                        raise RuntimeError(f"QEMU stopped with {guest.returncode}")
                    ready, _, _ = select.select([guest.stdout], [], [], 1)
                    if ready:
                        data = os.read(guest.stdout.fileno(), 65536)
                        log.write(data)
                        log.flush()
                        buffer.extend(data)
                        if len(buffer) > 2_000_000:
                            del buffer[:-1_000_000]
                if required:
                    raise TimeoutError(f"Guest did not reach {pattern!r}. See {args.log}")
                return None

            def send(line):
                guest.stdin.write(line.encode()+b"\n")
                guest.stdin.flush()

            try:
                if args.late_usb:
                    wait_for(rb"Looking for the recovery USB")
                    failure = wait_for(rb"Unable to find a medium containing a live file system", 80, required=False)
                    if failure:
                        raise RuntimeError("Live filesystem search ended before the late USB arrived")
                    attach_usb(monitor)
                    print("Attached the recovery USB after 80 seconds of scanning", flush=True)
                prompt = wait_for(rb"support-usb login:|support@support-usb[^\n]*\$")
                if b"login:" in prompt:
                    send("support")
                    prompt = wait_for(rb"Password:|support@support-usb[^\n]*\$", 60)
                    if b"Password:" in prompt:
                        send("live")
                        wait_for(rb"support@support-usb[^\n]*\$", 60)
                payload = base64.b64encode(GUEST_CHECK.encode()).decode()
                network_check = "check-network-report" if args.check_network_report else "skip-network-report"
                firmware = "secure-boot" if args.secure_boot else "uefi" if args.uefi else "bios"
                send("printf %s " + payload + " | base64 -d > /tmp/support-boot-check.py"
                     f" && sudo python3 /tmp/support-boot-check.py {args.media} {network_check} {firmware}")
                wait_for(rb"SUPPORT_USB_BOOT_OK", 240)
                print(f"PASS {firmware.upper()} {args.media} live boot, XFCE, networking, diagnostics, and session stop")
            finally:
                guest.terminate()
                try:
                    guest.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    guest.kill()
                    guest.wait()
                guest.stdin.close()
                guest.stdout.close()


if __name__ == "__main__":
    main()
