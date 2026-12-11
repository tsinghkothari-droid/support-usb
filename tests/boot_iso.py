"""Boot the actual live ISO in an isolated QEMU guest, then exercise the support endpoint."""
import argparse
import base64
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import tempfile
import time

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
if sys.argv[2] == 'check-network-report':
    output = run('runuser', '-u', 'support', '--', 'python3', '/opt/support-usb/Network-Check.py')
    assert 'Network devices' in output and 'IPv4 routes' in output and 'Unavailable:' not in output, output
if sys.argv[1] == 'usb':
    media = run('findmnt', '--noheadings', '--output', 'SOURCE', '--types', 'iso9660').splitlines()
    assert len(media) == 1, media
    ancestry = run('lsblk', '--inverse', '--noheadings', '--output', 'TRAN', media[0].strip())
    assert 'usb' in ancestry.split(), ancestry
key = pathlib.Path('/tmp/boot-test-controller')
run('ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(key))
card = json.loads(run('python3', '/opt/support-usb/session.py', 'start', '--controller-ip', '127.0.0.1',
                     '--public-key', str(key)+'.pub', '--mode', 'diagnostics', '--minutes', '1'))
scanned = transport.scan('127.0.0.1', 22222)
assert card['fingerprint'] == scanned['fingerprint']
device = dict(scanned, username='root', transport='session', platform='linux')
result = transport.execute(device, key, {'operation':'diagnostic','name':'system'})
assert result['exit_code'] == 0 and 'Debian' in result['stdout'], result
denied = transport.execute(device, key, {'operation':'exec','command':'id'})
assert denied['exit_code'] == 126, denied
run('python3', '/opt/support-usb/session.py', 'stop')
print('SUPPORT_USB_BOOT_OK', flush=True)
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("iso", type=Path)
    parser.add_argument("--uefi", action="store_true")
    parser.add_argument("--uefi-code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    parser.add_argument("--uefi-vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    parser.add_argument("--media", choices=("cdrom", "usb"), default="cdrom")
    parser.add_argument("--check-network-report", action="store_true")
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="support-usb-boot-") as directory:
        image = args.iso.resolve(strict=True)
        command = ["qemu-system-x86_64", "-accel", "tcg,thread=multi", "-m", "3072", "-smp", "2",
                   "-display", "none", "-serial", "stdio",
                   "-monitor", "none", "-no-reboot", "-nic", "user,model=e1000"]
        if args.media == "usb":
            drive_path = str(image).replace(",", ",,")
            command += ["-device", "qemu-xhci,id=xhci",
                        "-drive", f"if=none,id=live,format=raw,readonly=on,file={drive_path}",
                        "-device", "usb-storage,bus=xhci.0,drive=live,removable=on,bootindex=1"]
        else:
            command += ["-cdrom", str(image), "-boot", "d"]
        if args.uefi:
            nvram = Path(directory) / "vars.fd"
            shutil.copyfile(args.uefi_vars, nvram)
            code_path = str(args.uefi_code.resolve(strict=True)).replace(",", ",,")
            command += ["-drive", f"if=pflash,format=raw,readonly=on,file={code_path}",
                        "-drive", f"if=pflash,format=raw,file={nvram}"]
        with args.log.open("wb") as log:
            guest = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            buffer = bytearray()

            def wait_for(pattern, timeout=360):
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
                raise TimeoutError(f"Guest did not reach {pattern!r}. See {args.log}")

            def send(line):
                guest.stdin.write(line.encode()+b"\n")
                guest.stdin.flush()

            try:
                prompt = wait_for(rb"support-usb login:|support@support-usb[^\n]*\$")
                if b"login:" in prompt:
                    send("support")
                    prompt = wait_for(rb"Password:|support@support-usb[^\n]*\$", 60)
                    if b"Password:" in prompt:
                        send("live")
                        wait_for(rb"support@support-usb[^\n]*\$", 60)
                payload = base64.b64encode(GUEST_CHECK.encode()).decode()
                network_check = "check-network-report" if args.check_network_report else "skip-network-report"
                send("printf %s " + payload + " | base64 -d > /tmp/support-boot-check.py"
                     " && sudo python3 /tmp/support-boot-check.py " + args.media + " " + network_check)
                wait_for(rb"SUPPORT_USB_BOOT_OK", 240)
                firmware = "UEFI" if args.uefi else "BIOS"
                print(f"PASS {firmware} {args.media} live boot, XFCE, networking, diagnostics, and session stop")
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
