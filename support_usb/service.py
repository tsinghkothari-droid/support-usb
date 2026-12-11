"""Shared operations for the graphical console, CLI, and AI tools."""
from . import catalog, transport
from .diagnostics import diagnostic


INSTALLATION_RECIPES = {
    "ubuntu": {
        "installer_url": "https://releases.ubuntu.com/24.04/ubuntu-24.04.4-desktop-amd64.iso",
        "guide_url": "https://github.com/tsinghkothari-droid/support-usb/blob/main/docs/UBUNTU-INSTALL.md",
        "guide_label": "Ubuntu Desktop 24.04 installation guide",
        "steps": [
            "Verify and write the official Ubuntu Desktop 24.04 amd64 installer to a separate USB.",
            "Capture the intended internal disk on the selected computer.",
            "Follow the guide to prepare the private Ubuntu seed. Choose Wi-Fi or Hermes setup if needed.",
            "Boot the installer with the seed and review the installer’s erase confirmation.",
        ],
    },
    "fedora": {
        "installer_url": ("https://download.fedoraproject.org/pub/fedora/linux/releases/44/Everything/x86_64/iso/"
                          "Fedora-Everything-netinst-x86_64-44-1.7.iso"),
        "guide_url": "https://github.com/tsinghkothari-droid/support-usb/blob/main/docs/FEDORA-INSTALL.md",
        "guide_label": "Fedora 44 Workstation installation guide",
        "steps": [
            "Verify and write the Fedora 44 Everything amd64 network installer to a separate USB.",
            "Connect wired Ethernet and capture the intended internal disk on the selected computer.",
            "Generate the private Kickstart and put it on a separate FAT volume named SUPPORTKS.",
            "Follow the guide to select the Kickstart at boot. The installer checks the machine and disk before erasing.",
        ],
    },
    "debian": {
        "installer_url": "https://www.debian.org/distrib/netinst",
        "guide_url": "https://github.com/tsinghkothari-droid/support-usb/blob/main/docs/DEBIAN-INSTALL.md",
        "guide_label": "Debian 13 installation guide",
        "steps": [
            "Verify the official Debian 13 amd64 netinst image and connect a wired network.",
            "Capture the intended internal disk on the selected computer.",
            "Follow the guide to create the private seed, choose a desktop, and prepare the USB image.",
            "Boot the prepared installer and follow the guide to load the seed. Debian checks the machine and disk before erasing.",
        ],
    },
}
MANUAL_INSTALLATION_STEPS = [
    "Download the image from the official distribution site.",
    "Verify its signature and checksum using the official instructions.",
    "Write the image to a separate USB with a compatible image writer.",
    "Boot the installer and explicitly select the installation disk.",
]


class Service:
    def __init__(self, store, runner=transport.execute):
        self.store = store
        self.runner = runner

    def diagnose(self, device_id, name):
        device = self.store.device(device_id, require_active=True)
        command = diagnostic(device["platform"], name)
        packet = {"operation": "diagnostic", "name": name, "command": command, "timeout": 45}
        self.store.record("diagnostic_started", device_id, {"name": name})
        result = self.runner(device, self.store.identity, packet)
        if device.get("local_hostname") and result["exit_code"] == 255:
            candidates = [host for host in transport.resolve_local(device["local_hostname"]) if host != device["host"]]
            for host in candidates[:2]:
                # Recheck expiry and revocation before contacting another address.
                current = self.store.device(device_id, require_active=True)
                if (current["host"] != device["host"]
                        or current.get("local_hostname") != device["local_hostname"]):
                    break
                recovered = self.runner(device | {"host": host}, self.store.identity, packet | {"timeout": 10})
                if recovered["exit_code"] == 0 and not recovered["timed_out"]:
                    self.store.save_verified_address(device, host)
                    result = recovered
                    break
        self.store.record("diagnostic_finished", device_id, {"name": name, "exit_code": result["exit_code"]})
        return result

    def reconnect(self, device_id, address, local_hostname=None):
        device = self.store.device(device_id, require_active=True)
        host = transport.host_address(address)
        if local_hostname:
            local_hostname = transport.local_hostname(local_hostname)
        command = diagnostic(device["platform"], "system")
        result = self.runner(device | {"host": host}, self.store.identity,
                             {"operation": "diagnostic", "name": "system", "command": command, "timeout": 10})
        if result["exit_code"] != 0 or result["timed_out"]:
            raise ValueError("Could not verify the saved SSH identity and sign in at this address.")
        return self.store.save_verified_address(device, host, local_hostname=local_hostname)

    def run_command(self, device_id, command):
        device = self.store.device(device_id, require_active=True)
        if device["mode"] != "delegated":
            raise PermissionError("The owner has not enabled timed AI control for this computer")
        job = self.store.propose(device_id, command)
        return self.approve(job["id"], job["digest"], delegated=True)

    def approve(self, job_id, digest, *, delegated=False):
        job = self.store.claim(job_id, digest, delegated=delegated)
        try:
            device = self.store.device(job["device_id"], require_active=True)
            result = self.runner(device, self.store.identity,
                                 {"operation": "exec", "command": job["command"], "timeout": 120})
        except Exception as error:
            result = {"exit_code": -1, "stdout": "", "stderr": str(error), "timed_out": False, "truncated": False}
        self.store.finish(job_id, result)
        return self.store.job(job_id)

    def installation_plan(self, device_id, distribution_id):
        device = self.store.device(device_id, require_active=True)
        distro = catalog.distribution(distribution_id)
        recipe = INSTALLATION_RECIPES.get(distribution_id)
        self.store.record("install_plan_created", device_id, {"distribution": distribution_id})
        return {"device_id": device_id, "device_label": device["label"], "host_fingerprint": device["fingerprint"],
                "distribution": distro, "state": "planning_only", "writes_disk": False,
                "next_steps": list(recipe["steps"] if recipe else MANUAL_INSTALLATION_STEPS),
                "installer_url": recipe["installer_url"] if recipe else distro["url"],
                "guide_url": recipe["guide_url"] if recipe else None,
                "guide_label": recipe["guide_label"] if recipe else None,
                "limitation": "Complete these steps on the selected computer using the installer."}
