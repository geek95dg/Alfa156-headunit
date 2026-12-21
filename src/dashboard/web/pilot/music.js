/**
 * Zakładka „Muzyka” Pilota WWW: lokalny odtwarzacz BCM, biblioteka,
 * kopiowanie z pendrive'a i pobieranie z jw.org.
 *
 * Serwer: src/dashboard/web_music.py (/api/music/*). Zapytania idą przez
 * window.PilotApi (pilot.js): z telefonu z tokenem parowania, w kiosku
 * (?kiosk=1) bez niego. Stan odtwarzacza i zadania (kopiowanie/pobieranie)
 * odpytywany co sekundę, tylko gdy zakładka jest widoczna. Wszystkie nazwy
 * plików wstawiane przez textContent (nigdy innerHTML).
 *
 * Układ (jak w zwykłym odtwarzaczu): po lewej drzewo folderów
 * (/api/music/tree) i PŁASKA lista wszystkich utworów zaznaczonego folderu
 * razem z podfolderami (/api/music/tracks, z wyszukiwaniem) — muzyka nie
 * jest schowana w katalogach; stuknięcie utworu gra całą widoczną listę od
 * niego (POST /api/music/play z „scope” i „q”). Po prawej „Teraz gra”:
 * okładka zastępcza (kolor i litera z albumu), sterowanie i „Następne”
 * (/api/music/queue). Zakładki „Z pendrive'a” / „Z jw.org” dokładają muzykę.
 */
