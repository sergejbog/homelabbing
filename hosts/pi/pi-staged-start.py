#!/usr/bin/python3 -I
"""Start the Pi's containers one at a time after Docker starts.

Docker itself starts every "unless-stopped" container at the same moment,
which is too much for 4 GB of RAM and an SD card. See README.md.

  pi-staged-start plan    show the order, change nothing
  pi-staged-start run     what pi-staged-start.service does
  pi-staged-start check   what docker.service does just before it starts
"""
import json
import subprocess
import sys
import time

# Compose projects. Everything not named here starts in between, by name.
FIRST = ["traefik", "infisical", "vaultwarden", "home-assistant", "komodo", "ntfy"]
# n8n's jobs call other stacks. Uptime Kuma is last, so it doesn't report
# stacks as down that just haven't had their turn.
LAST = ["n8n", "grafana", "glance", "uptime-kuma"]

HEALTHY_LIMIT = 180  # seconds to wait for one container, then go on
QUIET_LIMIT = 60     # seconds to wait for the CPU and the SD card, then go on
ATTEMPTS = 3         # for containers that Docker can't start

ENV_FILE = "/run/pi-staged-start.env"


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
    projects = {}
    for c in sorted(containers, key=name):
        projects.setdefault(label(c, "project") or name(c), []).append(c)

    def rank(project):
        if project in FIRST:
            return (0, FIRST.index(project), project)
        if project in LAST:
            return (2, LAST.index(project), project)
        return (1, 0, project)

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

    for project in sorted(projects, key=rank):
        services = {}
        for c in projects[project]:
            services.setdefault(label(c, "service"), []).append(c)
        for c in projects[project]:
            add(c, services)
    return result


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
        time.sleep(2)


def idle_share(seconds=3):
    """Share of CPU time that is idle and not waiting for the SD card."""
    def read():
        with open("/proc/stat") as f:
            return [int(n) for n in f.readline().split()[1:9]]
    before = read()
    time.sleep(seconds)
    spent = [b - a for a, b in zip(before, read())]
    return spent[3] / max(sum(spent), 1)


def wait_until_quiet():
    end = time.monotonic() + QUIET_LIMIT
    while idle_share() < 0.5 and time.monotonic() < end:
        pass


def start(container):
    """True unless Docker could not start it."""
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
    wait_until_quiet()
    return True


def everything():
    return inspect(*docker("ps", "-aq", "--no-trunc").stdout.split())


def run():
    todo = [name(c) for c in in_order([c for c in everything() if starts_at_boot(c)])
            if not inspect(name(c))[0]["State"]["Running"]]
    print(f"{len(todo)} containers to start", flush=True)
    began = time.monotonic()
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(30)
        todo = [c for c in todo if not start(c)]
        if not todo:
            break
    print(f"done after {round(time.monotonic() - began)}s", flush=True)
    if todo:
        print("could not start: " + ", ".join(todo), flush=True)
        return 2
    return 0


def plan():
    for c in in_order(everything()):
        note = "" if starts_at_boot(c) else "   (stays off)"
        print(f"{label(c, 'project') or '-':20} {name(c)}{note}")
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
