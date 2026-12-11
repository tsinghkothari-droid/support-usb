"""Describe the Debian packages in the recovery image as a CycloneDX BOM."""

import argparse
import json
from pathlib import Path
import re
from urllib.parse import quote


IMAGE_NAME = "support-usb-amd64.iso"


def package_components(manifest):
    components = {}
    for line in manifest.splitlines():
        binary, version, _source, _source_version, *architecture = line.split("\t")
        name, _, suffix = binary.partition(":")
        arch = architecture[0] if architecture else suffix
        if not name or not version or len(architecture) > 1 or (suffix and arch != suffix):
            raise ValueError(f"Invalid Debian package record for {binary}")
        qualifiers = ("arch=" + quote(arch, safe="") + "&" if arch else "") + "distro=trixie"
        purl = f"pkg:deb/debian/{quote(name, safe='')}@{quote(version, safe='')}?{qualifiers}"
        if purl in components:
            raise ValueError(f"Duplicate Debian package: {binary}")
        components[purl] = {"type": "file", "bom-ref": purl, "name": name, "version": version, "purl": purl}
    if not components:
        raise ValueError("The Debian package manifest is empty")
    return [components[purl] for purl in sorted(components)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="The directory containing the recovery release files")
    root = parser.parse_args().directory
    checksums = (root / "SHA256SUMS").read_text()
    digest, = re.findall(rf"^([a-f0-9]{{64}})  {re.escape(IMAGE_NAME)}$", checksums, flags=re.MULTILINE)
    image = json.loads((root / "image-build.json").read_text())
    bom = {
        "$schema": "https://cyclonedx.org/schema/bom-1.6.schema.json",
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "version": 1,
        "metadata": {
            "component": {
                "type": "operating-system",
                "bom-ref": "support-usb-recovery-iso",
                "name": IMAGE_NAME,
                "version": image["source_commit"],
                "hashes": [{"alg": "SHA-256", "content": digest}],
            }
        },
        "components": package_components((root / "packages.txt").read_text()),
        "compositions": [{"aggregate": "incomplete", "assemblies": ["support-usb-recovery-iso"]}],
    }
    (root / "recovery-packages.cdx.json").write_text(json.dumps(bom, indent=2) + "\n")


if __name__ == "__main__":
    main()
