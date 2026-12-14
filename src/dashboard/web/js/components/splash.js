/**
 * Boot / wake splash overlay.
 *
 * On x86 the DRM `mpv` splash (bcm-splash-main) only covers the COLD-boot
 * gap before X starts — once X owns DRM master for the rest of uptime it
 * can never be replayed, and an S3 wake never reloads the kiosk page. So
 * the wake splash has to live inside the browser: this overlay plays
 * /splash/small.mp4 fullscreen and dismisses itself the moment live data
 * is flowing again ("Flask working"). It fires:
 *
 *   • on page load (any bootup where Chromium actually (re)launches), and
 *   • when the WebSocket reconnects to a DIFFERENT backend process
 *     (`_server_instance` in the data changed): BCM really was started
 *     again, e.g. on wake from S3 (stopped before suspend, started on
 *     resume). A reconnect to the SAME process (a short socket drop) does
 *     not replay it any more — that used to look exactly like a BCM
 *     restart. Only a backend that does not send `_server_instance` yet
 *     falls back to the old rule (gap longer than RECONNECT_GAP_MS).
 *
 * No time-of-day / "12h" gating — it shows on every boot and every wake.
 */
const Splash = (() => {
    const VIDEO_SRC = "/splash/small.mp4";
    const RECONNECT_GAP_MS = 4000;   // a drop longer than this == a real sleep
    const MIN_VISIBLE_MS = 1200;     // never flash for a single frame
    const MAX_VISIBLE_MS = 12000;    // safety: never wedge the screen on the splash
    const HIDE_AFTER_DATA_MS = 600;  // let the dashboard paint under us, then fade

    let _el = null;
    let _shownAt = 0;
    let _hideTimer = null;
    let _maxTimer = null;
    let _downSince = 0;
    let _gotDataSinceShow = false;
    let _instance = null;            // backend process id last seen

    function _build() {
        const wrap = document.createElement("div");
        wrap.id = "bcm-splash-overlay";
        wrap.style.cssText =
            "position:fixed;inset:0;z-index:9999;background:#000;" +
            "display:flex;align-items:center;justify-content:center;" +
            "opacity:1;transition:opacity 0.5s ease;";
        // Muted + playsinline so Chromium autoplays without a gesture.
        wrap.innerHTML =
            '<video id="bcm-splash-video" autoplay loop muted playsinline ' +
            'style="width:100%;height:100%;object-fit:cover;background:#000;" ' +
            'onerror="this.style.display=\'none\'">' +
            '<source src="' + VIDEO_SRC + '" type="video/mp4"></video>';
        return wrap;
    }

    function show() {
        if (_el) return;  // already up
        _el = _build();
        document.body.appendChild(_el);
        _shownAt = Date.now();
        _gotDataSinceShow = false;
        const v = document.getElementById("bcm-splash-video");
        if (v) { try { v.play().catch(() => {}); } catch (e) {} }
        clearTimeout(_maxTimer);
        _maxTimer = setTimeout(hide, MAX_VISIBLE_MS);
    }

    function hide() {
        clearTimeout(_hideTimer); _hideTimer = null;
        clearTimeout(_maxTimer); _maxTimer = null;
        if (!_el) return;
        const el = _el;
        _el = null;
        el.style.opacity = "0";
        setTimeout(() => { try { el.remove(); } catch (e) {} }, 550);
    }

    // Dismiss once data is flowing, but honour the minimum-visible floor so
    // the splash doesn't flicker on a fast reconnect.
    function _onData() {
        if (!_el) return;
        if (_gotDataSinceShow) return;   // schedule the hide only once
        _gotDataSinceShow = true;
        const elapsed = Date.now() - _shownAt;
        const wait = Math.max(MIN_VISIBLE_MS - elapsed, HIDE_AFTER_DATA_MS);
        clearTimeout(_hideTimer);
        _hideTimer = setTimeout(hide, wait);
    }

    function init() {
        // Boot: show immediately on page load; the DataStore subscription
        // below tears it down as soon as the first real frame lands.
        show();
        if (typeof DataStore !== "undefined") {
            DataStore.subscribe("*", _onData);
            // DataStore notifies a key only when its value changes, so this
            // fires exactly when the kiosk is talking to a new BCM process.
            DataStore.subscribe("_server_instance", (id) => {
                if (_instance !== null && id && id !== _instance) show();
                if (id) _instance = id;
            });
            DataStore.subscribe("_connection", (up) => {
                if (!up) {
                    // Every failed retry fires this again: keep the FIRST
                    // drop, so the gap is the whole outage.
                    if (!_downSince) _downSince = Date.now();
                } else if (_instance === null && _downSince
                           && Date.now() - _downSince > RECONNECT_GAP_MS) {
                    // Old backend without _server_instance: a real gap
                    // is the only hint of a sleep/restart.
                    _downSince = 0;
                    show();
                } else {
                    _downSince = 0;
                }
            });
        }
    }

    return { init, show, hide };
})();
