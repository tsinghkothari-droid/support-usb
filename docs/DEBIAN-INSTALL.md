# Debian 13 installation seed

This experimental installer path uses Debian's amd64 netinst image and a wired network.
It verifies the captured machine UUID, disk identifiers, size, and partition layout before selecting a disk.
The seed permits Debian to erase the selected disk after those checks pass.

[The Debian VM test](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48711883085) booted the installer using
UEFI, installed XFCE on the selected NVMe disk, and confirmed that a spare disk stayed unchanged. It also checked that
an identity mismatch stops before disk writes. Physical USB boot and the other desktop choices still need verification.

1. Capture the intended disk on the target using Support USB's `Install-Target.py` or the Windows disk capture tool.
2. Verify an official Debian 13 amd64 netinst image against Debian's signed checksums.
3. Make a private seed folder. The commands below choose XFCE and prompt for the new Debian account password.

   ```sh
   umask 077
   python3 usb/Debian-Preseed.py target.json private-seed --hostname support-debian --username supportowner
   xorriso -indev debian-13-amd64-netinst.iso -outdev debian-support.iso \
     -boot_image any replay -map private-seed/preseed.cfg /preseed.cfg \
     -map private-seed/support-usb-debian-guard.sh /support-usb-debian-guard.sh
   ```

4. Write the prepared image to the installer USB and boot the intended PC. At the Debian UEFI menu, highlight **Install**
   and press **e**. Add `auto=true priority=critical preseed/file=/cdrom/preseed.cfg` to the Linux line before `---`.
   Press **F10** to boot that entry.
5. If the guard stops, check that the target and layout match the record. Reboot before you retry.

The prepared image contains the account password hash and the machine and disk identifiers. Store it privately and remove it
from the USB before reusing that media. The installer uses English, a US keyboard, UTC, and the selected desktop.

[Debian netinst images](https://www.debian.org/distrib/netinst) ·
[Debian image verification](https://www.debian.org/CD/verify) ·
[Debian installer automation guide](https://www.debian.org/releases/trixie/amd64/apb.en.html)
