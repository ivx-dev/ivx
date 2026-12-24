"""ivxemu.fleet: the emulator against the local development Mender server (the software
installation agent's server side): accept the device, upload artifacts, deploy them.

The server is Mender OSS from ground-station's mender/server/up.sh, behind https://localhost
(its own docker.mender.io certificate). The admin's personal access token comes from
IVXEMU_MENDER_ENV (default mender-admin.env in IVXEMU_HOME, MENDER_TOKEN=...).

    from ivxemu import fleet
    m = fleet.Mender()
    dev = m.wait_device(mac=VmConfig().address)  # the shared guest's; pending, then accept
    m.accept(dev)
    m.upload("launcher.mender")
    dep = m.deploy("ivx-side-launcher-1", [dev["id"]])
    m.wait_deployment(dep)

    python -m ivxemu.fleet devices | accept <device id> | upload <file> |
                           deploy <artifact name> <device id> | status <deployment id>
"""
import json
import os
import pathlib
import ssl
import time
import urllib.error
import urllib.request
import uuid

from ivxemu.places import place

MENDER_URL = os.environ.get("IVXEMU_MENDER_URL", "https://localhost")
MENDER_ENV = place("IVXEMU_MENDER_ENV", "mender-admin.env")
MENDER_CERT = place("IVXEMU_MENDER_CERT", "mender.crt")


def _token():
    for line in MENDER_ENV.read_text().splitlines():
        if line.startswith("MENDER_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"')
    raise RuntimeError(f"no MENDER_TOKEN in {MENDER_ENV}")


class MenderError(RuntimeError):
    pass


class Mender:
    def __init__(self, url=MENDER_URL, token=None):
        self.url = url.rstrip("/")
        self.token = token or _token()
        self.ctx = ssl.create_default_context(cafile=str(MENDER_CERT))
        self.ctx.check_hostname = False          # the cert names docker.mender.io; we dial localhost

    def _req(self, method, path, body=None, headers=None, raw=False):
        h = {"Authorization": f"Bearer {self.token}", **(headers or {})}
        data = body
        if body is not None and not isinstance(body, (bytes, bytearray)):
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(self.url + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, context=self.ctx, timeout=120) as resp:
                out = resp.read()
                loc = resp.headers.get("Location", "")
        except urllib.error.HTTPError as e:
            raise MenderError(f"{method} {path}: {e.code} {e.read().decode(errors='replace')[:300]}")
        if raw:
            return out, loc
        return json.loads(out) if out else {"location": loc}

    # ── devices ────────────────────────────────────────────────────────────────
    def devices(self, status=None):
        q = f"?status={status}&per_page=500" if status else "?per_page=500"
        return self._req("GET", "/api/management/v2/devauth/devices" + q)

    def find(self, **identity):
        """Devices whose identity data contains every given key=value (e.g. mac=...)."""
        out = []
        for d in self.devices():
            idd = d.get("identity_data") or {}
            if all(idd.get(k) == v for k, v in identity.items()):
                out.append(d)
        return out

    def wait_device(self, timeout=180.0, **identity):
        """Wait until a device with that identity has asked to be authorized."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            found = self.find(**identity)
            if found:
                return found[0]
            time.sleep(3)
        raise TimeoutError(f"no device with identity {identity} after {timeout} s")

    def accept(self, dev):
        """Accept a device's pending authentication set (all of them, if several)."""
        n = 0
        for a in dev.get("auth_sets", []):
            if a.get("status") == "pending":
                self._req("PUT", f"/api/management/v2/devauth/devices/{dev['id']}/auth/{a['id']}/status",
                          {"status": "accepted"})
                n += 1
        return n

    def status(self, dev_id):
        return self._req("GET", f"/api/management/v2/devauth/devices/{dev_id}")["status"]

    def inventory(self, dev_id):
        d = self._req("GET", f"/api/management/v1/inventory/devices/{dev_id}")
        return {a["name"]: a.get("value") for a in d.get("attributes", [])}

    # ── artifacts and deployments ────────────────────────────────────────────────
    def artifacts(self):
        return self._req("GET", "/api/management/v1/deployments/artifacts")

    def upload(self, path, description=""):
        path = pathlib.Path(path)
        b = uuid.uuid4().hex
        body = (f"--{b}\r\nContent-Disposition: form-data; name=\"description\"\r\n\r\n{description}\r\n"
                f"--{b}\r\nContent-Disposition: form-data; name=\"size\"\r\n\r\n{path.stat().st_size}\r\n"
                f"--{b}\r\nContent-Disposition: form-data; name=\"artifact\"; filename=\"{path.name}\"\r\n"
                f"Content-Type: application/octet-stream\r\n\r\n").encode() + path.read_bytes() + \
               f"\r\n--{b}--\r\n".encode()
        _, loc = self._req("POST", "/api/management/v1/deployments/artifacts", body,
                           {"Content-Type": f"multipart/form-data; boundary={b}"}, raw=True)
        return loc.rstrip("/").split("/")[-1]

    def deploy(self, artifact_name, device_ids, name=None, force=False):
        """force: install even where the device already reports this artifact (Mender
        otherwise marks those devices already-installed and skips them)."""
        body = {"name": name or f"{artifact_name}-{int(time.time())}",
                "artifact_name": artifact_name, "devices": list(device_ids)}
        if force:
            body["force_installation"] = True
        r = self._req("POST", "/api/management/v1/deployments/deployments", body)
        return r["location"].rstrip("/").split("/")[-1]

    def deployment(self, dep_id):
        return self._req("GET", f"/api/management/v1/deployments/deployments/{dep_id}")

    def deployment_devices(self, dep_id):
        return self._req("GET", f"/api/management/v1/deployments/deployments/{dep_id}/devices")

    def device_log(self, dep_id, dev_id):
        out, _ = self._req("GET", f"/api/management/v1/deployments/deployments/{dep_id}/devices/{dev_id}/log",
                           raw=True)
        return out.decode(errors="replace")

    def wait_deployment(self, dep_id, timeout=600.0):
        """Wait until the deployment finishes; returns its per-device list (status per device)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.deployment(dep_id).get("status") == "finished":
                return self.deployment_devices(dep_id)
            time.sleep(3)
        raise TimeoutError(f"deployment {dep_id} not finished after {timeout} s")


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(prog="python -m ivxemu.fleet")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("devices")
    a_ = sub.add_parser("accept"); a_.add_argument("device_id")
    u = sub.add_parser("upload"); u.add_argument("file")
    d = sub.add_parser("deploy"); d.add_argument("artifact"); d.add_argument("device_id", nargs="+")
    s = sub.add_parser("status"); s.add_argument("deployment_id")
    a = p.parse_args(argv)
    m = Mender()
    if a.cmd == "devices":
        for dev in m.devices():
            print(dev["id"], dev["status"], json.dumps(dev.get("identity_data")))
    elif a.cmd == "accept":
        dev = next(x for x in m.devices() if x["id"] == a.device_id)
        print(m.accept(dev), "auth set(s) accepted")
    elif a.cmd == "upload":
        print(m.upload(a.file))
    elif a.cmd == "deploy":
        print(m.deploy(a.artifact, a.device_id))
    else:
        print(json.dumps(m.deployment(a.deployment_id), indent=1))
        print(json.dumps(m.deployment_devices(a.deployment_id), indent=1))


if __name__ == "__main__":
    main()
