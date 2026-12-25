#!/usr/bin/python3 -I
"""Start the Pi's containers a few at a time after Docker starts.

Docker itself starts every "unless-stopped" container at the same moment,
which is too much for 4 GB of RAM and an SD card. See README.md.

  pi-staged-start plan    show the order, change nothing
  pi-staged-start run     what pi-staged-start.service does
  pi-staged-start check   what docker.service does just before it starts
"""
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

# Compose projects. Everything not named here comes after FIRST, by name. That
# includes n8n, whose jobs need Vikunja and SparkyFitness. Pi-hole is the first:
# until it runs, the internet at home is slower and has ads.
FIRST = ["pihole", "traefik", "infisical", "vaultwarden", "home-assistant", "ntfy", "vikunja", "sparkyfitness"]
# These wait until all the others are up, and go one after the other. Komodo
# sends an alert for every stack it sees coming up, and Uptime Kuma for every
# stack that is still down.
LAST = ["uptime-kuma", "komodo"]

AT_ONCE = 4          # stacks; inside a stack it is always one container at a time
HEALTHY_LIMIT = 180  # seconds to wait for one container, then go on
ROOM_LIMIT = 60      # seconds to wait for CPU, SD card and memory, then go on
ATTEMPTS = 3         # for containers that Docker can't start

ENV_FILE = "/run/pi-staged-start.env"

one_at_a_time = threading.Lock()


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=300)


def inspect(*names):
    # If one is gone, Docker still prints the others.
    return json.loads(docker("inspect", "--type", "container", *names).stdout or "[]") if names else []


def label(c, key):
    return (c["Config"]["Labels"] or {}).get("com.docker.compose." + key, "")


def name(c):
    return c["Name"].lstrip("/")


def stopped_by_hand(c):
    """Docker's own rule for unless-stopped, which its API doesn't show."""
    try:
        with open(f"/var/lib/docker/containers/{c['Id']}/config.v2.json") as f:
            return json.load(f).get("HasBeenManuallyStopped", False)
    except (OSError, ValueError):
        return False


def starts_at_boot(c):
    policy = c["HostConfig"]["RestartPolicy"]["Name"]
    return policy == "always" or (policy == "unless-stopped" and not stopped_by_hand(c))


def in_order(containers):
    """[(project, its containers in the order of depends_on), ...]"""
    projects = {}
    for c in sorted(containers, key=name):
        projects.setdefault(label(c, "project") or name(c), []).append(c)

    def rank(project):
        if project in FIRST:
            return (0, FIRST.index(project), project)
        if project in LAST:
            return (2, LAST.index(project), project)
        return (1, 0, project)

    def sort_stack(stack):
        services = {}
        for c in stack:
            services.setdefault(label(c, "service"), []).append(c)
        result = []

        def add(c, services):
            if c in result:
                return
            services = dict(services)
            services.pop(label(c, "service"), None)  # a loop must not hang the boot
            # depends_on looks like "db:service_healthy:false,redis:service_started:false"
            for dependency in label(c, "depends_on").split(","):
                for other in services.get(dependency.split(":")[0], []):
                    add(other, services)
            result.append(c)

        for c in stack:
            add(c, services)
        return result

    return [(p, sort_stack(projects[p])) for p in sorted(projects, key=rank)]


def wait_until_healthy(container):
    """Returns what to log. Without a health check there is nothing to wait for."""
    began = time.monotonic()
    while True:
        found = inspect(container)
        if not found:
            return "was removed"
        health = found[0]["State"].get("Health")
        waited = round(time.monotonic() - began)
        if not health:
            return "started (no health check)"
        if health["Status"] == "healthy":
            return f"healthy after {waited}s"
        if waited >= HEALTHY_LIMIT:
            return f"not healthy after {waited}s, going on"
        time.sleep(1)


def idle_share(seconds=1):
    """Share of CPU time that is idle and not waiting for the SD card."""
    def read():
        with open("/proc/stat") as f:
            return [int(n) for n in f.readline().split()[1:9]]
    before = read()
    time.sleep(seconds)
    spent = [b - a for a, b in zip(before, read())]
    return spent[3] / max(sum(spent), 1)


def available_mb():
    with open("/proc/meminfo") as f:
        return next(int(line.split()[1]) // 1024 for line in f if line.startswith("MemAvailable"))


def wait_for_room():
    """Only one stack measures at a time, so the next one sees the load of the
    container that was just started."""
    with one_at_a_time:
        end = time.monotonic() + ROOM_LIMIT
        while (idle_share() < 0.5 or available_mb() < 500) and time.monotonic() < end:
            pass


def start(container):
    """True unless Docker could not start it."""
    wait_for_room()
    found = inspect(container)
    if not found or found[0]["State"]["Running"]:
        return True  # removed, or started by a deploy in the meantime
    try:
        result = docker("start", container)
        error = result.stderr.strip() if result.returncode else ""
    except subprocess.TimeoutExpired:
        error = "docker start did not answer in time"
    if error:
        print(f"{container}: {error}", flush=True)
        return False
    print(f"{container}: {wait_until_healthy(container)}", flush=True)
    return True


def everything():
    return inspect(*docker("ps", "-aq", "--no-trunc").stdout.split())


def start_stack(names):
    """Returns the ones that Docker could not start."""
    return [c for c in names if not start(c)]


def run():
    began = time.monotonic()
    first, last = [], []
    for project, stack in in_order([c for c in everything() if starts_at_boot(c)]):
        names = [name(c) for c in stack if not c["State"]["Running"]]
        if names:
            (last if project in LAST else first).append(names)
    print(f"{sum(map(len, first + last))} containers to start", flush=True)

    with ThreadPoolExecutor(AT_ONCE) as pool:
        failed = sum(pool.map(start_stack, first), [])
    for names in last:
        failed += start_stack(names)
    for _ in range(ATTEMPTS - 1):
        if failed:
            time.sleep(30)
            failed = start_stack(failed)

    print(f"done after {round(time.monotonic() - began)}s", flush=True)
    if failed:
        print("could not start: " + ", ".join(failed), flush=True)
        return 2
    return 0


def plan():
    for project, stack in in_order(everything()):
        for c in stack:
            note = "" if starts_at_boot(c) else "   (stays off)"
            print(f"{project:20} {name(c)}{note}")
    return 0


def check():
    """Take over from Docker only if both halves work. Otherwise the file has
    no option in it, and Docker starts everything at once, as it always did."""
    accepts = subprocess.run(["dockerd", "--validate", "--restart=false"],
                             capture_output=True, timeout=30).returncode == 0
    enabled = subprocess.run(["systemctl", "is-enabled", "--quiet", "pi-staged-start.service"],
                             timeout=30).returncode == 0
    with open(ENV_FILE, "w") as f:
        f.write("DOCKER_STAGED_OPTS=--restart=false\n" if accepts and enabled else "")
    if not (accepts and enabled):
        print(f"staged start is off (dockerd accepts --restart=false: {accepts}, "
              f"service enabled: {enabled})", flush=True)
    return 0


if __name__ == "__main__":
    commands = {"plan": plan, "run": run, "check": check}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    sys.exit(commands[sys.argv[1]]())
