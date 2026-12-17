/**
 * WebSocket client for real-time event bus data.
 * Connects to /ws for data streaming and /ws/input for keyboard input forwarding.
 */

const DataStore = (() => {
    let _data = {};
    const _subscribers = {};
    let _dataWs = null;
    let _inputWs = null;
    let _reconnectDelay = 1000;
    let _connected = false;
    // Diagnostics for a DISCONNECTED drop: the close code/reason and when it
    // went down, reported to the backend journal (/api/log) on the first frame
    // after the reconnect, with whether the backend is the SAME process
    // (_server_instance unchanged: a socket drop) or a NEW one (BCM really
    // restarted).  journalctl -t bcm-headunit | grep 'WS /ws drop'
    let _drop = null;           // {code, reason, clean, at}, set on close
    let _serverInstance = null; // last _server_instance seen
    // HTTP fallback for AA touches (see sendAATouch): one request at a time,
    // in order, and never more than a handful queued.
    const AA_HTTP_MAX_PENDING = 8;
    let _aaHttpChain = Promise.resolve();
    let _aaHttpPending = 0;

    function connectData() {
        const proto = location.protocol === "https:" ? "wss:" : "ws:";
        _dataWs = new WebSocket(`${proto}//${location.host}/ws`);

        _dataWs.onopen = () => {
            _connected = true;
            _reconnectDelay = 1000;
            document.body.classList.remove("ws-disconnected");
            _notify("_connection", true);
        };

        _dataWs.onmessage = (e) => {
            try {
                const newData = JSON.parse(e.data);
                if (newData._server_instance !== undefined) {
                    _reportDrop(newData._server_instance);
                }
                const changed = [];
                for (const [key, val] of Object.entries(newData)) {
                    if (_data[key] !== val) {
                        changed.push(key);
                    }
                    _data[key] = val;
                }
                // Notify subscribers of changed fields
                for (const key of changed) {
                    _notify(key, _data[key]);
                }
                // Always notify global subscribers
                _notify("*", _data);
            } catch (err) {
                // ignore parse errors
            }
        };

        _dataWs.onclose = (ev) => {
            if (_connected && !_drop) {
                _drop = {
                    code: ev && ev.code !== undefined ? ev.code : "?",
                    reason: (ev && ev.reason) || "",
                    clean: ev && ev.wasClean !== undefined ? ev.wasClean : "?",
                    at: Date.now(),
                };
            }
            _connected = false;
            document.body.classList.add("ws-disconnected");
            _notify("_connection", false);
            setTimeout(connectData, Math.min(_reconnectDelay, 8000));
            _reconnectDelay *= 1.5;
        };

        _dataWs.onerror = () => {
            _dataWs.close();
        };
    }

    function _reportDrop(instance) {
        const prev = _serverInstance;
        _serverInstance = instance;
        if (!_drop) return;
        const d = _drop;
        _drop = null;
        const downS = ((Date.now() - d.at) / 1000).toFixed(1);
        const same = prev === null || prev === instance;
        const msg = `WS /ws drop: code=${d.code} clean=${d.clean}` +
            (d.reason ? ` reason=${String(d.reason).slice(0, 120)}` : "") +
            ` down ${downS} s, backend ` +
            (same ? "same process (socket drop, no BCM restart)"
                  : `NEW process (${prev} -> ${instance}: BCM restarted)`);
        try {
            if (typeof fetch === "function") {
                fetch("/api/log", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ level: "warn", message: msg }),
                }).catch(() => {});
            }
        } catch (e) { /* diagnostics only */ }
    }

    function connectInput() {
        const proto = location.protocol === "https:" ? "wss:" : "ws:";
        _inputWs = new WebSocket(`${proto}//${location.host}/ws/input`);

        _inputWs.onclose = () => {
            setTimeout(connectInput, 2000);
        };
        _inputWs.onerror = () => {
            _inputWs.close();
        };
    }

    function _notify(key, value) {
        const cbs = _subscribers[key];
        if (cbs) {
            for (const cb of cbs) {
                try { cb(value, key); } catch (e) { /* ignore */ }
            }
        }
    }

    return {
        /** Initialize WebSocket connections */
        init() {
            connectData();
            connectInput();
        },

        /** Get current value for a data field */
        get(key, defaultVal) {
            return _data[key] !== undefined ? _data[key] : defaultVal;
        },

        /** Get all current data */
        getAll() {
            return { ..._data };
        },

        /** Subscribe to changes on a specific field. Use "*" for all updates. */
        subscribe(key, callback) {
            if (!_subscribers[key]) _subscribers[key] = [];
            _subscribers[key].push(callback);
        },

        /** Unsubscribe a callback */
        unsubscribe(key, callback) {
            const cbs = _subscribers[key];
            if (cbs) {
                const idx = cbs.indexOf(callback);
                if (idx !== -1) cbs.splice(idx, 1);
            }
        },

        /** Send a keyboard event to the backend */
        sendKey(key) {
            if (_inputWs && _inputWs.readyState === WebSocket.OPEN) {
                _inputWs.send(JSON.stringify({ type: "keydown", key }));
            }
        },

        /**
         * Tell the backend the kiosk was touched ({"type":"activity"} on
         * /ws/input; web_viewer turns it into ui.activity for loopback
         * clients only). Used by components/wake_banner.js — throttled
         * there — so a session after a remote wake is not put to sleep for
         * idleness under a driver who is using the screen. Dropped while
         * the socket is down (best effort, no HTTP fallback).
         */
        sendActivity() {
            if (_inputWs && _inputWs.readyState === WebSocket.OPEN) {
                try {
                    _inputWs.send(JSON.stringify({ type: "activity" }));
                    return true;
                } catch (e) { /* best effort */ }
            }
            return false;
        },

        /**
         * Ask for (target = slider name) or give back (null) the panel knob
         * ({"type":"knob_focus"} on /ws/input; web_viewer accepts it from
         * loopback only and validates the name against a whitelist). Used
         * by components/knob_focus.js. Best effort: while the socket is down
         * nothing is sent, the payload never confirms the lease and the
         * component lets the focus go again.
         */
        sendKnobFocus(target) {
            const t = (typeof target === "string" && /^(bass|treble|fader|balance|eq[0-9]|rear_width|rear_delay|mid|dta_dist_fl|dta_dist_fr|dta_dist_rl|dta_dist_rr|dta_gain_fl|dta_gain_fr|dta_gain_rl|dta_gain_rr|vol_adj_android_auto|vol_adj_bluetooth|vol_adj_fm_radio|startup_volume|startup_volume_max|preamp_reserve)$/.test(target))
                ? target : null;
            if (_inputWs && _inputWs.readyState === WebSocket.OPEN) {
                try {
                    _inputWs.send(JSON.stringify({ type: "knob_focus", target: t }));
                    return true;
                } catch (e) { /* best effort */ }
            }
            return false;
        },

        /**
         * Send an Android Auto touch event (A2 overlay → xdotool on :99).
         * action: "down" | "move" | "up" | "cancel" | "tap"; x, y: 0..1
         * relative to the AA canvas (null for cancel).
         *
         * Normally rides the ordered /ws/input socket. While it is down,
         * tap/down/up/cancel fall back to POST /aa/touch — chained so they
         * reach the server in order (a reordered down/up would leave the
         * AA finger pressed) and bounded. Moves are never sent over HTTP:
         * that would be one request per frame; the drag simply resumes
         * once the socket is back.
         */
        sendAATouch(action, x, y) {
            const msg = { type: "aa_touch", action, x, y };
            if (_inputWs && _inputWs.readyState === WebSocket.OPEN) {
                try {
                    _inputWs.send(JSON.stringify(msg));
                    return true;
                } catch (e) { /* fall through to HTTP */ }
            }
            if (action === "move") return false;
            if (_aaHttpPending >= AA_HTTP_MAX_PENDING) return false;
            _aaHttpPending++;
            let timer = null;
            // .catch before .finally: a failed (or throwing) request must
            // never leave the chain rejected, or every later touch is lost.
            _aaHttpChain = _aaHttpChain.then(() => {
                const ctl = typeof AbortController !== "undefined" ? new AbortController() : null;
                if (ctl) timer = setTimeout(() => ctl.abort(), 2000);
                return fetch("/aa/touch", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ action, x, y }),
                    signal: ctl ? ctl.signal : undefined,
                });
            }).catch(() => {}).finally(() => {
                if (timer) clearTimeout(timer);
                _aaHttpPending--;
            });
            return true;
        },

        /** Check if WebSocket is connected */
        isConnected() {
            return _connected;
        },
    };
})();
