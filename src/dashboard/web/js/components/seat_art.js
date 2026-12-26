/**
 * Rysunek fotela Alfy 156 (skóra, pionowe przeszycia) odrysowany ze zdjęcia
 * foteli właściciela. Jeden <symbol> na stronie, pokazywany przez <use>
 * (components/seat_bars.js). Kolor i siła podświetlenia przeszyć przychodzą
 * zmiennymi CSS, które przechodzą do wnętrza <use>:
 *   --back-c / --back-o         oparcie: kolor, krycie 0..1
 *   --cushion-c / --cushion-o   siedzisko
 * Rysunek patrzy w lewo; lewy fotel jest lustrzanym odbiciem (seat_bars.css),
 * więc oba są zwrócone do środka ekranu, a panel boczny mają przy drzwiach.
 */
const SeatArt = (() => {
    "use strict";
    // Obrysy użyte więcej niż raz (kształt, cień i podświetlenie).
    const HEAD = "M304 100C305 78 311 56 321 42Q328 33 346 34L416 53Q428 56 431 68Q438 96 437 130Q436 145 425 149L408 154Q402 155 396 152L314 123Q303 119 304 100Z";
    const BACK = "M250 396C232 388 220 378 215 364C205 338 206 314 214 294C224 270 242 256 252 240C268 214 274 184 285 164Q291 153 306 152Q352 151 398 182Q424 183 436 192Q451 205 453 236Q452 262 446 284L432 348Q426 384 415 408Q406 430 396 440L348 466Z";
    const SIDE = "M400 200Q413 201 415 216Q415 250 398 283C380 316 355 350 349 378Q341 420 348 466L396 440Q406 430 415 408Q426 384 432 348L446 284Q452 262 453 236Q451 205 436 192Q424 183 398 182Q392 186 389 196Z";
    const PLEAT_B = "M287 256L375 303C370 326 355 350 346 378Q334 414 336 457L249 391Q246 370 254 346C264 318 276 290 287 256Z";
    const CUSHION = "M250 396Q236 386 214 386L150 393C118 400 82 424 71 450C61 474 62 488 72 502L112 552L137 576Q146 583 156 582Q182 592 208 588C252 576 292 552 314 524Q332 500 348 466Z";
    const PLEAT_C = "M152 442L247 405L323 473L233 522Z";
    const AIRBAG = "M424 276Q432 269 442 271Q449 273 447 287L430 360Q425 390 418 399Q411 407 398 406L388 405Q376 401 378 386C382 366 392 350 399 332Z";
    /** Szwy: ciemny rowek i jasna krawędź obok, jak na przeszytej skórze. */
    const seam = (d, w) => `<path d="${d}" stroke="#4a2a10" stroke-width="${w || 2.4}"/><path d="${d}" stroke="#f3cf9a" stroke-opacity=".5" stroke-width="1.1" transform="translate(-1.8 -1)"/>`;
    // Przeszycia: między lewą i prawą krawędzią panelu, od góry do dołu.
    const ribsBack = [[304.6, 265, 269, 318, 266, 405], [322.2, 274.5, 285, 325, 283, 418],
        [339.8, 284, 302, 332, 300, 431], [357.4, 293.5, 321, 338, 317, 444]]
        .map(([x, y, cx, cy, ex, ey]) => `M${x} ${y}Q${cx - 6} ${cy + 6} ${ex} ${ey}`);
    const ribsCushion = [1, 2, 3, 4, 5].map((i) => {
        const f = i / 6;
        const x1 = 152 + 81 * f, y1 = 442 + 80 * f, x2 = 247 + 76 * f, y2 = 405 + 68 * f;
        return `M${x1.toFixed(1)} ${y1.toFixed(1)}Q${((x1 + x2) / 2 - 3).toFixed(1)} ${((y1 + y2) / 2 - 7).toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)}`;
    });
    const grad = (id, x1, y1, x2, y2, stops) => `<linearGradient id="${id}" gradientUnits="userSpaceOnUse" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}">`
        + stops.map(([o, c]) => `<stop offset="${o}" stop-color="${c}"/>`).join("") + `</linearGradient>`;

    const SYMBOL = `<svg width="0" height="0" style="position:absolute" aria-hidden="true"><defs>
        ${grad("sa-head", 310, 50, 420, 150, [[0, "#deb17c"], [.55, "#c08a52"], [1, "#8d5a2b"]])}
        ${grad("sa-headside", 405, 60, 440, 140, [[0, "#c08c56"], [1, "#74451d"]])}
        ${grad("sa-back", 215, 250, 430, 330, [[0, "#d9a76c"], [.3, "#c28a4e"], [.75, "#ab733a"], [1, "#8a5626"]])}
        ${grad("sa-top", 300, 160, 385, 300, [[0, "#dfb079"], [.5, "#c38c52"], [1, "#a56d36"]])}
        ${grad("sa-side", 390, 220, 455, 420, [[0, "#b57d44"], [.5, "#925c2a"], [1, "#5f3713"]])}
        ${grad("sa-airbag", 385, 300, 450, 380, [[0, "#c99459"], [1, "#8c5727"]])}
        ${grad("sa-pleatb", 250, 300, 370, 370, [[0, "#bd8549"], [.5, "#c9945a"], [1, "#94602d"]])}
        ${grad("sa-cushion", 90, 410, 230, 590, [[0, "#d8a56a"], [.5, "#bb8247"], [1, "#7c4a1d"]])}
        ${grad("sa-front", 70, 450, 190, 560, [[0, "#e2b37b"], [.45, "#c58d52"], [1, "#935e2b"]])}
        ${grad("sa-pleatc", 160, 440, 310, 480, [[0, "#d09b60"], [1, "#a16a33"]])}
        ${grad("sa-bolster", 200, 520, 260, 590, [[0, "#cb955a"], [.6, "#9a6430"], [1, "#58310f"]])}
        <linearGradient id="sa-shade" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".22"/><stop offset=".45" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#1a0a00" stop-opacity=".4"/></linearGradient>
        <filter id="sa-blur" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="9"/></filter>
        <filter id="sa-soft" x="-30%" y="-30%" width="160%" height="160%"><feGaussianBlur stdDeviation="5"/></filter>
        <clipPath id="sa-cb"><path d="${BACK}"/></clipPath><clipPath id="sa-cc"><path d="${CUSHION}"/></clipPath>
        <symbol id="seat156" viewBox="48 22 420 584">
          <g fill="none" stroke-linecap="round" stroke-linejoin="round">
            <path d="M200 584Q290 566 350 466L394 442Q376 494 322 536Q272 580 212 598Z" fill="#232327" stroke="#3f3f46" stroke-width="2"/>
            <path d="M337 118V159M402 146V183" stroke="#3a3a41" stroke-width="9"/>
            <path d="M335 124V156M400 156V180" stroke="#b9b9c2" stroke-width="2.4"/>
            <path d="${HEAD}" fill="url(#sa-head)"/>
            <path d="M417 53Q428 56 431 68Q438 96 437 130Q436 145 425 149L403 154Q400 100 407 70Q410 56 417 53Z" fill="url(#sa-headside)"/>
            ${seam("M403 153Q400 100 407 71Q410 57 417 54")}
            <path d="M318 74Q326 48 342 46L398 60" stroke="#fff1d8" stroke-opacity=".4" stroke-width="7" filter="url(#sa-soft)"/>

            <path d="${BACK}" fill="url(#sa-back)"/>
            <g clip-path="url(#sa-cb)">
              <path d="M300 160L295 208L287 256L375 303Q380 246 398 202Q396 188 402 182Q352 151 300 152Z" fill="url(#sa-top)"/>
              <path d="M306 172Q344 168 392 196" stroke="#fff1d8" stroke-opacity=".45" stroke-width="9" filter="url(#sa-soft)"/>
              <path d="M283 180C272 222 262 240 246 262C226 288 218 312 222 346" stroke="#fff1d8" stroke-opacity=".5" stroke-width="10" filter="url(#sa-soft)"/>
              <path d="M284 262C250 280 236 320 238 374L250 392Q246 364 256 340Q276 296 284 262Z" fill="#6b3f18" fill-opacity=".45" filter="url(#sa-soft)"/>
            </g>
            <path d="${PLEAT_B}" fill="url(#sa-pleatb)"/>
            <path d="${PLEAT_B}" style="fill:var(--back-c,none);fill-opacity:var(--back-o,0)"/>
            <path d="${PLEAT_B}" fill="url(#sa-shade)"/>
            ${ribsBack.map((d) => seam(d, 3)).join("")}
            ${seam("M287 256L375 303", 3)}${seam("M287 256C278 290 264 318 254 346Q246 370 249 391")}
            ${seam("M302 158L295 208L287 256")}${seam("M287 256C254 268 230 306 237 372")}
            ${seam("M397 204Q380 250 375 303C368 328 354 350 346 378Q335 410 335 455")}
            <path d="${SIDE}" fill="url(#sa-side)"/>
            <path d="M400 200Q413 201 415 216Q415 250 398 283C380 316 355 350 349 378Q341 420 348 466" stroke="#4a2a10" stroke-width="3.4"/>
            <path d="M400 197Q416 199 418 216Q418 251 401 284C383 317 358 351 352 379Q345 420 351 462" stroke="#e8bd85" stroke-opacity=".75" stroke-width="1.8"/>
            <path d="${AIRBAG}" fill="url(#sa-airbag)" stroke="#3d210b" stroke-width="2.4"/>
            <path d="M428 282Q416 310 404 338Q388 368 384 388" stroke="#ffe9c9" stroke-opacity=".4" stroke-width="4" filter="url(#sa-soft)"/>
            <ellipse cx="408" cy="383" rx="5.5" ry="4" fill="#1b1b1e" stroke="#8a8a92" stroke-width="1"/>

            <path d="${CUSHION}" fill="url(#sa-cushion)"/>
            <g clip-path="url(#sa-cc)">
              <path d="M233 522Q190 528 163 548Q142 562 138 580L208 592Q300 570 352 466L323 473Z" fill="url(#sa-bolster)"/>
              <path d="M152 442L233 522Q190 528 163 546Q144 558 136 580L50 510L66 462Q104 444 152 442Z" fill="url(#sa-front)"/>
              <path d="M84 470Q120 456 146 466M80 486L140 556" stroke="#fff6e6" stroke-opacity=".6" stroke-width="13" filter="url(#sa-soft)"/>
              <path d="M96 430Q140 402 222 398" stroke="#fff1d8" stroke-opacity=".5" stroke-width="12" filter="url(#sa-soft)"/>
              <path d="M178 566Q232 556 300 504" stroke="#fff1d8" stroke-opacity=".5" stroke-width="8" filter="url(#sa-soft)"/>
              <path d="M240 392L350 470" stroke="#2a1404" stroke-opacity=".7" stroke-width="16" filter="url(#sa-soft)"/>
            </g>
            <path d="${PLEAT_C}" fill="url(#sa-pleatc)"/>
            <path d="${PLEAT_C}" style="fill:var(--cushion-c,none);fill-opacity:var(--cushion-o,0)"/>
            <path d="${PLEAT_C}" fill="url(#sa-shade)"/>
            ${ribsCushion.map((d) => seam(d, 3)).join("")}
            ${seam("M152 442L233 522", 3)}${seam("M152 442L247 405L323 473L233 522Q190 528 163 546Q144 558 137 576")}
            ${seam("M152 442Q104 442 70 466")}
            <path d="M158 577Q196 586 240 562Q306 530 344 470" stroke="#efc791" stroke-opacity=".85" stroke-width="2.2"/>
            <path d="M160 581Q198 590 242 566Q308 533 346 473" stroke="#3d210b" stroke-width="1.6"/>
            <path d="${PLEAT_B}" filter="url(#sa-blur)" style="fill:var(--back-c,none);fill-opacity:calc(var(--back-o,0) * .55)"/>
            <path d="${PLEAT_C}" filter="url(#sa-blur)" style="fill:var(--cushion-c,none);fill-opacity:calc(var(--cushion-o,0) * .55)"/>
          </g>
        </symbol></defs></svg>`;

    /** Dodaj <symbol> do strony (raz). */
    function install() {
        if (document.getElementById("seat156")) return;
        const holder = document.createElement("div");
        holder.innerHTML = SYMBOL;
        document.body.appendChild(holder.firstElementChild);
    }
    /** Znaczniki rysunku; wymaga install(). */
    const PIC = `<svg class="seat-pic" viewBox="0 0 420 584" aria-hidden="true"><use href="#seat156"/></svg>`;

    return { install, PIC };
})();
if (typeof window !== "undefined") window.SeatArt = SeatArt;
