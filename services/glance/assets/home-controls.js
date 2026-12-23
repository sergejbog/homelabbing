// <home-controls>: lights, air purifier and vacuum presets for Glance, live
// from Home Assistant. Configured in config/widgets/home-controls.yml, styled in
// user.css, loaded by `document.head` in glance.yml (bump ?v= there after a
// change: Glance lets browsers cache assets).
//
// The browser talks to Home Assistant itself, not through Glance. Each device
// signs in once (OAuth 2 code flow with PKCE, as the person using it) and
// keeps its own refresh token in localStorage. No token exists on the server.
// To sign a device out: Home Assistant > profile > Security > Refresh tokens.
(() => {
  "use strict";

  const AUTH_KEY = "home-controls:auth";
  const SIGN_IN_KEY = "home-controls:sign-in";
  const CALLBACK_PARAM = "home-controls";
  const CALLBACK_PAGE = "/assets/home-controls-signed-in.html";
  const HIDDEN_CLOSE_MS = 60_000;
  const CONFIRM_MS = 5_000;
  const DOUBLE_CLICK_MS = 600;
  // Where Glance switches to its phone layout, one column at a time.
  const PHONE = matchMedia("(max-width: 1190px)");

  const ICONS = {
    "air-purifier": "M11,9A4,4 0 0,1 15,13A4,4 0 0,1 11,17A4,4 0 0,1 7,13A4,4 0 0,1 11,9M11,11A2,2 0 0,0 9,13A2,2 0 0,0 11,15A2,2 0 0,0 13,13A2,2 0 0,0 11,11M7,4H14A4,4 0 0,1 18,8V9H16V8A2,2 0 0,0 14,6H7A2,2 0 0,0 5,8V20H16V18H18V22H3V8A4,4 0 0,1 7,4M16,11C18.5,11 18.5,9 21,9V11C18.5,11 18.5,13 16,13V11M16,15C18.5,15 18.5,13 21,13V15C18.5,15 18.5,17 16,17V15Z",
    fan: "M12,11A1,1 0 0,0 11,12A1,1 0 0,0 12,13A1,1 0 0,0 13,12A1,1 0 0,0 12,11M12.5,2C17,2 17.11,5.57 14.75,6.75C13.76,7.24 13.32,8.29 13.13,9.22C13.61,9.42 14.03,9.73 14.35,10.13C18.05,8.13 22.03,8.92 22.03,12.5C22.03,17 18.46,17.1 17.28,14.73C16.78,13.74 15.72,13.3 14.79,13.11C14.59,13.59 14.28,14 13.88,14.34C15.87,18.03 15.08,22 11.5,22C7,22 6.91,18.42 9.27,17.24C10.25,16.75 10.69,15.71 10.89,14.79C10.4,14.59 9.97,14.27 9.65,13.87C5.96,15.85 2,15.07 2,11.5C2,7 5.56,6.89 6.74,9.26C7.24,10.25 8.29,10.68 9.22,10.87C9.41,10.39 9.73,9.97 10.14,9.65C8.15,5.96 8.94,2 12.5,2Z",
    lightbulb: "M12,2A7,7 0 0,0 5,9C5,11.38 6.19,13.47 8,14.74V17A1,1 0 0,0 9,18H15A1,1 0 0,0 16,17V14.74C17.81,13.47 19,11.38 19,9A7,7 0 0,0 12,2M9,21A1,1 0 0,0 10,22H14A1,1 0 0,0 15,21V20H9V21Z",
    "lightbulb-group": "M15 14V16A1 1 0 0 1 14 17H10A1 1 0 0 1 9 16V14A5 5 0 1 1 15 14M14 18H10V19A1 1 0 0 0 11 20H13A1 1 0 0 0 14 19M7 19V18H5V19A1 1 0 0 0 6 20H7.17A2.93 2.93 0 0 1 7 19M5 10A6.79 6.79 0 0 1 5.68 7A4 4 0 0 0 4 14.45V16A1 1 0 0 0 5 17H7V14.88A6.92 6.92 0 0 1 5 10M17 18V19A2.93 2.93 0 0 1 16.83 20H18A1 1 0 0 0 19 19V18M18.32 7A6.79 6.79 0 0 1 19 10A6.92 6.92 0 0 1 17 14.88V17H19A1 1 0 0 0 20 16V14.45A4 4 0 0 0 18.32 7Z",
    "lightbulb-group-off": "M20.84 22.73L18.09 20C18.06 20 18.03 20 18 20H16.83C16.94 19.68 17 19.34 17 19V18.89L14.75 16.64C14.57 16.86 14.31 17 14 17H10C9.45 17 9 16.55 9 16V14C7.4 12.8 6.74 10.84 7.12 9L5.5 7.4C5.18 8.23 5 9.11 5 10C5 11.83 5.72 13.58 7 14.88V17H5C4.45 17 4 16.55 4 16V14.45C2.86 13.79 2.12 12.62 2 11.31C1.85 9.27 3.25 7.5 5.2 7.09L1.11 3L2.39 1.73L22.11 21.46L20.84 22.73M15 6C13.22 4.67 10.86 4.72 9.13 5.93L16.08 12.88C17.63 10.67 17.17 7.63 15 6M19.79 16.59C19.91 16.42 20 16.22 20 16V14.45C21.91 13.34 22.57 10.9 21.46 9C20.8 7.85 19.63 7.11 18.32 7C18.77 7.94 19 8.96 19 10C19 11.57 18.47 13.09 17.5 14.31L19.79 16.59M10 19C10 19.55 10.45 20 11 20H13C13.55 20 14 19.55 14 19V18H10V19M7 18H5V19C5 19.55 5.45 20 6 20H7.17C7.06 19.68 7 19.34 7 19V18Z",
    "robot-vacuum": "M12,2C14.65,2 17.19,3.06 19.07,4.93L17.65,6.35C16.15,4.85 14.12,4 12,4C9.88,4 7.84,4.84 6.35,6.35L4.93,4.93C6.81,3.06 9.35,2 12,2M3.66,6.5L5.11,7.94C4.39,9.17 4,10.57 4,12A8,8 0 0,0 12,20A8,8 0 0,0 20,12C20,10.57 19.61,9.17 18.88,7.94L20.34,6.5C21.42,8.12 22,10.04 22,12A10,10 0 0,1 12,22A10,10 0 0,1 2,12C2,10.04 2.58,8.12 3.66,6.5M12,6A6,6 0 0,1 18,12C18,13.59 17.37,15.12 16.24,16.24L14.83,14.83C14.08,15.58 13.06,16 12,16C10.94,16 9.92,15.58 9.17,14.83L7.76,16.24C6.63,15.12 6,13.59 6,12A6,6 0 0,1 12,6M12,8A1,1 0 0,0 11,9A1,1 0 0,0 12,10A1,1 0 0,0 13,9A1,1 0 0,0 12,8Z",
    pause: "M14,19H18V5H14M6,19H10V5H6V19Z",
    play: "M8,5.14V19.14L19,12.14L8,5.14Z",
    dock: "M15 13L11 17V14H2V12H11V9L15 13M5 20V16H7V18H17V10.19L12 5.69L7.21 10H4.22L12 3L22 12H19V20H5Z",
    shimmer: "M10.6 9.6L9 15L7.4 9.6L2 8L7.4 6.4L9 1L10.6 6.4L16 8L10.6 9.6M17 14.2L21 12L18.8 16L21 20L17 17.8L13 20L15.2 16L13 12L17 14.2M10 16L8.3 19L10 22L7 20.3L4 22L5.7 19L4 16L7 17.7L10 16",
    tune: "M8 13C6.14 13 4.59 14.28 4.14 16H2V18H4.14C4.59 19.72 6.14 21 8 21S11.41 19.72 11.86 18H22V16H11.86C11.41 14.28 9.86 13 8 13M8 19C6.9 19 6 18.1 6 17C6 15.9 6.9 15 8 15S10 15.9 10 17C10 18.1 9.1 19 8 19M19.86 6C19.41 4.28 17.86 3 16 3S12.59 4.28 12.14 6H2V8H12.14C12.59 9.72 14.14 11 16 11S19.41 9.72 19.86 8H22V6H19.86M16 9C14.9 9 14 8.1 14 7C14 5.9 14.9 5 16 5S18 5.9 18 7C18 8.1 17.1 9 16 9Z",
    vacuum: "M23 20V22H16L16 20H18.46L12 4.61C11.81 4.14 11.5 3.76 11.06 3.46S10.14 3 9.61 3C8.9 3 8.28 3.27 7.76 3.79S7 4.92 7 5.64L7 9H8C10.21 9 12 10.79 12 13V22H8C8.61 21.16 9 20.13 9 19C9 16.24 6.76 14 4 14C3.29 14 2.61 14.15 2 14.42V9H5V5.64C5 4.8 5.23 4 5.63 3.32C6.04 2.62 6.59 2.06 7.3 1.63C8 1.21 8.77 1 9.61 1C10.55 1 11.4 1.26 12.16 1.77S13.5 2.97 13.87 3.81L20.66 20H23M7 19C7 20.66 5.66 22 4 22S1 20.66 1 19 2.34 16 4 16 7 17.34 7 19M5 19C5 18.45 4.55 18 4 18S3 18.45 3 19 3.45 20 4 20 5 19.55 5 19Z",
    "weather-night": "M17.75,4.09L15.22,6.03L16.13,9.09L13.5,7.28L10.87,9.09L11.78,6.03L9.25,4.09L12.44,4L13.5,1L14.56,4L17.75,4.09M21.25,11L19.61,12.25L20.2,14.23L18.5,13.06L16.8,14.23L17.39,12.25L15.75,11L17.81,10.95L18.5,9L19.19,10.95L21.25,11M18.97,15.95C19.8,15.87 20.69,17.05 20.16,17.8C19.84,18.25 19.5,18.67 19.08,19.07C15.17,23 8.84,23 4.94,19.07C1.03,15.17 1.03,8.83 4.94,4.93C5.34,4.53 5.76,4.17 6.21,3.85C6.96,3.32 8.14,4.21 8.06,5.04C7.79,7.9 8.75,10.87 10.95,13.06C13.14,15.26 16.1,16.22 18.97,15.95M17.33,17.97C14.5,17.81 11.7,16.64 9.53,14.5C7.36,12.31 6.2,9.5 6.04,6.68C3.23,9.82 3.34,14.64 6.35,17.66C9.37,20.67 14.19,20.78 17.33,17.97Z",
    water: "M12,20A6,6 0 0,1 6,14C6,10 12,3.25 12,3.25C12,3.25 18,10 18,14A6,6 0 0,1 12,20Z",
  };

  // The vacuum's own status sensor says more than the vacuum entity's state.
  const VACUUM_STATUS = {
    idle: "Idle",
    charging: "Docked, charging",
    charged: "Docked",
    break_charging: "Charging, then continues",
    sweeping: "Vacuuming",
    mopping: "Mopping",
    sweeping_and_mopping: "Vacuuming and mopping",
    paused: "Paused",
    mapping_pause: "Paused",
    building_map: "Mapping",
    updating: "Updating",
    go_charging: "Going to the dock",
    go_charge_break: "Going to charge, then continues",
    go_charge_building_map: "Going to charge, then continues",
    go_wash: "Going to wash the mop",
    wash_break: "Washing the mop, then continues",
    station_working: "Dock is cleaning the mop",
    multi_task_station_working: "Dock is cleaning the mop",
    multi_task_recharge: "Charging, then continues",
    docked: "Docked",
    cleaning: "Cleaning",
    returning: "Going to the dock",
    error: "Needs help",
  };

  class SignedOut extends Error {}

  // --- Sign-in -------------------------------------------------------------

  const read = (store, key) => {
    try {
      return JSON.parse(store.getItem(key));
    } catch {
      return null;
    }
  };

  const base64url = (bytes) =>
    btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");

  const randomString = () => base64url(crypto.getRandomValues(new Uint8Array(32)));

  class Auth {
    constructor(url) {
      this.url = url;
      this.clientId = `${location.origin}/`;
      this.refreshing = null;
    }

    get tokens() {
      const saved = read(localStorage, AUTH_KEY);
      return saved?.url === this.url ? saved : null;
    }

    save(reply, refreshToken) {
      const tokens = {
        url: this.url,
        refresh: refreshToken,
        access: reply.access_token,
        expires: Date.now() + reply.expires_in * 1000,
      };
      localStorage.setItem(AUTH_KEY, JSON.stringify(tokens));
      return tokens;
    }

    forget() {
      localStorage.removeItem(AUTH_KEY);
    }

    expireAccessToken() {
      const tokens = this.tokens;
      if (tokens) localStorage.setItem(AUTH_KEY, JSON.stringify({ ...tokens, expires: 0 }));
    }

    async signIn() {
      const redirect = new URL(location.pathname, location.origin);
      redirect.searchParams.set(CALLBACK_PARAM, "signed-in");
      const { target, started } = await this.startSignIn(redirect);
      sessionStorage.setItem(SIGN_IN_KEY, JSON.stringify(started));
      location.assign(target);
    }

    // For Glance inside a frame, such as a browser's new tab page: Home
    // Assistant refuses to be framed, so its login page gets its own window.
    // CALLBACK_PAGE hands the answer back to this frame, because the browser
    // may keep a frame's storage apart from the storage of a normal tab.
    async signInWithWindow() {
      this.signInWindow?.abort();
      const cancel = (this.signInWindow = new AbortController());
      // Opened before any await, or the browser blocks it as a pop-up.
      const popup = window.open("", "home-controls-sign-in", "popup,width=500,height=760");
      if (!popup) throw new Error("The browser blocked the sign-in window. Allow pop-ups for Glance and try again.");
      const { target, started } = await this.startSignIn(new URL(CALLBACK_PAGE, location.origin));
      const answer = new Promise((resolve) => {
        const received = (event) => {
          if (event.origin !== location.origin || event.source !== popup || event.data?.type !== CALLBACK_PARAM) return;
          cancel.abort();
          resolve(new URLSearchParams(event.data.search));
        };
        window.addEventListener("message", received, { signal: cancel.signal });
      });
      popup.location.replace(target.href);
      await this.exchangeCode(await answer, started);
    }

    async startSignIn(redirect) {
      const state = randomString();
      const verifier = randomString();
      const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
      const target = new URL("/auth/authorize", this.url);
      target.search = new URLSearchParams({
        response_type: "code",
        client_id: this.clientId,
        redirect_uri: redirect.href,
        state,
        code_challenge: base64url(new Uint8Array(digest)),
        code_challenge_method: "S256",
      });
      return { target, started: { state, verifier } };
    }

    // Finishes a sign-in when Home Assistant has just sent the browser back.
    async finishSignIn() {
      const params = new URLSearchParams(location.search);
      if (!params.has(CALLBACK_PARAM)) return;
      history.replaceState(null, "", location.pathname + location.hash);

      const started = read(sessionStorage, SIGN_IN_KEY);
      sessionStorage.removeItem(SIGN_IN_KEY);
      await this.exchangeCode(params, started);
    }

    async exchangeCode(params, started) {
      const code = params.get("code");
      if (!code || !started || params.get("state") !== started.state) {
        throw new Error("Sign-in wasn't completed. Try again.");
      }
      const response = await this.post({
        grant_type: "authorization_code",
        code,
        code_verifier: started.verifier,
      });
      if (!response.ok) throw new Error("Home Assistant refused the sign-in. Try again.");
      const reply = await response.json();
      this.save(reply, reply.refresh_token);
    }

    async accessToken() {
      const tokens = this.tokens;
      if (!tokens) throw new SignedOut();
      if (tokens.expires - Date.now() > 60_000) return tokens.access;
      this.refreshing ??= this.refresh(tokens.refresh).finally(() => {
        this.refreshing = null;
      });
      return this.refreshing;
    }

    async refresh(refreshToken) {
      const response = await this.post({ grant_type: "refresh_token", refresh_token: refreshToken });
      if (response.status === 400 || response.status === 403) {
        // Revoked in Home Assistant, or unused for 90 days.
        this.forget();
        throw new SignedOut();
      }
      if (!response.ok) throw new Error(`Home Assistant answered ${response.status}`);
      return this.save(await response.json(), refreshToken).access;
    }

    post(fields) {
      return fetch(new URL("/auth/token", this.url), {
        method: "POST",
        body: new URLSearchParams({ ...fields, client_id: this.clientId }),
        signal: AbortSignal.timeout(10_000),
      });
    }
  }

  // --- Live connection -----------------------------------------------------

  class Connection {
    constructor(auth, entityIds, onChange) {
      this.auth = auth;
      this.entityIds = entityIds;
      this.onChange = onChange;
      this.status = "connecting"; // connecting | online | offline | signed-out
      this.states = {};
      this.socket = null;
      this.opening = false;
      this.nextId = 1;
      this.waiting = new Map();
      this.failures = 0;
      this.rejectedTokens = 0;
      this.retryTimer = null;
      this.hiddenTimer = null;
      this.onVisibility = () => this.visibilityChanged();
    }

    start() {
      document.addEventListener("visibilitychange", this.onVisibility);
      this.heartbeat = setInterval(() => this.checkAlive(), 30_000);
      this.open();
    }

    stop() {
      document.removeEventListener("visibilitychange", this.onVisibility);
      clearInterval(this.heartbeat);
      clearTimeout(this.hiddenTimer);
      this.close();
    }

    setStatus(status) {
      this.status = status;
      this.onChange();
    }

    async open() {
      clearTimeout(this.retryTimer);
      if (this.socket || this.opening) return;
      this.opening = true;
      try {
        const token = await this.auth.accessToken();
        if (!this.opening) return; // closed in the meantime
        const address = new URL("/api/websocket", this.auth.url);
        address.protocol = address.protocol.replace("http", "ws");
        const socket = new WebSocket(address);
        this.socket = socket;
        const giveUp = setTimeout(() => this.dropped(socket), 10_000);
        socket.addEventListener("message", (event) => {
          if (this.socket !== socket) return;
          const message = JSON.parse(event.data);
          if (message.type === "auth_ok") clearTimeout(giveUp);
          this.received(message, token);
        });
        socket.addEventListener("close", () => {
          clearTimeout(giveUp);
          this.dropped(socket);
        });
      } catch (error) {
        if (error instanceof SignedOut) this.setStatus("signed-out");
        else this.retryLater();
      } finally {
        this.opening = false;
      }
    }

    close() {
      clearTimeout(this.retryTimer);
      this.opening = false;
      const socket = this.socket;
      this.socket = null;
      socket?.close();
      for (const { reject } of this.waiting.values()) reject(new Error("Lost the connection to Home Assistant"));
      this.waiting.clear();
    }

    dropped(socket) {
      if (this.socket !== socket) return;
      this.close();
      this.retryLater();
    }

    retryLater() {
      this.failures += 1;
      // One quick, silent retry first: phones drop the socket all the time.
      if (this.failures > 1) this.setStatus("offline");
      if (document.hidden) return;
      const delay = Math.min(30_000, 500 * 2 ** (this.failures - 1));
      clearTimeout(this.retryTimer);
      this.retryTimer = setTimeout(() => this.open(), delay);
    }

    visibilityChanged() {
      clearTimeout(this.hiddenTimer);
      if (document.hidden) {
        this.hiddenTimer = setTimeout(() => this.close(), HIDDEN_CLOSE_MS);
      } else if (this.socket) {
        this.checkAlive();
      } else if (this.status !== "signed-out") {
        this.failures = 0;
        this.open();
      }
    }

    // A phone that slept can hold a socket that looks open but is dead.
    checkAlive() {
      const socket = this.socket;
      if (!socket || this.status !== "online" || document.hidden) return;
      this.request({ type: "ping" }, 4_000).catch(() => this.dropped(socket));
    }

    received(message, token) {
      switch (message.type) {
        case "auth_required":
          this.socket.send(JSON.stringify({ type: "auth", access_token: token }));
          break;
        case "auth_ok":
          this.failures = 0;
          this.rejectedTokens = 0;
          this.subscribe();
          break;
        case "auth_invalid":
          this.tokenRejected();
          break;
        case "event":
          this.applyChanges(message.event);
          break;
        case "pong":
          this.settle(message.id, true);
          break;
        case "result":
          this.settle(message.id, message.success, message.error);
          break;
      }
    }

    tokenRejected() {
      this.close();
      this.rejectedTokens += 1;
      if (this.rejectedTokens > 1) {
        this.auth.forget();
        this.setStatus("signed-out");
      } else {
        this.auth.expireAccessToken();
        this.open();
      }
    }

    subscribe() {
      this.states = {};
      const socket = this.socket;
      this.request({ type: "subscribe_entities", entity_ids: this.entityIds }).catch(() => this.dropped(socket));
    }

    // Compressed state messages: a = added, c = changed (+ and -), r = removed.
    applyChanges({ a: added = {}, c: changed = {}, r: removed = [] }) {
      for (const [id, entity] of Object.entries(added)) {
        this.states[id] = { state: entity.s, attributes: entity.a ?? {} };
      }
      for (const [id, { "+": plus = {}, "-": minus = {} }] of Object.entries(changed)) {
        const entity = this.states[id];
        if (!entity) continue;
        if (plus.s !== undefined) entity.state = plus.s;
        Object.assign(entity.attributes, plus.a);
        for (const name of minus.a ?? []) delete entity.attributes[name];
      }
      for (const id of removed) delete this.states[id];
      this.setStatus("online");
    }

    settle(id, success, error) {
      const waiting = this.waiting.get(id);
      if (!waiting) return;
      this.waiting.delete(id);
      if (success) waiting.resolve();
      else waiting.reject(new Error(error?.message || "Home Assistant refused that"));
    }

    request(message, timeout = 10_000) {
      return new Promise((resolve, reject) => {
        if (this.socket?.readyState !== WebSocket.OPEN) {
          reject(new Error("Not connected to Home Assistant"));
          return;
        }
        const id = this.nextId++;
        const timer = setTimeout(() => this.settle(id, false, { message: "Home Assistant didn't answer" }), timeout);
        const done = (settle) => (value) => {
          clearTimeout(timer);
          settle(value);
        };
        this.waiting.set(id, { resolve: done(resolve), reject: done(reject) });
        this.socket.send(JSON.stringify({ ...message, id }));
      });
    }

    call(action, entityId, data = {}, timeout) {
      const [domain, service] = action.split(".");
      return this.request(
        {
          type: "call_service",
          domain,
          service,
          service_data: data,
          ...(entityId && { target: { entity_id: entityId } }),
        },
        timeout,
      );
    }
  }

  // --- Interface -----------------------------------------------------------

  const element = (tag, className, ...children) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.append(...children);
    return node;
  };

  const icon = (name) => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", ICONS[name] ?? "");
    svg.append(path);
    return svg;
  };

  const button = (className, iconName, label, onClick) => {
    const node = element("button", className);
    node.type = "button";
    if (iconName) node.append(icon(iconName));
    if (label) node.append(element("span", "", label));
    node.addEventListener("click", onClick);
    return node;
  };

  const iconButton = (iconName, label, onClick) => {
    const node = button("hc-icon-button", iconName, "", onClick);
    node.setAttribute("aria-label", label);
    node.title = label;
    return node;
  };

  // A name that opens the device in Home Assistant.
  const deviceLink = (host, path, name, title) => {
    const link = element("a", "hc-name", name);
    Object.assign(link, { href: `${host.url}${path}`, target: "_blank", rel: "noreferrer", title });
    return link;
  };

  const moreInfo = (id) => `/dashboard-home/home?more-info-entity-id=${encodeURIComponent(id)}`;

  // Every panel is a card of its own: icon, name and its buttons, then the rest.
  const panel = (className, iconName, name, buttons, ...body) =>
    element(
      "section",
      `hc-panel widget-content-frame ${className}`,
      element("div", "hc-head", icon(iconName), name, element("div", "hc-actions", ...buttons)),
      ...body,
    );

  class LightRow {
    constructor(host, id, name) {
      this.host = host;
      this.id = id;
      this.name = name;
      this.expected = null; // what was just asked for, until the light reports it
      this.dragging = false;

      this.power = iconButton("lightbulb", `${name} light`, () => this.toggle());
      this.power.setAttribute("role", "switch");
      const link = deviceLink(host, moreInfo(id), name, "Colours and more in Home Assistant");
      this.value = element("span", "hc-value");
      this.slider = element("input", "hc-slider");
      Object.assign(this.slider, { type: "range", min: 1, max: 100, step: 1 });
      this.slider.setAttribute("aria-label", `${name} brightness`);
      this.slider.addEventListener("input", () => {
        this.dragging = true;
        this.show(true, Number(this.slider.value));
      });
      // Only on release: these strips have a weak link, so don't flood them.
      this.slider.addEventListener("change", () => {
        this.dragging = false;
        clearTimeout(this.sendTimer);
        this.sendTimer = setTimeout(() => this.setBrightness(Number(this.slider.value)), 150);
        this.expect(true, Number(this.slider.value));
      });

      this.node = element(
        "div",
        "hc-light",
        this.power,
        element("div", "hc-light-body", element("div", "hc-line", link, this.value), this.slider),
      );
    }

    get entity() {
      return this.host.connection.states[this.id];
    }

    get isOn() {
      return this.expected?.on ?? this.entity?.state === "on";
    }

    toggle() {
      const on = !this.isOn;
      this.expect(on, this.lastBrightness ?? 100);
      this.send(on ? "light.turn_on" : "light.turn_off");
    }

    setBrightness(percent) {
      this.expect(true, percent);
      this.send("light.turn_on", { brightness_pct: percent });
    }

    async send(action, data) {
      try {
        await this.host.connection.call(action, this.id, data);
      } catch (error) {
        this.expected = null;
        this.render();
        this.host.showError(`${this.name}: ${error.message}`);
      }
    }

    expect(on, brightness) {
      this.expected = { on, brightness };
      clearTimeout(this.expectTimer);
      this.expectTimer = setTimeout(() => {
        this.expected = null;
        this.render();
      }, 3_000);
      this.render();
    }

    render() {
      if (this.dragging) return;
      const entity = this.entity;
      const available = Boolean(entity) && !["unavailable", "unknown"].includes(entity.state);
      this.node.classList.toggle("hc-unavailable", !available);
      this.power.disabled = this.slider.disabled = !available;

      if (!available) {
        this.expected = null;
        this.show(false, 0);
        this.value.textContent = entity ? "Offline" : "";
        return;
      }

      const reported = Math.round(((entity.attributes.brightness ?? 0) / 255) * 100);
      if (entity.state === "on" && reported) this.lastBrightness = reported;
      const colour = entity.attributes.rgb_color;
      this.node.style.setProperty("--hc-light", colour ? `rgb(${colour.join(" ")})` : "var(--color-primary)");

      const expected = this.expected;
      if (expected && expected.on === (entity.state === "on") && (!expected.on || expected.brightness === reported)) {
        this.expected = null;
      }
      if (this.expected) this.show(this.expected.on, this.expected.brightness);
      else this.show(entity.state === "on", reported);
    }

    show(on, brightness) {
      this.node.classList.toggle("hc-on", on);
      this.power.setAttribute("aria-checked", String(on));
      this.value.textContent = on ? `${brightness}%` : "Off";
      const position = on ? brightness : 0;
      if (!this.dragging) this.slider.value = position;
      this.slider.style.setProperty("--hc-level", `${position}%`);
    }
  }

  // Sleep and Manual are presets of the purifier (Xiaomi's app calls Favorite
  // "Manual"); 1 to 3 are its fan levels, which only count in the Fan preset.
  const PURIFIER_MODES = [
    { name: "Sleep", icon: "weather-night", preset: "Silent", title: "Sleep" },
    { name: "1", icon: "fan", preset: "Fan", level: 1, title: "Level 1" },
    { name: "2", icon: "fan", preset: "Fan", level: 2, title: "Level 2" },
    { name: "3", icon: "fan", preset: "Fan", level: 3, title: "Level 3" },
    { name: "Manual", icon: "tune", preset: "Favorite", title: "Manual: the favourite speed set in Home Assistant" },
  ];

  // The purifier's level follows the air quality through a Home Assistant
  // automation. The header button pauses or resumes that automation; resuming
  // applies the right level at once. A mode picked here doesn't pause it, so
  // it lasts until the automation next has a reason to change the level.
  class PurifierPanel {
    constructor(host, { id, name, automation, pm, level }) {
      this.host = host;
      this.ids = { fan: id, automation, pm, level };
      this.name = name;
      this.picked = null; // the mode just asked for, until the purifier has it

      this.pause = button("hc-chip hc-action", "pause", "Pause auto", () => this.command("automation.turn_off"));
      this.pause.title = "Pause the automation";
      this.resume = button("hc-chip hc-action", "play", "Resume auto", () => this.command("automation.turn_on"));
      this.resume.title = "Resume the automation";
      this.air = element("span", "hc-reading");
      this.statusLine = element("span", "hc-status");
      this.statusLine.setAttribute("role", "status");
      this.modes = PURIFIER_MODES.map((mode) => {
        const node = button("hc-mode", mode.icon, mode.name, () => this.pick(mode));
        node.title = mode.title;
        node.setAttribute("aria-label", mode.title);
        return { ...mode, node };
      });
      const modes = element("div", "hc-modes", ...this.modes.map((mode) => mode.node));
      modes.setAttribute("role", "group");
      modes.setAttribute("aria-label", `${name} mode`);

      this.node = panel(
        "hc-purifier",
        "air-purifier",
        deviceLink(host, moreInfo(id), name, "More in Home Assistant"),
        [this.pause, this.resume],
        element("div", "hc-line", this.air, this.statusLine),
        modes,
      );
    }

    entity(name) {
      const entity = this.host.connection.states[this.ids[name]];
      return entity && !["unavailable", "unknown"].includes(entity.state) ? entity : null;
    }

    async command(action) {
      this.busy = true;
      this.render();
      try {
        await this.host.connection.call(action, this.ids.automation);
      } catch (error) {
        this.host.showError(`${this.name}: ${error.message}`);
      } finally {
        this.busy = false;
        this.render();
      }
    }

    async pick(mode) {
      if (this.picked) return;
      this.picked = mode;
      this.render();
      const { connection } = this.host;
      try {
        // The same two steps as the automation, which watches both entities.
        if (this.entity("fan")?.attributes.preset_mode !== mode.preset) {
          await connection.call("fan.set_preset_mode", this.ids.fan, { preset_mode: mode.preset });
        }
        if (mode.level) await connection.call("number.set_value", this.ids.level, { value: mode.level });
      } catch (error) {
        this.host.showError(`${this.name}: ${error.message}`);
      } finally {
        this.picked = null;
        this.render();
      }
    }

    isActive(mode, fan) {
      if (this.picked) return this.picked.name === mode.name;
      if (fan?.state !== "on" || fan.attributes.preset_mode !== mode.preset) return false;
      return !mode.level || Number(this.entity("level")?.state) === mode.level;
    }

    render() {
      const fan = this.entity("fan");
      const automation = this.entity("automation");
      const pm = this.entity("pm");
      const on = fan?.state === "on";
      this.node.classList.toggle("hc-unavailable", !fan);
      this.node.classList.toggle("hc-on", on);

      this.pause.hidden = automation?.state !== "on";
      this.resume.hidden = automation?.state !== "off";
      this.pause.disabled = this.resume.disabled = Boolean(this.busy);

      this.air.replaceChildren(...(pm ? [element("strong", "", String(Math.round(Number(pm.state)))), " µg/m³"] : []));
      this.statusLine.textContent = this.statusText(fan, automation);
      for (const mode of this.modes) {
        const active = this.isActive(mode, fan);
        mode.node.classList.toggle("hc-active", active);
        mode.node.setAttribute("aria-pressed", String(active));
        mode.node.disabled = !on;
      }
    }

    // The buttons show the level, so this only says what they can't.
    statusText(fan, automation) {
      const known = Object.keys(this.host.connection.states).length > 0;
      if (!known) return "";
      if (!fan) return "Offline";
      if (fan.state !== "on") return "Off";
      if (automation) return automation.state === "on" ? "Automatic" : "Auto paused";
      return "";
    }
  }

  class VacuumPanel {
    constructor(host, { vacuum, battery, status, error, presets }) {
      this.host = host;
      this.ids = { vacuum, battery, status, error };
      this.armed = null;

      this.battery = element("span", "hc-value");
      this.statusLine = element("span", "hc-status");
      this.statusLine.setAttribute("role", "status");
      this.pause = button("hc-chip hc-action", "pause", "Pause", () => this.command("vacuum.pause"));
      this.resume = button("hc-chip hc-action", "play", "Resume", () => this.command("vacuum.start"));
      this.dock = button("hc-chip hc-action", "dock", "Dock", () => this.command("vacuum.return_to_base"));
      this.dock.title = "Send to the dock";

      this.presets = presets.map((preset) => {
        const node = button("hc-chip", preset.icon, preset.name, () => this.pressed(preset));
        node.title = preset.description;
        return Object.assign(preset, { node, label: node.querySelector("span") });
      });

      this.node = panel(
        "hc-vacuum",
        "robot-vacuum",
        deviceLink(host, "/dashboard-home/vacuum", "Vacuum", "Map and settings in Home Assistant"),
        [this.pause, this.resume, this.dock],
        element("div", "hc-line", this.statusLine, this.battery),
        element("div", "hc-chips", ...this.presets.map((preset) => preset.node)),
      );
    }

    state(name) {
      return this.host.connection.states[this.ids[name]]?.state;
    }

    async command(action) {
      this.disarm();
      try {
        await this.host.connection.call(action, this.ids.vacuum, {}, 20_000);
      } catch (error) {
        this.host.showError(`Vacuum: ${error.message}`);
      }
    }

    // The first tap explains the preset, the second one starts the robot, so
    // a stray tap while scrolling on a phone can't. Nor can a double click.
    pressed(preset) {
      if (this.armed !== preset) {
        this.disarm();
        this.armed = preset;
        this.armedAt = performance.now();
        this.armedTimer = setTimeout(() => this.disarm(), CONFIRM_MS);
        this.render();
        return;
      }
      if (performance.now() - this.armedAt < DOUBLE_CLICK_MS) return;
      this.disarm();
      this.run(preset);
    }

    disarm() {
      clearTimeout(this.armedTimer);
      this.armed = null;
      this.render();
    }

    async run(preset) {
      this.starting = preset;
      this.render();
      try {
        // Calling the script itself (not script.turn_on) waits for it, so its
        // errors come back, such as a missing mop pad.
        await this.host.connection.call(preset.script, null, {}, 60_000);
      } catch (error) {
        this.host.showError(`${preset.name}: ${error.message}`);
      } finally {
        this.starting = null;
        this.render();
      }
    }

    render() {
      const state = this.state("vacuum");
      const available = Boolean(state) && !["unavailable", "unknown"].includes(state);
      const busy = state === "cleaning" || state === "paused";
      this.node.classList.toggle("hc-unavailable", !available);
      this.node.classList.toggle("hc-on", state === "cleaning" || state === "returning");

      this.pause.hidden = state !== "cleaning";
      this.resume.hidden = state !== "paused";
      this.dock.hidden = !["cleaning", "paused", "idle", "error"].includes(state);

      if (!available) this.armed = null;
      const battery = this.state("battery");
      // The description of a preset needs the whole line.
      this.battery.textContent =
        available && !this.armed && Number.isFinite(parseFloat(battery)) ? `${parseFloat(battery)}%` : "";
      this.statusLine.textContent = this.statusText(state, available);
      for (const preset of this.presets) {
        const armed = this.armed === preset;
        preset.node.classList.toggle("hc-armed", armed);
        preset.node.disabled = !available || busy || Boolean(this.starting);
        preset.label.textContent = armed ? "Tap to start" : preset.name;
      }
    }

    statusText(state, available) {
      if (!state) return "";
      if (!available) return "Offline";
      if (this.armed) return this.armed.description;
      if (this.starting) return `Starting: ${this.starting.name}`;
      const problem = this.state("error");
      if (state === "error" && problem && problem !== "OK") return problem;
      const detail = this.state("status");
      const known = detail && !["unavailable", "unknown"].includes(detail) ? detail : state;
      return VACUUM_STATUS[known] ?? known.replaceAll("_", " ");
    }
  }

  class HomeControls extends HTMLElement {
    connectedCallback() {
      if (!this.connection) {
        this.build();
        this.widget = this.closest(".widget");
        this.spot = document.createComment("home-controls");
        this.widget?.before(this.spot);
        PHONE.addEventListener("change", () => this.moveToColumn());
        if (this.moveToColumn()) return; // moving it has just called this again
      }
      this.connect();
    }

    disconnectedCallback() {
      this.connection.stop();
    }

    // A phone shows one column at a time and starts with the wide one, so the
    // card goes to the top of that column there. On a PC it stays where
    // home.yml puts it.
    moveToColumn() {
      const main = this.widget?.closest(".page-columns")?.querySelector(".page-column-full");
      const column = PHONE.matches ? main : this.spot.parentElement;
      if (!main || this.widget.parentElement === column) return false;
      if (PHONE.matches) main.prepend(this.widget);
      else this.spot.after(this.widget);
      return true;
    }

    build() {
      const { haUrl, vacuum, battery, status, error } = this.dataset;
      this.url = haUrl;
      const items = (kind) =>
        [...this.querySelectorAll(`data[data-${kind}]`)].map((node) => ({ ...node.dataset, id: node.value, name: node.textContent.trim() }));
      const lights = items("light");
      const purifiers = items("purifier");
      const presets = items("preset").map((item) => ({ ...item, script: item.id }));

      this.auth = new Auth(this.url);
      this.connection = new Connection(
        this.auth,
        [
          ...lights.map((light) => light.id),
          ...purifiers.flatMap(({ id, automation, pm, level }) => [id, automation, pm, level]),
          vacuum,
          battery,
          status,
          error,
        ].filter(Boolean),
        () => this.render(),
      );

      this.lights = lights.map((light) => new LightRow(this, light.id, light.name));
      this.allOff = button("hc-chip hc-action", "lightbulb-group-off", "All off", () => {
        for (const light of this.lights) if (light.isOn && !light.power.disabled) light.toggle();
      });
      this.allOff.title = "Turn all lights off";
      this.purifiers = purifiers.map((purifier) => new PurifierPanel(this, purifier));
      this.vacuum = new VacuumPanel(this, { vacuum, battery, status, error, presets });

      this.message = element("p", "hc-message");
      this.message.setAttribute("role", "alert");
      this.signInButton = button("hc-chip hc-sign-in", "", "Sign in", () => this.signIn());
      this.notice = element("div", "hc-notice widget-content-frame", this.message, this.signInButton);
      this.panels = element(
        "div",
        "hc-panels",
        panel(
          "hc-lights",
          "lightbulb-group",
          element("span", "hc-name", "Lights"),
          [this.allOff],
          ...this.lights.map((light) => light.node),
        ),
        ...this.purifiers.map((purifier) => purifier.node),
        this.vacuum.node,
      );
      this.replaceChildren(this.notice, this.panels);
      this.render();
    }

    async connect() {
      try {
        await this.auth.finishSignIn();
      } catch (error) {
        this.showError(error.message);
      }
      if (this.isConnected) this.connection.start();
    }

    async signIn() {
      try {
        if (window.top === window) {
          await this.auth.signIn(); // leaves this page
          return;
        }
        await this.auth.signInWithWindow();
        this.connection.setStatus("connecting");
        await this.connection.open();
      } catch (error) {
        this.showError(error.message);
      }
    }

    showError(text) {
      this.error = text;
      clearTimeout(this.errorTimer);
      this.errorTimer = setTimeout(() => {
        this.error = null;
        this.render();
      }, 8_000);
      this.render();
    }

    render() {
      const { status } = this.connection;
      const signedOut = status === "signed-out";
      const offline = status === "offline";
      const text = offline
        ? "Can't reach Home Assistant. Trying again."
        : (this.error ??
          (signedOut ? "Sign in to Home Assistant once on this device to control the lights, the air purifier and the vacuum." : ""));
      this.message.textContent = text;
      this.message.classList.toggle("color-negative", offline || Boolean(this.error));
      this.signInButton.hidden = !signedOut;
      this.notice.hidden = !text;
      this.panels.hidden = signedOut;
      this.panels.inert = status !== "online";
      this.panels.classList.toggle("hc-waiting", status !== "online");

      for (const light of this.lights) light.render();
      this.allOff.disabled = !this.lights.some((light) => light.isOn);
      for (const purifier of this.purifiers) purifier.render();
      this.vacuum.render();
    }
  }

  customElements.define("home-controls", HomeControls);
})();
