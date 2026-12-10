"""Shared operations for the graphical console, CLI, and AI tools."""
from . import catalog, transport
from .diagnostics import diagnostic


class Service:
    def __init__(self, store, runner=transport.execute):
        self.store = store
        self.runner = runner

    def diagnose(self, device_id, name):
        device = self.store.device(device_id, require_active=True)
        command = diagnostic(device["platform"], name)
        self.store.record("diagnostic_started", device_id, {"name": name})
        result = self.runner(device, self.store.identity,
                             {"operation": "diagnostic", "name": name, "command": command, "timeout": 45})
        self.store.record("diagnostic_finished", device_id, {"name": name, "exit_code": result["exit_code"]})
        return result

    def reconnect(self, device_id, address):
        device = self.store.device(device_id, require_active=True)
        host = transport.host_address(address)
        command = diagnostic(device["platform"], "system")
        result = self.runner(device | {"host": host}, self.store.identity,
                             {"operation": "diagnostic", "name": "system", "command": command, "timeout": 10})
        if result["exit_code"] != 0 or result["timed_out"]:
            raise ValueError("Could not verify the saved SSH identity and sign in at this address.")
        return self.store.save_verified_address(device, host)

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
        self.store.record("install_plan_created", device_id, {"distribution": distribution_id})
        return {"device_id": device_id, "device_label": device["label"], "host_fingerprint": device["fingerprint"],
                "distribution": distro, "state": "planning_only", "writes_disk": False,
                "next_steps": ["Download the image from the official distribution site.",
                               "Verify its signature and checksum using the linked official instructions.",
                               "Copy it to a separately prepared Ventoy drive.",
                               "Boot that image and explicitly select the installation disk."],
                "limitation": "This prototype does not partition disks or automate distribution installation."}
