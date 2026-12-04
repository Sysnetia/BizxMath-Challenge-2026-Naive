"""Exercise the public release on CPU with an empty credential environment and no egress."""
import argparse
import errno
import ipaddress
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
# TEST-NET-1 is reserved for documentation (RFC 5737). The guard intercepts it locally.
CONTROL = ("192.0.2.1", 443)


def verify_linux_isolation():
    if sys.platform != "linux" or os.geteuid() == 0:
        raise RuntimeError("Run in an unprivileged Linux network namespace")
    interfaces = {line.split(":", 1)[0].strip() for line in Path("/proc/net/dev").read_text().splitlines()[2:]}
    if interfaces != {"lo"}:
        raise RuntimeError("Expected a loopback-only network namespace")
    with socket.socket() as probe:
        probe.settimeout(1)
        if probe.connect_ex(CONTROL) not in (errno.ENETUNREACH, errno.EHOSTUNREACH):
            raise RuntimeError("The kernel did not reject the external route")


def install_guard():
    denied = []

    def guard(event, args):
        if event in {"subprocess.Popen", "os.system", "os.posix_spawn", "os.spawn", "os.exec"}:
            denied.append(event)
            raise PermissionError("Child processes are outside this verification")
        if event not in {"socket.connect", "socket.sendto", "socket.getaddrinfo", "socket.gethostbyname"}:
            return
        if event in {"socket.connect", "socket.sendto"}:
            address = args[-1]
            if not isinstance(address, tuple):  # AF_UNIX
                return
            host = address[0]
        else:
            host = args[0]
        if host == "localhost":
            return
        try:
            if ipaddress.ip_address(host).is_loopback:
                return
        except ValueError:
            pass
        denied.append(event)
        raise PermissionError("Outbound networking disabled for release verification")

    sys.addaudithook(guard)
    return denied


def verify(data, temp):
    from fastapi.testclient import TestClient
    from src.platform_data.api import create_app
    from src.platform_data.etl import PUBLIC_FILES, sync

    inputs = temp / "data"
    for name in (*PUBLIC_FILES, "metadata/azure_publication.json"):
        path = inputs / name
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(data / name, path)
    receipt = json.loads((inputs / "metadata/azure_publication.json").read_bytes())
    expected = sum(view["observations"] for view in receipt["views"].values())
    db = temp / "verified.sqlite3"
    release = sync(inputs, db)
    replay = sync(inputs, db)
    if release["status"] != "UPDATED" or replay["status"] != "NO_CHANGE" or replay["changed_rows"]:
        raise RuntimeError("Expected an initial release and an idempotent rerun")

    with TestClient(create_app(db, data_dir=inputs)) as client:
        response = client.get("/api/v1/observations", params={"limit": 1})
        response.raise_for_status()
        observations = response.json()
        head = client.get("/api/v1/release")
        head.raise_for_status()
        if not expected or observations["total"] != expected or not observations["items"]:
            raise RuntimeError("The API does not serve the approved observations")
        if head.json()["release_id"] != release["release_id"] or replay["release_id"] != release["release_id"]:
            raise RuntimeError("The API or replay refers to another release")
        for path in ("/", "/assets/app.js", "/api/v1/industry", "/api/v1/reports"):
            client.get(path).raise_for_status()
    return {"release": release["release_id"], "observations": expected, "replay": replay["status"]}


def dependency_closure():
    from importlib.metadata import distribution
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name

    blocked = {"openai", "anthropic", "google-generativeai", "google-genai", "litellm",
               "langchain-openai", "azure-ai-openai", "cohere", "mistralai", "deepseek"}
    queue = []
    for profile in (ROOT / "requirements").glob("*.txt"):
        for line in profile.read_text().splitlines():
            spec = line.split("#", 1)[0].strip()
            if spec and not spec.startswith("-r "):
                requirement = Requirement(spec)
                if requirement.marker is None or requirement.marker.evaluate():
                    queue.append(requirement)
    seen = set()
    while queue:
        requirement = queue.pop()
        name = canonicalize_name(requirement.name)
        key = (name, tuple(sorted(requirement.extras)))
        if name in blocked:
            raise RuntimeError("Commercial AI dependency: " + name)
        package = distribution(name)
        if requirement.specifier and not requirement.specifier.contains(package.version, prereleases=True):
            raise RuntimeError("Installed version differs from requirement: " + str(requirement))
        if key in seen:
            continue
        seen.add(key)
        for child in map(Requirement, package.requires or []):
            if child.marker is None or any(child.marker.evaluate({"extra": e})
                                           for e in {"", *requirement.extras}):
                queue.append(child)
    return len({name for name, _ in seen})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-linux-netns", action="store_true")
    parser.add_argument("--check-dependencies", action="store_true",
                        help="Check the installed dependency closure of all repository profiles")
    args = parser.parse_args()
    if args.check_dependencies:
        print(json.dumps({"audited_distributions": dependency_closure()}))
    if args.require_linux_netns:
        verify_linux_isolation()
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="bizmath-no-ai-") as tmp:
        # Keep runtime necessities only. No API, database or cloud credentials are inherited.
        keep = {k: v for k, v in os.environ.items() if k.upper() in {
            "SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"
        }}
        os.environ.clear()
        os.environ.update(keep, HOME=tmp, USERPROFILE=tmp, APPDATA=tmp, LOCALAPPDATA=tmp,
                          XDG_CONFIG_HOME=tmp, CUDA_VISIBLE_DEVICES="")
        denied = install_guard()
        try:
            with socket.socket() as probe:
                probe.connect(CONTROL)
        except PermissionError:
            pass
        if denied != ["socket.connect"]:
            raise RuntimeError("Python networking negative control failed")
        denied.clear()
        result = verify(ROOT / "data", Path(tmp))
        if denied:
            raise RuntimeError("The release attempted a blocked operation")
    print(json.dumps({**result, "python_guard": "verified", "blocked_attempts_during_release": len(denied),
                      "kernel_isolation_verified": args.require_linux_netns}))


if __name__ == "__main__":
    main()
