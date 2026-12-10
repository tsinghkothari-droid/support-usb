"""Private local state, target leases, and single-use approval records."""
import hashlib
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import re
import sqlite3
import subprocess
import time
import uuid

from . import transport


class Store:
    def __init__(self, directory):
        self.root = Path(directory).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root.chmod(0o700)
        self.database = self.root / "support.sqlite"
        self.identity = self.root / "controller_ed25519"
        self.token_file = self.root / "owner-token"
        if not self.token_file.exists():
            descriptor = os.open(self.token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w") as output:
                output.write(secrets.token_urlsafe(32))
        self.token = self.token_file.read_text().strip()
        if len(self.token) < 32:
            raise ValueError("Owner token is invalid")
        with self.connect() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY, document TEXT NOT NULL, expires REAL NOT NULL, revoked INTEGER DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, device_id TEXT NOT NULL, command TEXT NOT NULL,
                    digest TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL,
                    expires REAL NOT NULL, result TEXT
                );
                CREATE TABLE IF NOT EXISTS audit (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL,
                    event TEXT NOT NULL, device_id TEXT, details TEXT NOT NULL
                );
            ''')
        self.database.chmod(0o600)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.database, timeout=15)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def ensure_identity(self):
        if not self.identity.exists():
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "support-usb-controller",
                            "-f", str(self.identity)], check=True)
        self.identity.chmod(0o600)
        return transport.public_key(self.identity.with_suffix(".pub").read_text())

    def record(self, event, device_id=None, details=None):
        with self.connect() as db:
            db.execute("INSERT INTO audit(at,event,device_id,details) VALUES(?,?,?,?)",
                       (time.time(), event, device_id, json.dumps(details or {})))

    def pair(self, data):
        host = transport.host_address(data["host"])
        key = transport.public_key(data["host_key"])
        if not secrets.compare_digest(transport.fingerprint(key), data["verified_fingerprint"].strip()):
            raise ValueError("The fingerprint must match the one shown on the target computer")
        if data["platform"] not in ("linux", "windows") or data["transport"] not in ("session", "ssh"):
            raise ValueError("Unknown operating system or transport")
        if data["platform"] == "windows" and data["transport"] != "ssh":
            raise ValueError("Running Windows requires an existing owner-configured OpenSSH server")
        if data["mode"] not in ("diagnostics", "assisted", "delegated"):
            raise ValueError("Unknown access mode")
        minutes = int(data["minutes"])
        if not 1 <= minutes <= 120 or not 1 <= int(data["port"]) <= 65535:
            raise ValueError("Invalid session duration or port")
        if len(data["label"]) > 80:
            raise ValueError("Device label is too long")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.@\\-]{0,63}", data["username"]):
            raise ValueError("Invalid remote username")
        identifier = uuid.uuid4().hex
        document = {key: data[key] for key in ("label", "username", "platform", "transport", "mode")}
        document.update(id=identifier, host=host, port=int(data["port"]), host_key=key,
                        fingerprint=transport.fingerprint(key))
        if data.get("local_hostname"):
            document["local_hostname"] = transport.local_hostname(data["local_hostname"])
        expires = time.time() + minutes * 60
        with self.connect() as db:
            db.execute("INSERT INTO devices(id,document,expires) VALUES(?,?,?)",
                       (identifier, json.dumps(document), expires))
        self.record("paired", identifier, {"fingerprint": document["fingerprint"], "mode": data["mode"]})
        return self.device(identifier)

    def device(self, identifier, require_active=False):
        with self.connect() as db:
            row = db.execute("SELECT * FROM devices WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ValueError("Device not found")
        result = json.loads(row["document"])
        result.update(expires=row["expires"], active=not row["revoked"] and time.time() < row["expires"])
        if require_active and not result["active"]:
            raise PermissionError("This support session has expired or was revoked")
        return result

    def devices(self):
        with self.connect() as db:
            ids = [row["id"] for row in db.execute("SELECT id FROM devices ORDER BY rowid DESC")]
        return [self.device(identifier) for identifier in ids]

    def revoke(self, identifier):
        self.device(identifier)
        with self.connect() as db:
            db.execute("UPDATE devices SET revoked=1 WHERE id=?", (identifier,))
            db.execute("UPDATE jobs SET status='revoked' WHERE device_id=? AND status='pending'", (identifier,))
        self.record("revoked", identifier)

    def save_verified_address(self, device, host, *, local_hostname=None):
        identifier = device["id"]
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM devices WHERE id=?", (identifier,)).fetchone()
            if row is None or row["revoked"] or row["expires"] <= time.time():
                raise PermissionError("This support session has expired or was revoked")
            document = json.loads(row["document"])
            if (document["host"] != device["host"]
                    or document.get("local_hostname") != device.get("local_hostname")):
                raise ValueError("The address changed during verification. Try again.")
            document["host"] = host
            if local_hostname:
                document["local_hostname"] = local_hostname
            elif local_hostname == "":
                document.pop("local_hostname", None)
            db.execute("UPDATE devices SET document=? WHERE id=?", (json.dumps(document), identifier))
            details = json.dumps({"previous_host": device["host"], "host": host})
            db.execute("INSERT INTO audit(at,event,device_id,details) VALUES(?,?,?,?)",
                       (time.time(), "device_reconnected", identifier, details))
        return self.device(identifier)

    def propose(self, identifier, command):
        device = self.device(identifier, require_active=True)
        if device["mode"] not in ("assisted", "delegated"):
            raise PermissionError("This session permits diagnostics only")
        if not isinstance(command, str) or not command.strip() or len(command) > 8192 or "\x00" in command:
            raise ValueError("Command must contain 1–8192 characters without NUL bytes")
        job_id = uuid.uuid4().hex
        digest = hashlib.sha256((identifier + "\0" + command).encode()).hexdigest()
        now = time.time()
        with self.connect() as db:
            db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,NULL)",
                       (job_id, identifier, command, digest, "pending", now, min(now + 600, device["expires"])))
        self.record("command_proposed", identifier, {"job": job_id, "digest": digest})
        return self.job(job_id)

    def job(self, identifier):
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise ValueError("Job not found")
        result = dict(row)
        result["result"] = json.loads(result["result"]) if result["result"] else None
        return result

    def jobs(self):
        with self.connect() as db:
            ids = [row["id"] for row in db.execute("SELECT id FROM jobs ORDER BY created DESC LIMIT 50")]
        return [self.job(identifier) for identifier in ids]

    def claim(self, identifier, digest, *, delegated=False):
        job = self.job(identifier)
        self.device(job["device_id"], require_active=True)
        if not secrets.compare_digest(digest, job["digest"]):
            raise ValueError("The approved command does not match this request")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status,expires FROM jobs WHERE id=?", (identifier,)).fetchone()
            device = db.execute("SELECT expires,revoked,document FROM devices WHERE id=?", (job["device_id"],)).fetchone()
            if device["revoked"] or device["expires"] <= time.time():
                raise PermissionError("This support session has expired or was revoked")
            if delegated and json.loads(device["document"])["mode"] != "delegated":
                raise PermissionError("The owner has not enabled timed AI control for this computer")
            if row["status"] != "pending" or row["expires"] <= time.time():
                raise PermissionError("This approval expired or was already used")
            db.execute("UPDATE jobs SET status='running' WHERE id=?", (identifier,))
        self.record("command_delegated" if delegated else "command_approved", job["device_id"],
                    {"job": identifier, "digest": digest})
        return job

    def finish(self, identifier, result):
        with self.connect() as db:
            db.execute("UPDATE jobs SET status=?,result=? WHERE id=? AND status='running'",
                       ("finished" if result["exit_code"] == 0 else "failed", json.dumps(result), identifier))
        self.record("command_finished", self.job(identifier)["device_id"],
                    {"job": identifier, "exit_code": result["exit_code"]})

    def audit(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT * FROM audit ORDER BY sequence DESC LIMIT 100")]
