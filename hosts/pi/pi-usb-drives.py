#!/usr/bin/env python3
"""Keeps the USB drives in /etc/fstab mounted, through random disconnects.

A drive is an fstab line that starts with UUID= and uses ntfs-3g. The bind
mounts of folders on it, also in fstab, belong to it. When the drive goes
away, all of them are cleared; when it has been back for a while, all of them
are mounted again, in fstab order. See README.md, "USB drives".

    pi-usb-drives run      the service
    pi-usb-drives status   what it sees, changes nothing
"""
import json
import os
import subprocess
import sys
import time

STATE = "/run/pi-usb-drives.json"
POLL = 5             # seconds
SETTLE = 15          # a drive must stay connected this long; doubles per drop
SETTLE_MAX = 300
DROP_WINDOW = 600    # drops older than this no longer count
RETRY = 60           # after a failed mount


def log(text):
    print(text, flush=True)


def run(*cmd, timeout=90):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "timed out: " + " ".join(cmd)


def unescape(field):
    for code, char in (("\\040", " "), ("\\011", "\t"), ("\\134", "\\")):
        field = field.replace(code, char)
    return field


def drives():
    """{uuid: [mount points, the drive itself first]}"""
    found = {}
    with open("/etc/fstab", encoding="utf-8") as f:
        for line in f:
            part = line.split()
            if len(part) < 4 or part[0].startswith("#"):
                continue
            source, target = unescape(part[0]), unescape(part[1])
            if source.startswith("UUID=") and part[2] == "ntfs-3g":
                found[source[5:]] = [target]
            elif "bind" in part[3].split(","):
                for targets in found.values():
                    if any(source == t or source.startswith(t + "/") for t in targets):
                        targets.append(target)
                        break
    return found


def disk(uuid):
    """The kernel's serial number for this connection of the drive, or None."""
    try:
        name = os.path.basename(os.path.realpath(f"/dev/disk/by-uuid/{uuid}", strict=True))
        part = os.path.realpath(f"/sys/class/block/{name}", strict=True)
        # diskseq belongs to the whole disk, one folder up from a partition.
        whole = part if os.path.exists(f"{part}/diskseq") else os.path.dirname(part)
        with open(f"{whole}/diskseq", encoding="ascii") as f:
            return f"{name}:{f.read().strip()}"
    except OSError:
        return None


def mounted():
    """{mount point: how many mounts are stacked on it}"""
    count = {}
    with open("/proc/self/mountinfo", encoding="utf-8") as f:
        for line in f:
            target = unescape(line.split()[4])
            count[target] = count.get(target, 0) + 1
    return count


def unit(target):
    return run("systemd-escape", "-p", "--suffix=mount", target)[1]


def readable(target):
    # In a child process: a dead drive can hang the caller.
    return run("ls", "-A", target, timeout=20)[0] == 0


def clear(targets):
    for target in reversed(targets):
        if target in mounted():
            run("systemctl", "stop", unit(target), timeout=20)
        # Still there: a container has a file open on the dead drive.
        for _ in range(mounted().get(target, 0)):
            run("umount", "-l", target, timeout=20)


def mount(targets):
    # Through systemd, so that ntfs-3g runs in the mount's own unit and not
    # in this service, where a restart would kill it.
    for target in targets:
        name = unit(target)
        run("systemctl", "reset-failed", name)
        code, out = run("systemctl", "start", name)
        if code or target not in mounted():
            return f"{target}: {out or 'not mounted'}"
    return None


def load():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(state):
    with open(STATE + ".new", "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(STATE + ".new", STATE)


def watch():
    good = load()          # uuid -> the connection its mounts belong to
    seen, since, retry, drops = {}, {}, {}, {}
    while True:
        now = time.monotonic()
        table = mounted()
        for uuid, targets in drives().items():
            name, current = targets[0], disk(uuid)
            if current != seen.get(uuid):
                if seen.get(uuid):
                    drops.setdefault(uuid, []).append(now)
                    log(f"{name}: disconnected")
                seen[uuid], since[uuid] = current, now
                retry.pop(uuid, None)
            complete = all(t in table for t in targets)

            if current and complete and uuid not in good and readable(targets[0]):
                good[uuid] = current       # mounted at boot, from fstab
                save(good)
                log(f"{name}: already mounted ({current})")
            if current and complete and good.get(uuid) == current:
                continue

            if any(t in table for t in targets):
                log(f"{name}: clearing its mounts")
                clear(targets)
            if good.pop(uuid, None):
                save(good)
            if not current:
                continue

            recent = [t for t in drops.get(uuid, []) if now - t < DROP_WINDOW]
            drops[uuid] = recent
            wait = min(SETTLE_MAX, SETTLE * 2 ** len(recent))
            if now - since[uuid] < wait or now < retry.get(uuid, 0):
                continue
            error = mount(targets)
            if error or disk(uuid) != current:
                log(f"{name}: could not mount, next try in {RETRY} s: {error or 'disconnected again'}")
                clear(targets)
                retry[uuid] = time.monotonic() + RETRY
            else:
                good[uuid] = current
                save(good)
                log(f"{name}: mounted ({current}, steady for {int(now - since[uuid])} s)")
        time.sleep(POLL)


def status():
    good, table = load(), mounted()
    for uuid, targets in drives().items():
        current = disk(uuid)
        ok = good.get(uuid) == current and all(t in table for t in targets)
        state = "not connected" if not current else "ok" if ok else "waiting"
        print(f"{uuid}  {current or '-'}  {state}")
        for target in targets:
            print(f"    {'mounted    ' if target in table else 'not mounted'}  {target}")


if __name__ == "__main__":
    if sys.argv[1:] == ["run"]:
        watch()
    elif sys.argv[1:] == ["status"]:
        status()
    else:
        sys.exit(__doc__)
