import unittest

from install_fedora_vm import fedora_target_unmounted


class FedoraVmShutdownTests(unittest.TestCase):
    def test_completion_requires_all_target_mounts_to_be_unmounted_after_installation(self):
        marker = b"SUPPORT_USB_INSTALL_COMPLETE\r\n"
        messages = [
            b"[ OK ] Unmounted \x1b[0;1;39mmnt-sysroot.mount\x1b[0m - /mnt/sysroot.\r\n",
            b"[ OK ] Unmounted mnt-sysroot-boot.mount - /mnt/sysroot/boot.\r\n",
            b"[ OK ] Unmounted mnt-sysroot-boot-efi.mount - /mnt/sysroot/boot/efi.\r\n",
            b"[ OK ] Unmounted mnt-sysimage.mount - /mnt/sysimage.\r\n",
        ]
        self.assertTrue(fedora_target_unmounted(marker + b"".join(messages)))
        self.assertFalse(fedora_target_unmounted(b"".join(messages) + marker))
        self.assertFalse(fedora_target_unmounted(marker + b"".join(messages[:-1])))
        self.assertFalse(fedora_target_unmounted(marker + b"Unmounting /mnt/sysroot.\r\n"))
