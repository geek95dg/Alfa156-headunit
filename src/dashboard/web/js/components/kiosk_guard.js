/**
 * Kiosk guard — no browser chrome under the driver's finger.
 *
 * The main screen is a touchscreen running Chromium in kiosk mode. Holding
 * a finger still for ~0.5-1 s makes Chromium fire "contextmenu" and open
 * its context menu ("Back / Reload / Save as…"), start a text selection
 * with handles and the magnifier, or pick up an image / link as a drag
 * (the translucent "ghost" that follows the finger). The owner saw these
 * "in random places" — wherever there is text or an <img> under the hold.
 *
 * Blocked here, for the whole document, in the CAPTURE phase on window (so
 * no screen can forget it and no stopPropagation further down can skip it):
 *   - contextmenu — everywhere, text fields included: the kiosk has its own
 *     on-screen keyboard (components/keyboard.js) and nothing in the menu
 *     (paste / "Inspect") is meant for the driver;
 *   - selectstart — except inside a text field (the cursor and selection in
 *     a field being typed into must keep working);
 *   - dragstart — everywhere (images, links, selected text).
 * Never blocked: touchstart / touchmove / pointer events and clicks, so the
 * swipe-up NavBar, the pull-down screen change, the app's own press-and-hold
 * buttons (components/hold.js: 112, "Rozłącz"), the AA touch overlay,
 * sliders and scrolling lists work exactly as before. The CSS half (no
 * touch callout, no selection, no image drag, no pinch / double-tap zoom,
 * no overscroll navigation) is in css/themes.css "Kiosk: no browser chrome".
 * The Chromium flags in ~/.xinitrc (setup-x86.sh) are the third layer.
 *
 * Loaded before app.js (index.html); installs itself at load. Pure parts are
 * exported as window.BCMKioskGuard for the tests.
 */
(function () {
    "use strict";

    /** Is `el` (or what it sits in) a field the user types into? Range,
     *  checkbox, button… inputs are not text and get no selection. */
    function isTextField(el) {
        let node = el;
        // A Text node (selectstart's target) → its element.
        if (node && node.nodeType === 3) node = node.parentNode;
        if (!node || node.nodeType !== 1) return false;
        if (node.isContentEditable) return true;
        const tag = node.tagName;
        if (tag === "TEXTAREA") return true;
        if (tag !== "INPUT") return false;
        return !/^(range|button|checkbox|radio|submit|reset|color|file|image|hidden)$/i
            .test(String(node.type || ""));
    }

    /** Should the browser's default for this event be cancelled? */
    function shouldBlock(type, target) {
        if (type === "contextmenu" || type === "dragstart") return true;
        if (type === "selectstart") return !isTextField(target);
        return false;
    }

    function onEvent(e) {
        if (shouldBlock(e.type, e.target)) e.preventDefault();
    }

    let installed = false;
    function install(win) {
        const w = win || (typeof window !== "undefined" ? window : null);
        if (!w || !w.addEventListener || installed) return false;
        installed = true;
        // Not passive: these listeners exist to call preventDefault(). None
        // of the three events is a scroll/touch event, so a non-passive
        // listener costs nothing on the scroll path.
        for (const type of ["contextmenu", "selectstart", "dragstart"]) {
            w.addEventListener(type, onEvent, { capture: true, passive: false });
        }
        return true;
    }

    const api = { isTextField, shouldBlock, install };
    if (typeof window !== "undefined") {
        window.BCMKioskGuard = api;
        install(window);
    }
    if (typeof module !== "undefined" && module.exports) module.exports = api;
})();
