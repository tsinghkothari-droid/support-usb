"""Bounded process output, independent of the amount a remote process writes."""
import os
import signal
import subprocess
import threading


def run_bounded(args, timeout, *, group=False):
    limit = 65536
    buffers = [bytearray(), bytearray()]
    overflow = [False, False]
    process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=group and os.name == "posix")

    def read(stream, index):
        try:
            while chunk := stream.read(8192):
                remaining = limit - len(buffers[index])
                buffers[index].extend(chunk[:remaining])
                overflow[index] |= len(chunk) > remaining
        finally:
            stream.close()

    readers = [threading.Thread(target=read, args=(stream, index), daemon=True)
               for index, stream in enumerate((process.stdout, process.stderr))]
    for reader in readers:
        reader.start()
    timed_out = False
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        if group and os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        elif process.poll() is None:
            process.kill()
        process.wait()
    for reader in readers:
        reader.join(timeout=3)
    return {"exit_code": 124 if timed_out else process.returncode,
            "stdout": buffers[0].decode(errors="replace"), "stderr": buffers[1].decode(errors="replace"),
            "timed_out": timed_out, "truncated": any(overflow)}
