"""Save or display reports from the Linux recovery environment."""

import os
from pathlib import Path
import subprocess


def save_report(path, report):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output_file:
        output_file.write(report)


def desktop_report(report, shareable, *, title, filename, saved_message):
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
             "--filename", str(Path.home() / filename)],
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
        subprocess.run(["zenity", "--info", "--text", saved_message], check=False)
        return
