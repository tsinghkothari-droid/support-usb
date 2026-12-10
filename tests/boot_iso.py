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
    parser.add_argument("--log", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="support-usb-boot-") as directory:
        command = ["qemu-system-x86_64", "-accel", "tcg,thread=multi", "-m", "3072", "-smp", "2",
                   "-cdrom", str(args.iso.resolve()), "-boot", "d", "-display", "none", "-serial", "stdio",
                   "-monitor", "none", "-no-reboot", "-nic", "user,model=e1000"]
        if args.uefi:
            nvram = Path(directory)/"vars.fd"
            shutil.copyfile("/usr/share/OVMF/OVMF_VARS_4M.fd", nvram)
            command += ["-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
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
                send("printf %s " + payload + " | base64 -d > /tmp/support-boot-check.py; sudo python3 /tmp/support-boot-check.py")
                wait_for(rb"SUPPORT_USB_BOOT_OK", 240)
                print("PASS " + ("UEFI" if args.uefi else "BIOS") + " live boot, XFCE, networking, diagnostics, and session stop")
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
