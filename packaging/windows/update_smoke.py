import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ASSET = "mhfu-meter-windows.zip"


def fail(msg):
    print("UPDATE SMOKE FAILED: " + msg, flush=True)
    dump()
    kill_all()
    sys.exit(1)


def local():
    return Path(os.environ["LOCALAPPDATA"]) / "mhfu-meter"


def state():
    try:
        return json.loads((local() / "state" / "update.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def dump():
    log = local() / "state" / "meter.log"
    print(f"--- update.json: {json.dumps(state())}", flush=True)
    if log.is_file():
        print("--- meter.log\n" + log.read_text("utf-8", "replace"), flush=True)


def kill_all():
    subprocess.run(["taskkill", "/F", "/IM", "mhfu-meter.exe"], check=False, capture_output=True)
    time.sleep(2)


def make_release(work, name, build_src, tag, tweak):
    rel = work / name
    b = rel / "build" / "mhfu-meter"
    shutil.copytree(build_src, b)
    tweak(b)
    zp = rel / ASSET
    shutil.make_archive(str(zp)[:-4], "zip", str(rel / "build"), "mhfu-meter")
    sha = hashlib.sha256(zp.read_bytes()).hexdigest()
    (rel / (ASSET + ".sha256")).write_text(f"{sha}  {ASSET}", "ascii")
    (rel / "release.json").write_text(
        json.dumps(
            {
                "tag_name": tag,
                "name": f"MHFU Meter 99.0.0 (build {tag[1:]})",
                "draft": False,
                "prerelease": False,
                "assets": [
                    {"name": ASSET, "id": 1, "size": zp.stat().st_size, "state": "uploaded"},
                    {"name": ASSET + ".sha256", "id": 2, "size": 90, "state": "uploaded"},
                ],
            }
        ),
        "utf-8",
    )
    return rel


def selftest(exe, rel):
    r = subprocess.run([str(exe), "--update-selftest", str(rel)], check=False, timeout=300)
    if r.returncode != 0:
        fail(f"--update-selftest exited {r.returncode}")


def wait_for(cond, what, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(1)
    fail("timed out waiting for " + what)


def main():
    dist, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    shutil.rmtree(work, ignore_errors=True)
    for v in ("LOCALAPPDATA", "APPDATA"):
        Path(os.environ[v]).mkdir(parents=True, exist_ok=True)
    inst = work / "inst" / "mhfu-meter"
    shutil.copytree(dist, inst)
    exe = inst / "mhfu-meter.exe"
    apply_json = local() / "updates" / "apply.json"

    rel_a = make_release(
        work, "relA", dist, "v999999", lambda b: (b / "_internal" / "update-marker.txt").write_text("v999999")
    )
    selftest(exe, rel_a)
    wait_for(
        lambda: (
            not apply_json.exists()
            and state().get("installed", {}).get("build") == 999999
            and state().get("boot", {}).get("healthy")
        ),
        "v999999 installed and healthy",
    )
    if not (inst / "_internal" / "update-marker.txt").is_file():
        fail("the new build was not swapped in")
    backups = [p.name for p in (local() / "versions").iterdir()]
    if len(backups) != 1 or not (local() / "versions" / backups[0] / "mhfu-meter.exe").is_file():
        fail(f"no backup of the previous build: {backups!r}")
    print(f"update OK: installed v999999, backup {backups[0]}", flush=True)
    kill_all()

    whoami = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "whoami.exe"
    rel_b = make_release(work, "relB", dist, "v1000000", lambda b: shutil.copyfile(whoami, b / "mhfu-meter.exe"))
    selftest(exe, rel_b)
    wait_for(lambda: not apply_json.exists() and 1000000 in state().get("bad", []), "rollback of v1000000")
    if (inst / "mhfu-meter.exe").read_bytes() != (dist / "mhfu-meter.exe").read_bytes():
        fail("the broken exe is still installed")
    wait_for(lambda: state().get("boot", {}).get("healthy"), "the previous build to start again", 60)
    print("rollback OK: v1000000 marked bad, previous build restarted", flush=True)
    text = (local() / "state" / "meter.log").read_text("utf-8", "replace")
    for want in ("installed v999999", "rolled back to v"):
        if want not in text:
            fail(f"the helper did not log {want!r} to meter.log")
    dump()
    kill_all()
    log = local() / "state" / "meter.log"
    if log.is_file() and "Traceback" in log.read_text("utf-8", "replace"):
        fail("traceback in meter.log")


if __name__ == "__main__":
    main()
