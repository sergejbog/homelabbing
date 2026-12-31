#!/usr/bin/env python3
"""Checks what node-exporter doesn't see, and writes it to /var/lib/pi-health/health.json.

The last backup, the USB disks' own health report, and the containers. It
only looks: it starts, stops and repairs nothing. Everybody on the Pi may
read the result, so it holds names and numbers, never a secret.

    pi-health          check now, write the file and print it
"""
from datetime import datetime
import glob
import json
import os
import subprocess
import tempfile
import time

OUT = "/var/lib/pi-health/health.json"
DUMPS = "/srv/backup/dumps"
SNAPSHOTS = "/var/lib/docker/volumes/*backup*_cache/_data/*/snapshots"  # restic keeps a copy of every snapshot's record here
LATE = 26 * 3600     # a nightly job that is older than this was missed
HOT = 55             # degrees, for a laptop hard disk


def run(*cmd, timeout=60):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""


def newest(folder):
    """When the newest file below a folder was written, or 0."""
    times = [0]
    for path, _, files in os.walk(folder):
        for name in files:
            try:
                times.append(os.stat(os.path.join(path, name)).st_mtime)
            except OSError:  # gone since the folder was read
                pass
    return max(times)


def when(stamp):
    return datetime.fromtimestamp(stamp).strftime("%d %b, %H:%M")


def dumps(now, folder=DUMPS):
    found = {}
    if os.path.isdir(folder):
        found = {one.name: newest(one.path) for one in os.scandir(folder) if one.is_dir()}
    if not found:
        return "unknown", "No dumps were found."
    late = sorted(name for name, stamp in found.items() if now - stamp > LATE)
    fresh = [stamp for name, stamp in found.items() if name not in late]
    text = f"{len(fresh)} of {len(found)} are fresh" + (f", the last from {when(max(fresh))}." if fresh else ".")
    if late:
        text += " Older: " + ", ".join(f"{name} ({when(found[name]) if found[name] else 'empty'})" for name in late) + ". A stopped stack is skipped on purpose."
    return ("good" if not late else "watch" if fresh else "bad"), text


def upload(now, pattern=SNAPSHOTS):
    last = max([newest(folder) for folder in glob.glob(pattern)] or [0])
    if not last:
        return "unknown", "No record of an upload was found."
    if now - last > LATE:
        return "bad", f"The last upload was on {when(last)}. A night was missed."
    return "good", f"Uploaded on {when(last)}."


def disk(report):
    """What a disk says about itself. `report` is the JSON of smartctl."""
    passed = report.get("smart_status", {}).get("passed")
    if passed is None:
        return "unknown", "It gives no health report" + (" while it sleeps." if "STANDBY" in json.dumps(report).upper() else ".")
    counts = {row["name"]: row["raw"]["value"] for row in report.get("ata_smart_attributes", {}).get("table", [])}
    broken = {word: counts.get(name, 0) for name, word in (("Reallocated_Sector_Ct", "replaced"), ("Current_Pending_Sector", "unreadable"), ("Offline_Uncorrectable", "lost")) if counts.get(name)}
    heat, hours = report.get("temperature", {}).get("current"), report.get("power_on_time", {}).get("hours")
    text = "It says it is failing. Copy everything off it now." if not passed else ", ".join(f"{count} {word} sectors" for word, count in broken.items()).capitalize() + "." if broken else "Healthy, no bad sectors."
    if counts.get("UDMA_CRC_Error_Count"):
        text += f" {counts['UDMA_CRC_Error_Count']} errors on the cable."
    text += (f" {heat} °C." if heat else "") + (f" {hours:,} hours of use." if hours else "")
    return ("bad" if not passed or broken.get("unreadable") or broken.get("lost") else "watch" if broken or (heat or 0) >= HOT else "good"), text


def disks():
    code, text = run("lsblk", "-dJo", "NAME,TRAN,MODEL")
    for one in json.loads(text or "{}").get("blockdevices", []) if code == 0 else []:
        if one.get("tran") != "usb":
            continue
        name = f"USB disk {(one.get('model') or one['name']).strip()}"
        for kind in ("sat", "auto"):  # most USB boxes need to be told that a SATA disk is inside
            _, text = run("smartctl", "-j", "-a", "-n", "standby", "-d", kind, "/dev/" + one["name"])
            report = json.loads(text) if text.startswith("{") else {}
            if "smart_status" in report or kind == "auto":
                break
        yield (name, *(disk(report) if report else ("unknown", "smartctl is not installed.")))


def containers():
    code, text = run("docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}")
    if code:
        return "unknown", "Docker did not answer."
    rows = [line.split("\t") for line in text.splitlines()]
    sick = [name for name, state, status in rows if "(unhealthy)" in status or state in ("restarting", "dead")]
    running = sum(state == "running" for _, state, _ in rows)
    return ("bad" if sick else "good"), f"{running} are running." + (f" In trouble: {', '.join(sorted(sick))}." if sick else " None is unhealthy.")


def main():
    now = time.time()
    checks = [("Backup dumps", *dumps(now)), ("Backup upload", *upload(now)), *disks(), ("Containers", *containers())]
    text = json.dumps({"time": datetime.now().astimezone().isoformat(timespec="minutes"),
                       "checks": [dict(zip(("name", "state", "text"), check)) for check in checks]}, ensure_ascii=False, indent=1)
    os.makedirs(os.path.dirname(OUT), mode=0o755, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=os.path.dirname(OUT), delete=False, encoding="utf-8") as new:  # a reader never sees half a file
        new.write(text + "\n")
    os.chmod(new.name, 0o644)
    os.replace(new.name, OUT)
    print(text)


if __name__ == "__main__":
    main()