(() => {
    "use strict";
    const $ = (sel) => document.querySelector(sel);
    const $$ = (sel) => Array.from(document.querySelectorAll(sel));
    const api = () => window.PilotApi;
    let timer = 0;
    let libPath = "";        // folder selected in the tree ("" = whole library)
    let libQuery = "";       // search text of the track list
    let tree = null;         // last /api/music/tree answer
    const expanded = new Set([""]);   // open folders of the tree
    let queueKey = "";       // file|shuffle|repeat the "Następne" list was read for
    let searchTimer = 0;
    let usbId = "";
    let usbPath = "";
    let jwListing = null;
    let lastFile = "";
    let lastJobState = "";
    let lastDur = 0;        // seconds of the current track (seek bar)

    function el(tag, cls, text) {
        const e = document.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined) e.textContent = text;
        return e;
    }

    /** Ikona z podzbioru Material Symbols (pilot.css .i). */
    function icon(name) {
        const i = el("span", "i", name);
        i.setAttribute("aria-hidden", "true");
        return i;
    }
    function setIcon(sel, name) {
        const i = $(sel + " .i");
        if (i && i.textContent !== name) i.textContent = name;
    }

    function size(n) {
        if (typeof n !== "number" || !isFinite(n)) return "";
        if (n >= 1e9) return (n / 1e9).toFixed(1) + " GB";
        if (n >= 1e6) return (n / 1e6).toFixed(1) + " MB";
        return Math.max(1, Math.round(n / 1e3)) + " kB";
    }

    function mmss(s) {
        if (typeof s !== "number" || !isFinite(s) || s < 0) return "0:00";
        const m = Math.floor(s / 60);
        return m + ":" + String(Math.floor(s % 60)).padStart(2, "0");
    }

    const ERRORS = {
        no_space: "Za mało miejsca na dysku BCM.",
        busy: "Trwa inne kopiowanie/pobieranie — poczekaj albo przerwij.",
        no_audio: "Brak plików muzycznych w zaznaczeniu.",
        no_stick: "Nie widzę tego pendrive'a — wyjęty?",
        network: "Brak połączenia z jw.org (internet w aucie?).",
        not_found: "Nie znaleziono.",
        bad_pub: "Zły kod publikacji (małe litery i cyfry, np. sjjm).",
        bad_lang: "Zły kod języka (np. P = polski, E = angielski).",
        bad_key: "Nieznana kategoria wideo.",
        bad_response: "jw.org odpowiedziało czymś nieczytelnym — spróbuj później.",
        player: "Odtwarzacz BCM nie wystartował (mpv).",
        unpaired: "Telefon nie jest sparowany.",
        disabled: "Muzyka jest wyłączona w konfiguracji BCM (music.enabled).",
    };
    const err = (out, fallback) => ERRORS[out && out.error] || fallback || "Nie udało się.";

    function crumbs(box, path, onGo, rootName) {
        box.textContent = "";
        const parts = path ? path.split("/") : [];
        const home = el("button", "", rootName);
        home.addEventListener("click", () => onGo(""));
        box.appendChild(home);
        parts.forEach((p, i) => {
            const b = el("button", "", p);
            b.addEventListener("click", () => onGo(parts.slice(0, i + 1).join("/")));
            box.appendChild(b);
        });
    }

    // ── Teraz gra + zadanie ────────────────────────────────────────────
    async function poll() {
        let r;
        try { r = await api().get("/api/music/state"); } catch (e) { return; }
        if (r.status !== 200) return;
        // While there is a video, the card and its buttons are the video's
        // (the server routes /api/music/control to it).
        const vid = r.out.video || null;
        const p = vid ? { ...vid, active: true, artist: "Wideo jw.org" } : (r.out.player || {});
        $("#np").classList.toggle("video", !!vid);
        $("#np-vid").hidden = !(vid && api().kiosk);
        vidNow(vid);
        $("#np-title").textContent = p.active ? (p.title || "—") : "Odtwarzacz BCM nie gra";
        const sub = [p.artist, p.album].filter(Boolean).join(" · ");
        $("#np-sub").textContent = p.active
            ? `${sub}${sub && p.count ? " · " : ""}${p.count ? `${(p.index || 0) + 1}/${p.count}` : ""}`
            : "Wybierz folder albo utwór w bibliotece.";
        lastDur = p.active && p.duration > 0 ? p.duration : 0;
        $("#np-pos").textContent = mmss(p.active ? p.position : 0);
        $("#np-dur").textContent = mmss(lastDur);
        $("#np-fill").style.width = lastDur > 0 ? Math.min(100, (p.position / lastDur) * 100) + "%" : "0";
        setIcon("#np-play", p.playing ? "pause" : "play_arrow");
        $("#np-shuffle").classList.toggle("on", p.shuffle === true);
        $("#np-repeat").classList.toggle("on", p.repeat === "all" || p.repeat === "one");
        $("#np-repeat").dataset.mode = p.repeat === "one" ? "one" : (p.repeat === "all" ? "all" : "off");
        setIcon("#np-repeat", p.repeat === "one" ? "repeat_one" : "repeat");
        if (p.file !== lastFile) { lastFile = p.file || ""; markPlaying(); }
        art(p);
        const qk = `${p.active ? p.file : ""}|${p.shuffle}|${p.repeat}|${p.index}`;
        if (qk !== queueKey) { queueKey = qk; loadQueue(p.active && !vid); }
        const j = r.out.job || {};
        const box = $("#job");
        if (j.state && j.state !== "idle") {
            box.hidden = false;
            const what = j.kind === "download" ? "Pobieranie z jw.org" : "Kopiowanie z pendrive'a";
            const states = { running: "", done: " — gotowe", cancelled: " — przerwane", failed: " — błąd" };
            const skipped = j.skipped ? `, pominięte (już są): ${j.skipped}` : "";
            const errNote = j.error ? " (część plików z błędem)" : "";
            $("#job-text").textContent = `${what}${states[j.state] || ""}: ${j.files_done}/${j.files_total} plików, ${size(j.bytes_done)} z ${size(j.bytes_total)}${skipped}${errNote}${j.state === "running" && j.current ? " · " + j.current : ""}`;
            $("#job-fill").style.width = j.bytes_total > 0 ? Math.min(100, (j.bytes_done / j.bytes_total) * 100) + "%" : "0";
            $("#job-cancel").hidden = j.state !== "running";
            if (lastJobState === "running" && j.state !== "running") { loadTree(); loadTracks(); }
        } else {
            box.hidden = true;
        }
        lastJobState = j.state || "";
    }

    function markPlaying() {
        $$("#lib-list li.file").forEach((li) => {
            li.classList.toggle("playing", li.dataset.path === lastFile);
        });
    }

    async function control(action) {
        try { await api().post("/api/music/control", { action }); } catch (e) { /* następny odczyt pokaże stan */ }
        setTimeout(poll, 300);
    }

    // ── Okładka zastępcza i „Następne” ─────────────────────────────────
    /** Kolor i litera z albumu/folderu: ten sam album = ta sama okładka. */
    function art(p) {
        const key = p.active ? (p.album || p.folder || p.title || "") : "";
        const box = $("#np-art");
        if (box.dataset.key === key) return;
        box.dataset.key = key;
        let h = 0;
        for (let i = 0; i < key.length; i++) h = (h * 31 + key.charCodeAt(i)) % 360;
        // CSSOM (nie atrybut style): dozwolone przy CSP bez 'unsafe-inline'.
        box.style.background = key
            ? `linear-gradient(135deg, hsl(${h} 55% 32%), hsl(${(h + 40) % 360} 60% 14%))`
            : "";
        const letter = key.trim().charAt(0).toUpperCase();
        const mark = $("#np-art-letter");
        mark.textContent = "";
        if (letter && /\p{L}|\p{N}/u.test(letter)) mark.textContent = letter;
        else mark.appendChild(icon("music_note"));
    }

    async function loadQueue(active) {
        const box = $("#np-next");
        const ol = $("#np-queue");
        if (!active) { box.hidden = true; return; }
        let r;
        try { r = await api().get("/api/music/queue"); } catch (e) { return; }
        const q = r.status === 200 ? r.out.queue : null;
        ol.textContent = "";
        if (!q) { box.hidden = true; return; }
        box.hidden = false;
        if (q.shuffle) {
            ol.appendChild(el("li", "hint", "Kolejność losowa."));
        } else if (!q.items.length) {
            ol.appendChild(el("li", "hint", "To ostatni utwór na liście."));
        }
        q.items.forEach((it) => ol.appendChild(el("li", "", it.title)));
    }

    // ── Biblioteka: drzewo folderów ────────────────────────────────────
    async function loadTree() {
        let r;
        try { r = await api().get("/api/music/tree"); } catch (e) { return; }
        if (r.status !== 200) { $("#lib-msg").textContent = err(r.out); return; }
        tree = r.out.tree;
        renderTree();
    }

    function findNode(node, path) {
        if (!node) return null;
        if (node.path === path) return node;
        for (const c of node.children) {
            const hit = findNode(c, path);
            if (hit) return hit;
        }
        return null;
    }

    function renderTree() {
        const nav = $("#lib-tree");
        nav.textContent = "";
        if (!tree) return;
        // A folder deleted elsewhere (phone): back to the whole library.
        if (!findNode(tree, libPath)) { libPath = ""; loadTracks(); }
        const add = (node, depth) => {
            const row = el("div", "tree-row" + (node.path === libPath ? " active" : ""));
            row.style.paddingLeft = (6 + depth * 14) + "px";   // CSSOM: OK under CSP
            const open = expanded.has(node.path);
            const caret = el("button", "caret");
            if (node.children.length) caret.appendChild(icon(open ? "expand_more" : "chevron_right"));
            caret.disabled = !node.children.length;
            caret.setAttribute("aria-label", open ? "Zwiń" : "Rozwiń");
            caret.addEventListener("click", () => {
                if (open) expanded.delete(node.path); else expanded.add(node.path);
                renderTree();
            });
            const name = el("button", "tree-name", depth ? node.name : "Wszystkie utwory");
            name.addEventListener("click", () => {
                libPath = node.path;
                expanded.add(node.path);
                renderTree();
                loadTracks();
            });
            row.append(caret, name, el("span", "tree-count", String(node.total)));
            nav.appendChild(row);
            if (open) node.children.forEach((c) => add(c, depth + 1));
        };
        add(tree, 0);
        if (tree.truncated) nav.appendChild(el("div", "hint", "Pokazano pierwsze 1000 folderów."));
    }

    // ── Biblioteka: płaska lista utworów ───────────────────────────────
    async function loadTracks() {
        const path = libPath;
        const q = libQuery;
        let r;
        try {
            r = await api().get(`/api/music/tracks?path=${encodeURIComponent(path)}&q=${encodeURIComponent(q)}`);
        } catch (e) {
            $("#lib-msg").textContent = "Brak połączenia z BCM."; return;
        }
        if (path !== libPath || q !== libQuery) return;   // a newer request is on its way
        if (r.status !== 200) {
            $("#lib-msg").textContent = err(r.out);
            if (path) { libPath = ""; renderTree(); loadTracks(); }
            return;
        }
        const name = path ? path.split("/").pop() : "Wszystkie utwory";
        $("#lib-title").textContent = name;
        $("#lib-del").hidden = !path;
        $("#usb-dest").textContent = path || "Biblioteka";
        const n = r.out.total;
        const words = n === 1 ? "utwór" : (n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? "utwory" : "utworów");
        $("#lib-count").textContent = `${n} ${words}${q ? ` pasujących do „${q}”` : ""}${path ? " · z podfolderami" : ""}`;
        const ul = $("#lib-list");
        ul.textContent = "";
        r.out.tracks.forEach((t, i) => {
            const li = el("li", "file");
            li.dataset.path = t.path;
            const main = el("button", "track");
            main.append(el("span", "num", String(i + 1)));
            const text = el("span", "track-text");
            text.append(el("span", "name", t.name.replace(/\.[^.]+$/, "")));
            // Folder of the track below the selected one (album/artist).
            const sub = path && t.folder.startsWith(path) ? t.folder.slice(path.length).replace(/^\//, "") : t.folder;
            if (sub) text.append(el("span", "where", sub));
            main.append(text);
            main.addEventListener("click", () => play(t.path));
            const del = el("button", "small");
            del.appendChild(icon("delete"));
            del.setAttribute("aria-label", "Usuń plik");
            del.addEventListener("click", () => remove(t.path, t.name, false));
            li.append(main, el("span", "meta", size(t.size)), del);
            ul.appendChild(li);
        });
        const free = typeof r.out.free_bytes === "number" ? ` Wolne miejsce: ${size(r.out.free_bytes)}.` : "";
        if (!n) {
            $("#lib-msg").textContent = q ? "Nic nie pasuje do wyszukiwania."
                : "Pusto. Dodaj muzykę: „Pendrive” albo „jw.org”.";
        } else {
            $("#lib-msg").textContent = r.out.truncated ? `Pokazano pierwsze ${r.out.tracks.length}. Zawęź folder albo wyszukaj.` : "";
        }
        if (free && !q) $("#lib-msg").textContent += free;
        markPlaying();
    }

    /** Gra listę widoczną po lewej (folder + wyszukiwanie) od ``path``
     *  (plik) albo od początku (``path`` = folder). */
    async function play(path, shuffle) {
        const r = await api().post("/api/music/play", { path, scope: libPath, q: libQuery });
        $("#lib-msg").textContent = r.status === 200 ? "" : err(r.out);
        if (r.status === 200 && shuffle) {
            await api().post("/api/music/control", { action: "shuffle" });
        }
        setTimeout(poll, 400);
    }

    const pendingDelete = { path: "", until: 0 };
    async function remove(path, name, isDir) {
        // Dwa stuknięcia w 4 s (bez okien dialogowych — w kiosku ich nie ma).
        if (pendingDelete.path !== path || Date.now() > pendingDelete.until) {
            pendingDelete.path = path;
            pendingDelete.until = Date.now() + 4000;
            $("#lib-msg").textContent = `Stuknij kosz jeszcze raz, żeby usunąć ${isDir ? "folder (z całą zawartością)" : "plik"} „${name}”.`;
            return;
        }
        pendingDelete.path = "";
        const r = await api().post("/api/music/delete", { path });
        $("#lib-msg").textContent = r.out.ok ? `Usunięto „${name}”.` : "Nie udało się usunąć.";
        if (r.out.ok && isDir && path === libPath) libPath = path.split("/").slice(0, -1).join("/");
        loadTree();
        loadTracks();
    }

    // ── Pendrive ───────────────────────────────────────────────────────
    async function scanUsb() {
        $("#usb-msg").textContent = "Szukam…";
        const r = await api().get("/api/music/usb");
        const ul = $("#usb-sticks");
        ul.textContent = "";
        const sticks = (r.out && r.out.sticks) || [];
        $("#usb-msg").textContent = sticks.length ? "" : "Nie widzę pendrive'a. Włóż go do USB BCM i szukaj ponownie.";
        sticks.forEach((s) => {
            const li = el("li", "dir");
            const name = el("span", "name", s.label || s.id);
            name.addEventListener("click", () => { usbId = s.id; browseUsb(""); });
            li.append(name, el("span", "meta", `${size(s.size)} · ${s.fstype}`));
            ul.appendChild(li);
        });
        if (sticks.length === 1) { usbId = sticks[0].id; browseUsb(""); }
    }

    async function browseUsb(path) {
        const r = await api().get(`/api/music/usb/browse?id=${encodeURIComponent(usbId)}&path=${encodeURIComponent(path)}`);
        if (r.status !== 200) { $("#usb-msg").textContent = err(r.out, "Nie mogę otworzyć pendrive'a."); return; }
        usbPath = r.out.path || "";
        $("#usb-browser").hidden = false;
        crumbs($("#usb-crumbs"), usbPath, browseUsb, "Pendrive");
        const ul = $("#usb-list");
        ul.textContent = "";
        const join = (n) => (usbPath ? usbPath + "/" : "") + n;
        const row = (cls, label, rel, meta, open) => {
            const li = el("li", cls);
            const cb = el("input");
            cb.type = "checkbox";
            cb.dataset.path = rel;
            const name = el("span", "name", label);
            name.addEventListener("click", open || (() => { cb.checked = !cb.checked; }));
            li.append(cb, name);
            if (meta) li.appendChild(el("span", "meta", meta));
            ul.appendChild(li);
        };
        r.out.dirs.forEach((d) => row("dir", d.name, join(d.name), "", () => browseUsb(join(d.name))));
        r.out.files.forEach((f) => row("file", f.name, join(f.name), size(f.size)));
        $("#usb-msg").textContent = (r.out.dirs.length || r.out.files.length)
            ? "Zaznacz foldery/pliki i „Kopiuj zaznaczone”. Folder skopiuje się z całą zawartością."
            : "Ten folder nie ma muzyki.";
    }

    async function copyUsb() {
        const paths = $$("#usb-list input:checked").map((c) => c.dataset.path);
        if (!paths.length) { $("#usb-msg").textContent = "Najpierw zaznacz, co skopiować."; return; }
        const r = await api().post("/api/music/usb/copy", { id: usbId, paths, dest: libPath });
        $("#usb-msg").textContent = r.out.ok
            ? `Kopiuję ${r.out.files} plików (${size(r.out.bytes)}) do „${libPath || "Biblioteka"}”.`
            : err(r.out);
        poll();
    }

    async function ejectUsb() {
        const r = await api().post("/api/music/usb/eject", { id: usbId });
        if (r.out.ok) {
            $("#usb-browser").hidden = true;
            $("#usb-sticks").textContent = "";
            $("#usb-msg").textContent = "Pendrive odłączony — można wyjąć.";
        } else {
            $("#usb-msg").textContent = err(r.out, "Nie udało się odłączyć.");
        }
    }

    // ── jw.org ─────────────────────────────────────────────────────────
    async function loadPresets() {
        const r = await api().get("/api/music/jw");
        const sel = $("#jw-pub");
        sel.textContent = "";
        ((r.out && r.out.presets) || []).forEach((p) => {
            const o = el("option", "", p.name);
            o.value = p.pub;
            sel.appendChild(o);
        });
    }

    function jwParams() {
        const code = $("#jw-code").value.trim().toLowerCase();
        return { pub: code || $("#jw-pub").value, lang: ($("#jw-lang").value.trim() || "P").toUpperCase() };
    }

    async function loadJw() {
        const { pub, lang } = jwParams();
        $("#jw-msg").textContent = "Pobieram listę…";
        const r = await api().get(`/api/music/jw?pub=${encodeURIComponent(pub)}&lang=${encodeURIComponent(lang)}`);
        if (r.status !== 200) { $("#jw-msg").textContent = err(r.out); $("#jw-box").hidden = true; return; }
        jwListing = { pub, lang };
        const ul = $("#jw-list");
        ul.textContent = "";
        r.out.tracks.forEach((t) => {
            const li = el("li", "file");
            const cb = el("input");
            cb.type = "checkbox";
            cb.dataset.track = String(t.track);
            const name = el("span", "name", `${t.track}. ${t.title}`);
            name.addEventListener("click", () => { cb.checked = !cb.checked; });
            li.append(cb, name, el("span", "meta", size(t.size)));
            ul.appendChild(li);
        });
        $("#jw-box").hidden = false;
        $("#jw-msg").textContent = `${r.out.name}: ${r.out.tracks.length} utworów.`;
    }

    async function downloadJw() {
        if (!jwListing) return;
        const tracks = $$("#jw-list input:checked").map((c) => Number(c.dataset.track));
        if (!tracks.length) { $("#jw-msg").textContent = "Zaznacz utwory (albo „Zaznacz wszystkie”)."; return; }
        const r = await api().post("/api/music/jw/download", { ...jwListing, tracks });
        $("#jw-msg").textContent = r.out.ok
            ? `Pobieram ${r.out.files} plików (${size(r.out.bytes)}) do „${r.out.folder}”.`
            : err(r.out);
        poll();
    }

    // ── Wideo jw.org ───────────────────────────────────────────────────
    // Stos kategorii (okruszki): [{key, name}], "" = lista startowa.
    let vidStack = [{ key: "", name: "Wideo jw.org" }];

    function dur(s) {
        if (typeof s !== "number" || !(s > 0)) return "";
        const h = Math.floor(s / 3600);
        const m = Math.floor((s % 3600) / 60);
        return h ? `${h} h ${m} min` : `${Math.max(1, m)} min`;
    }

    function vidNow(now) {
        $("#vid-now").hidden = !now;
        if (now) $("#vid-now-text").textContent = `Na ekranie BCM: ${now.title}`;
    }

    async function loadVid(depth) {
        vidStack = vidStack.slice(0, depth + 1);
        const cat = vidStack[vidStack.length - 1];
        const box = $("#vid-crumbs");
        box.textContent = "";
        vidStack.forEach((c, i) => {
            const b = el("button", "", c.name);
            b.addEventListener("click", () => loadVid(i));
            box.appendChild(b);
        });
        $("#vid-msg").textContent = "Pobieram listę z jw.org…";
        $("#vid-cats").textContent = "";
        $("#vid-grid").textContent = "";
        let r;
        try { r = await api().get(`/api/music/jwvideo?cat=${encodeURIComponent(cat.key)}`); } catch (e) {
            $("#vid-msg").textContent = "Brak połączenia z BCM."; return;
        }
        if (vidStack[vidStack.length - 1] !== cat) return;      // clicked on meanwhile
        if (r.status !== 200) { $("#vid-msg").textContent = err(r.out); return; }
        vidNow(r.out.now);
        r.out.subcategories.forEach((c) => {
            const li = el("li", "dir");
            const name = el("span", "name", c.name);
            name.addEventListener("click", () => {
                vidStack.push({ key: c.key, name: c.name });
                loadVid(vidStack.length - 1);
            });
            li.appendChild(name);
            $("#vid-cats").appendChild(li);
        });
        r.out.videos.forEach((v) => {
            const card = el("button", "vid-card");
            const pic = el("div", "vid-pic");
            if (v.poster) {
                const img = el("img");
                img.alt = "";
                img.loading = "lazy";
                img.referrerPolicy = "no-referrer";
                img.src = v.poster;           // jw.org CDN only (server + CSP)
                pic.appendChild(img);
            }
            const d = dur(v.duration);
            if (d) pic.appendChild(el("span", "vid-dur", d));
            card.append(pic, el("span", "vid-title", v.title));
            card.addEventListener("click", () => playVid(cat.key, v));
            $("#vid-grid").appendChild(card);
        });
        $("#vid-msg").textContent = (!r.out.subcategories.length && !r.out.videos.length)
            ? "Pusto w tej kategorii." : "";
    }

    async function playVid(cat, v) {
        $("#vid-msg").textContent = "Włączam na ekranie BCM…";
        const r = await api().post("/api/music/jwvideo/play", { cat, id: v.id });
        if (r.status === 200) {
            vidNow(r.out.video);
            poll();
            $("#vid-msg").textContent = api().kiosk ? ""
                : "Gra na BCM. Obraz: ekran A1 (okładka) albo okno Muzyka.";
        } else {
            $("#vid-msg").textContent = err(r.out);
        }
    }

    // ── Zakładki ───────────────────────────────────────────────────────
    function showSub(name) {
        $$(".subtabs button").forEach((b) => b.classList.toggle("active", b.dataset.sub === name));
        $$("[data-subpanel]").forEach((p) => { p.hidden = p.dataset.subpanel !== name; });
        if (name === "jw" && !$("#jw-pub").options.length) loadPresets();
        if (name === "usb" && !usbId) scanUsb();
        if (name === "vid" && !$("#vid-crumbs").childNodes.length) loadVid(0);
    }

    function bind() {
        document.addEventListener("click", (e) => {
            const b = e.target.closest ? e.target.closest("button") : null;
            if (!b) return;
            if (b.dataset.m) control(b.dataset.m);
            else if (b.dataset.sub) showSub(b.dataset.sub);
        });
        $("#lib-play").addEventListener("click", () => play(libPath, false));
        $("#lib-shuffle").addEventListener("click", () => play(libPath, true));
        $("#lib-del").addEventListener("click", () => {
            if (libPath) remove(libPath, libPath.split("/").pop(), true);
        });
        $("#lib-q").addEventListener("input", (e) => {
            clearTimeout(searchTimer);
            searchTimer = setTimeout(() => { libQuery = e.target.value.trim(); loadTracks(); }, 300);
        });
        $("#usb-scan").addEventListener("click", scanUsb);
        $("#usb-copy").addEventListener("click", copyUsb);
        $("#usb-eject").addEventListener("click", ejectUsb);
        $("#jw-load").addEventListener("click", loadJw);
        $("#jw-get").addEventListener("click", downloadJw);
        $("#jw-all").addEventListener("click", () => {
            const boxes = $$("#jw-list input");
            const all = boxes.every((c) => c.checked);
            boxes.forEach((c) => { c.checked = !all; });
        });
        $("#vid-stop").addEventListener("click", async () => {
            await api().post("/api/music/jwvideo/stop", {});
            vidNow(null);
        });
        const video = (action) => window.parent.postMessage({ type: "bcm-video", action }, location.origin);
        $("#vid-full").addEventListener("click", () => video("full"));
        $("#vid-beside").addEventListener("click", () => video("beside"));
        $("#job-cancel").addEventListener("click", () => api().post("/api/music/job/cancel", {}));
        // Tap on the progress bar: jump there (whole seconds, "seekto:N").
        $("#np-seek").addEventListener("click", (e) => {
            if (!(lastDur > 0)) return;
            const r = e.currentTarget.getBoundingClientRect();
            const frac = Math.max(0, Math.min(1, (e.clientX - r.left) / (r.width || 1)));
            control("seekto:" + Math.floor(frac * lastDur));
        });
        // Kiosk: the whole jw.org site opens in a browser window over the
        // dashboard — the top page does it (music_overlay.js), this frame
        // only asks (same-origin postMessage).
        if (api().kiosk) {
            $("#jw-site-row").hidden = false;
            $("#jw-site").addEventListener("click", () => {
                window.parent.postMessage({ type: "bcm-jw-open" }, location.origin);
            });
        }
    }

    window.Music = {
        show() {
            if (!timer) { poll(); timer = setInterval(poll, 1000); }
            loadTree();
            loadTracks();
        },
        hide() { if (timer) { clearInterval(timer); timer = 0; } },
    };
    document.addEventListener("DOMContentLoaded", bind);
})();
