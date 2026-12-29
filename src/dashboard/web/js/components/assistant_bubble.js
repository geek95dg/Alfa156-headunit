/**
 * Dymek asystenta „Hej Alfa” (#assistant-bubble), modules.voice_assistant.
 *
 * Dane: data.assistant z /ws = web_viewer._assistant_summary tematu
 * voice.assistant (src/assistant/assistant.py): {state, text}. app.js woła
 * AssistantBubble.sync(data.assistant) przy każdej paczce, na każdym ekranie.
 *
 * Nie jest modalny; dotyk zabiera tylko przycisk „stop” (POST
 * /api/assistant/stop: cisza i koniec odpowiedzi). z-index 260: nad treścią i banerem
 * wybudzenia (250), pod oknem wypadku (300) i powiadomieniami (400).
 * Style inline (Tailwind jest prekompilowany), tekst tylko przez textContent.
 */
const AssistantBubble = (() => {
    "use strict";
    const ID = "assistant-bubble";
    const Z_INDEX = 260;
    const ICONS = { listening: "mic", thinking: "more_horiz", answer: "graphic_eq" };
    const LABELS = {
        listening: ["assistant_listening", "Słucham…"],
        thinking: ["assistant_thinking", "Chwila…"],
    };
    let _el = null;
    let _shown = "";
    // The answer stopped here, until the server's state changes: a frame
    // already on its way must not bring the bubble back.
    let _stopped = "";

    /** What to draw for a payload, null = nothing. Pure. */
    function viewOf(a) {
        if (!a || typeof a !== "object" || !ICONS[a.state]) return null;
        const text = typeof a.text === "string" ? a.text : "";
        if (a.state === "answer") return text ? { state: a.state, text, label: null } : null;
        return { state: a.state, text, label: LABELS[a.state] };
    }

    function _stop(ev) {
        ev.stopPropagation();
        _stopped = _shown;
        _remove();
        fetch("/api/assistant/stop", { method: "POST" }).catch(() => { _stopped = ""; });
    }

    function _remove() {
        if (_el && _el.parentNode) _el.parentNode.removeChild(_el);
        _el = null;
        _shown = "";
    }

    function _build(doc) {
        const el = doc.createElement("div");
        el.id = ID;
        el.setAttribute("role", "status");
        el.style.cssText = "position:fixed;left:50%;bottom:72px;transform:translateX(-50%);"
            + `z-index:${Z_INDEX};display:flex;gap:14px;align-items:center;max-width:70vw;`
            + "padding:10px 10px 10px 14px;border-radius:32px;background:rgba(15,15,15,0.94);"
            + "color:#fff;box-shadow:0 6px 24px rgba(0,0,0,0.5);pointer-events:none;";
        const icon = doc.createElement("span");
        icon.className = "material-symbols-outlined";
        icon.style.cssText = "flex:none;width:40px;height:40px;line-height:40px;font-size:24px;"
            + "text-align:center;border-radius:50%;";
        const text = doc.createElement("div");
        text.style.cssText = "font-size:18px;font-weight:600;line-height:1.3;";
        el.appendChild(icon);
        el.appendChild(text);
        const stop = doc.createElement("button");
        stop.type = "button";
        stop.className = "material-symbols-outlined";
        stop.textContent = "stop";
        stop.style.cssText = "flex:none;width:56px;height:56px;line-height:56px;font-size:32px;"
            + "text-align:center;border-radius:50%;background:#b3121d;color:#fff;pointer-events:auto;";
        stop.addEventListener("click", _stop);
        el.appendChild(stop);
        return el;
    }

    function sync(a) {
        if (typeof document === "undefined" || !document.body) return;
        const view = viewOf(a);
        if (!view) {
            _remove();
            _stopped = "";
            return;
        }
        const t = (typeof App !== "undefined" && App && App.t) ? App.t : ((k, d) => d);
        const label = view.label ? t(view.label[0], view.label[1]) : "";
        const text = [view.text, label].filter(Boolean).join(" ");
        const key = view.state + "|" + text;
        if (key === _stopped) return;
        _stopped = "";
        if (_el && _el.parentNode && key === _shown) return;
        if (!_el || !_el.parentNode) {
            _el = _build(document);
            document.body.appendChild(_el);
        }
        _shown = key;
        const [icon, body] = _el.children;
        _el.children[2].setAttribute("aria-label", t("assistant_stop", "Zatrzymaj odpowiedź"));
        icon.textContent = ICONS[view.state];
        icon.style.background = view.state === "listening" ? "#b3121d" : "#3f3f46";
        body.textContent = text;
    }

    return { sync, viewOf, Z_INDEX };
})();

if (typeof module !== "undefined" && module.exports) module.exports = AssistantBubble;
