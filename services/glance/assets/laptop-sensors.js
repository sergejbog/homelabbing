// <laptop-sensors>: my laptop's temperatures, memory and health for Glance.
// Configured in config/widgets/laptop-sensors.yml, styled in user.css, loaded
// by `document.head` in glance.yml (bump ?v= there after a change: Glance lets
// browsers cache assets).
//
// The browser reads services/laptop-sensors itself, not through Glance. The
// pop-up is that service's own page in a frame. It is another site for the
// browser, so it can't read the Home Assistant token that this one keeps.
(() => {
  "use strict";

  const LIVE_MS = 10_000;
  const CHECKS_MS = 300_000;
  // The laptop sends its readings every 10 seconds.
  const ASLEEP_S = 90;

  const number = (value, digits = 0) =>
    typeof value === "number" ? value.toLocaleString(undefined, { maximumFractionDigits: digits }) : "–";
  const gigabytes = (megabytes, digits) => number(typeof megabytes === "number" ? megabytes / 1024 : null, digits);

  // Label, big value, small line below.
  const STATS = [
    ["CPU", (l) => `${number(l.cpu_c)}°`, (l) => `${number(l.cpu_power_w)} W · ${number(l.cpu_load_pct)}%`],
    ["GPU", (l) => `${number(l.gpu_c)}°`, (l) => `${number(l.gpu_power_w)} W · ${number(l.gpu_load_pct)}%`],
    ["Fan", (l) => number(l.fan_rpm), (l) => ["RPM", l.ghelper_mode].filter(Boolean).join(" · ")],
    ["RAM", (l) => number(l.ram_used_gb), (l) => `of ${number(l.ram_total_gb)} GB`],
    ["VRAM", (l) => gigabytes(l.vram_used_mb, 1), (l) => `of ${gigabytes(l.vram_total_mb)} GB`],
    ["Battery", (l) => `${number(l.battery_pct)}%`, (l) => (l.on_ac ? "Plugged in" : "On battery")],
  ];

  const element = (tag, className, ...children) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.append(...children);
    return node;
  };

  class LaptopSensors extends HTMLElement {
    onVisibility = () => (document.hidden ? this.stop() : this.start());
    onMessage = (event) => {
      if (event.data === "laptop-sensors:close" && this.frame && event.source === this.frame.contentWindow) this.dialog.close();
    };

    connectedCallback() {
      if (!this.stats) this.build();
      document.addEventListener("visibilitychange", this.onVisibility);
      addEventListener("message", this.onMessage);
      if (!document.hidden) this.start();
    }

    disconnectedCallback() {
      document.removeEventListener("visibilitychange", this.onVisibility);
      removeEventListener("message", this.onMessage);
      this.stop();
      this.dialog?.close();
    }

    build() {
      this.url = this.dataset.url;
      this.stats = STATS.map(([label]) => {
        const value = element("strong", "ls-value", "–");
        const detail = element("span", "ls-detail", "\u00a0");
        return { value, detail, node: element("span", "ls-stat", element("span", "ls-label", label), value, detail) };
      });
      this.tiles = element("button", "ls-tiles", ...this.stats.map((stat) => stat.node));
      this.tiles.type = "button";
      this.tiles.title = "Open charts and health checks";
      this.tiles.addEventListener("click", () => this.open());
      this.health = element("p", "ls-health");
      this.status = element("p", "ls-status", "Loading…");
      this.replaceChildren(this.tiles, this.health, this.status);
    }

    start() {
      this.stop();
      this.readLive();
      this.readChecks();
      this.timers = [setInterval(() => this.readLive(), LIVE_MS), setInterval(() => this.readChecks(), CHECKS_MS)];
    }

    stop() {
      for (const timer of this.timers ?? []) clearInterval(timer);
      this.timers = [];
    }

    async read(path) {
      const reply = await fetch(this.url + path, { cache: "no-store", signal: AbortSignal.timeout(8_000) });
      if (!reply.ok) throw new Error(`HTTP ${reply.status}`);
      return reply.json();
    }

    async readLive() {
      try {
        const live = await this.read("/live");
        const asleep = !live.time || live.age_s > ASLEEP_S;
        this.tiles.classList.toggle("ls-asleep", asleep);
        if (!live.time) {
          this.status.textContent = "Waiting for the laptop's first readings.";
          return;
        }
        STATS.forEach(([, value, detail], index) => {
          this.stats[index].value.textContent = value(live);
          this.stats[index].detail.textContent = detail(live);
        });
        const [day, time] = [live.time.slice(0, 10), live.time.slice(11, 16)];
        this.status.textContent = asleep ? `Asleep or off. Last reading ${day}, ${time}.` : `Updated ${live.time.slice(11)}`;
      } catch {
        this.tiles.classList.add("ls-asleep");
        this.status.textContent = "Can't reach the laptop page. Trying again.";
      }
    }

    async readChecks() {
      try {
        // GPU memory is often full on purpose, and its number is above.
        const items = ((await this.read("/checks")).items ?? []).filter((item) => item.id !== "vram");
        const urgent = items.filter((item) => item.status === "bad");
        const watch = items.filter((item) => item.status === "watch");
        const names = (list) => list.map((item) => item.name).join(", ");
        this.health.textContent = [urgent.length && `Act now: ${names(urgent)}.`, watch.length && `Keep an eye on: ${names(watch)}.`].filter(Boolean).join(" ") || (items.length ? "All health checks are good." : "");
        this.health.classList.toggle("color-negative", urgent.length > 0);
      } catch {
        // Keeps the last answer; readLive() says when the page is down.
      }
    }

    open() {
      if (this.dialog) return;
      // Glance inside a frame (a new tab extension): the page refuses to be
      // shown there, so it gets a tab of its own.
      if (window.top !== window) {
        window.open(this.url, "_blank", "noreferrer");
        return;
      }
      this.frame = element("iframe", "ls-frame");
      this.frame.title = "Laptop sensors";
      this.frame.referrerPolicy = "no-referrer";
      this.frame.setAttribute("sandbox", "allow-scripts allow-same-origin");
      this.frame.src = `${this.url}/?theme=dark`;
      const link = element("a", "ls-action", "Open in a new tab");
      Object.assign(link, { href: this.url, target: "_blank", rel: "noreferrer" });
      const close = element("button", "ls-action", "Close");
      close.type = "button";
      close.autofocus = true;
      close.addEventListener("click", () => this.dialog.close());
      this.dialog = element("dialog", "ls-dialog", element("div", "ls-bar", link, close), this.frame);
      this.dialog.setAttribute("aria-label", "Laptop sensors");
      this.dialog.addEventListener("click", (event) => {
        if (event.target === this.dialog) this.dialog.close(); // the backdrop
      });
      this.dialog.addEventListener("close", () => {
        this.dialog.remove();
        this.dialog = this.frame = null;
      });
      document.body.append(this.dialog);
      this.dialog.showModal();
    }
  }

  customElements.define("laptop-sensors", LaptopSensors);
})();
