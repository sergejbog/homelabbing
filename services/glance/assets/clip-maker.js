// <clip-maker>: the switch and the status of the program on my PC that makes
// short clips, and the Claude sessions that work on it. Configured in config/widgets/clip-maker.yml, styled in user.css,
// loaded by `document.head` in glance.yml (bump ?v= there after a change:
// Glance lets browsers cache assets).
//
// The browser talks to services/clip-maker itself, not through Glance. The PC
// asks that service every 10 seconds, so a press needs a moment to arrive.
(() => {
  "use strict";

  const READ_MS = 10_000;
  const GONE_S = 90;
  const SURE_MS = 6_000; // How long "Really stop?" waits for the second press.
  const NORMAL = ["03:00", "12:00"];
  const DOES = { working: "is working", asks: "waits for your answer", idle: "has nothing to do" };

  const element = (tag, className, ...children) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.append(...children);
    return node;
  };
  const button = (label, press) => {
    const node = element("button", "cm-button", label);
    node.type = "button";
    node.addEventListener("click", press);
    return node;
  };
  const field = (label, type, value) => {
    const input = element("input", "cm-input");
    Object.assign(input, { type, value, required: true });
    return { input, node: element("label", "cm-field", label, input) };
  };
  const two = (value) => String(value).padStart(2, "0");
  // The form that datetime-local wants, in local time.
  const local = (date) =>
    `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}T${two(date.getHours())}:${two(date.getMinutes())}`;
  const when = (seconds) =>
    new Date(seconds * 1000).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
  const clock = (seconds) => new Date(seconds * 1000).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", hour12: false });
  const same = (a, b) => a?.[0] === b?.[0] && a?.[1] === b?.[1];

  class ClipMaker extends HTMLElement {
    onVisibility = () => (document.hidden ? this.stop() : this.start());

    connectedCallback() {
      if (!this.now) this.build();
      document.addEventListener("visibilitychange", this.onVisibility);
      if (!document.hidden) this.start();
    }

    disconnectedCallback() {
      document.removeEventListener("visibilitychange", this.onVisibility);
      this.stop();
    }

    build() {
      this.url = this.dataset.url;
      this.normal = NORMAL;
      this.now = element("p", "cm-now", "Loading…");
      this.plan = element("p", "cm-plan");
      this.counts = element("p", "cm-counts");
      this.buttons = {
        off: button("Off", () => this.press({ mode: "off" })),
        hours: button(NORMAL.join("–"), () => this.press({ mode: "hours" })),
        nonstop: button("Nonstop", () => this.press({ mode: "nonstop" })),
        timer: button("Timer…", () => this.toggle()),
      };
      this.buttons.timer.setAttribute("aria-expanded", "false");
      const row = element("div", "cm-row", ...Object.values(this.buttons));
      row.setAttribute("role", "group");
      row.setAttribute("aria-label", "When the clip maker works");

      this.from = field("From", "time", NORMAL[0]);
      this.to = field("To", "time", NORMAL[1]);
      const daily = element("form", "cm-form", this.from.node, this.to.node, element("button", "cm-button", "Every day"));
      daily.addEventListener("submit", (event) => {
        event.preventDefault();
        this.press({ mode: "hours", hours: [this.from.input.value, this.to.input.value] });
      });
      this.start_ = field("From", "datetime-local", "");
      this.end_ = field("To", "datetime-local", "");
      const once = element("form", "cm-form", this.start_.node, this.end_.node, element("button", "cm-button", "Once"));
      once.addEventListener("submit", (event) => {
        event.preventDefault();
        const [start, end] = [this.start_, this.end_].map((f) => new Date(f.input.value).getTime() / 1000);
        // What it does otherwise stays: after the timer it goes on with that.
        this.press({ mode: this.switch?.mode ?? "off", hours: this.switch?.hours ?? null, once: { start, end } });
      });
      this.forms = element("div", "cm-forms", daily, once);
      this.forms.hidden = true;

      const link = element("a", "cm-link", "Watch and publish the clips");
      Object.assign(link, { href: this.url, target: "_blank", rel: "noreferrer" });
      this.trouble = element("p", "cm-trouble color-negative");
      this.trouble.setAttribute("role", "status");
      this.helpers = element("div", "cm-helpers");
      this.replaceChildren(this.now, this.counts, row, this.forms, this.plan, this.trouble, link, this.helpers);
    }

    // One Claude session: what it does, its last steps, and how to stop it.
    helper(one, stopping) {
      const steps = element("ul", "cm-steps", ...(one.steps ?? []).map((step) => element("li", "", element("b", "", clock(step.at)), ` ${step.text}`)));
      const pulls = one.pulls ? ` · ${one.pulls} pull request${one.pulls === 1 ? "" : "s"}` : "";
      const stop = button(stopping ? "Stopping…" : this.sure === one.id ? "Really stop?" : "Stop Claude", () => {
        if (this.sure === one.id) {
          this.end(one);
          return;
        }
        this.ask(one.id);
      });
      stop.disabled = stopping;
      return element(
        "section",
        "cm-helper",
        element("p", "cm-now", `Claude ${DOES[one.state] ?? "runs"}`),
        element("p", "cm-counts", `${one.name} · since ${when(one.since)}${pulls}`),
        ...(one.text ? [element("p", "cm-plan", one.text)] : []),
        ...(one.steps?.length ? [steps] : []),
        element("div", "cm-row", stop),
        element("p", "cm-plan", "The clips go on without Claude: their switch is above. On the PC: ", element("code", "", `claude stop ${one.id}`), ", and to go on: ", element("code", "", `claude attach ${one.id}`)),
      );
    }

    // The first press only asks. Without a second one the button goes back.
    ask(id) {
      clearTimeout(this.doubt);
      this.sure = id;
      if (id) this.doubt = setTimeout(() => this.ask(null), SURE_MS);
      this.sessions();
    }

    async end(one) {
      this.ask(null);
      await this.press({ id: one.id }, "/stop");
    }

    // Drawn again only when something changed, so that a press doesn't miss its button.
    sessions() {
      const drawn = JSON.stringify([this.listed, this.stopping, this.sure]);
      if (drawn === this.drawn) return;
      this.drawn = drawn;
      this.helpers.replaceChildren(...this.listed.map((one) => this.helper(one, this.stopping.includes(one.id))));
    }

    toggle(open = this.forms.hidden) {
      this.forms.hidden = !open;
      this.buttons.timer.setAttribute("aria-expanded", String(open));
      if (open) {
        const begin = new Date(Math.ceil(Date.now() / 1_800_000) * 1_800_000);
        this.start_.input.value = local(begin);
        this.end_.input.value = local(new Date(begin.getTime() + 4 * 3_600_000));
      }
    }

    start() {
      this.stop();
      this.read();
      this.timer = setInterval(() => this.read(), READ_MS);
    }

    stop() {
      clearInterval(this.timer);
    }

    async read() {
      try {
        const reply = await fetch(`${this.url}/state`, { cache: "no-store", signal: AbortSignal.timeout(8_000) });
        if (!reply.ok) throw new Error();
        this.show(await reply.json());
      } catch {
        this.now.textContent = "Can't reach the clip maker's page. Trying again.";
      }
    }

    async press(wanted, where = "/switch") {
      this.trouble.textContent = "";
      for (const node of Object.values(this.buttons)) node.disabled = true;
      try {
        const reply = await fetch(`${this.url}${where}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(wanted),
          signal: AbortSignal.timeout(8_000),
        });
        if (!reply.ok) throw new Error(`Not changed: ${await reply.text()}.`);
        this.toggle(false);
        this.show(await reply.json());
      } catch (error) {
        this.trouble.textContent = error.message.startsWith("Not changed") ? error.message : "Not changed: the page can't be reached.";
      } finally {
        for (const node of Object.values(this.buttons)) node.disabled = false;
      }
    }

    show({ switch: chosen, status = {}, age_s: age, stopping = [] }) {
      this.switch = chosen;
      this.normal = status.normal ?? this.normal;
      this.buttons.hours.textContent = this.normal.join("–");
      const gone = age === null || age === undefined || age > GONE_S;
      this.now.textContent = gone
        ? "The program on the PC isn't answering. It takes the switch over when it is back."
        : `${status.text ?? ""}${status.state === "paused" && status.until ? ` Goes on ${when(status.until)}.` : ""}`;
      this.classList.toggle("cm-gone", gone);
      this.listed = gone ? [] : (status.helpers ?? []);
      this.stopping = stopping;
      this.sessions();
      const used = (name) => (status.limits?.[name] ? `${Math.round(status.limits[name].used * 100)}%` : "–");
      this.counts.textContent = `${status.today ?? 0} clips today, ${status.total ?? 0} in all · Claude: ${used("five_hour")} of 5 hours, ${used("seven_day")} of the week`;

      const daily = chosen?.mode === "hours";
      const custom = daily && chosen.hours && !same(chosen.hours, this.normal);
      const pressed = { off: chosen?.mode === "off", hours: daily && !custom, nonstop: chosen?.mode === "nonstop", timer: Boolean(custom || chosen?.once) };
      for (const [name, node] of Object.entries(this.buttons)) node.setAttribute("aria-pressed", String(pressed[name]));
      const always = { off: "off", nonstop: "nonstop", hours: `every day ${(chosen?.hours ?? this.normal).join("–")}` }[chosen?.mode] ?? "off";
      this.plan.textContent = chosen?.once ? `Timer: ${when(chosen.once.start)} to ${when(chosen.once.end)}, then ${always}.` : `Set to: ${always}.`;
    }
  }

  customElements.define("clip-maker", ClipMaker);
})();
