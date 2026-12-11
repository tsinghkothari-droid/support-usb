# Install Fedora Workstation on a chosen disk

This experimental adapter generates a Kickstart for Fedora 44 Workstation on an amd64 computer.
Use the official Fedora Everything network installer and a wired connection.
Test in a disposable virtual machine before using it on a physical disk.

1. Capture the intended internal disk using [the same Windows or Linux procedure as Ubuntu](UBUNTU-INSTALL.md).
2. Generate a private Kickstart. Enter the disk replacement confirmation and the Fedora account password.

   ```sh
   python3 usb/Fedora-Kickstart.py disk.json ks.cfg --hostname fedora-desktop --username supportowner
   ```

3. Verify the [Fedora Everything image](https://fedoraproject.org/everything/download).
   Write it to installer media. Put `ks.cfg` on a separate FAT volume labeled `SUPPORTKS`.
4. Boot the selected computer from the Fedora media. In the installer menu, append the following to the kernel command line.

   ```text
   inst.ks=hd:LABEL=SUPPORTKS:/ks.cfg
   ```

5. Let the installer power off. Remove the installer and Kickstart media, then power on the computer.

The adapter checks the machine and disk record before it tells Anaconda which disk to use.
The bootloader and the entire installation are restricted to the matched disk.
If verification fails, check `/tmp/support-usb-disk-check.log` in the installer environment.
Keep the Kickstart private because it includes a disk record and an account password hash.

The generated Fedora 44 file passed the upstream syntax validator.
The [matching-record VM](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48691385818/job/149667379893) installed Fedora, booted to graphical login from the intended disk, and left the spare disk unchanged.
The [wrong-record VM](https://github.com/tsinghkothari-droid/support-usb/actions/runs/48691385818/job/149667379498) refused installation and left both disks unchanged.
Physical Fedora installation is still pending.
