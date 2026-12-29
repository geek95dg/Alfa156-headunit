# Gdzie wchodzi która śruba

Rysunki krok po kroku do złożenia całego headunitu: ramy, pokrywy, kieszeni i panelu przycisków.
Wszystko w jednym pliku do pobrania: [SRUBY.pdf](out/sruby/SRUBY.pdf).

- **Kółko** to otwór, a **przerywana linia** pokazuje, z której strony wkładasz śrubę.
- „Od przodu” to od strony kierowcy, „od tyłu” to od strony deski.
- Na przekrojach śruba jest już dokręcona.
- Co kleić i co wcześniej odłamać, jest w [SKLADANIE.md](SKLADANIE.md).

| Krok | Co wkręcasz | Szt. | Gdzie |
|---|---|---|---|
| [1](#krok-1-sklejenie-ramy) | wkręt 3×10 | 1 | od spodu, w złącze 03A i 03B |
| [2](#krok-2-wtopki) | wtopka M3 | 5 | 3 w górny pas pokrywy, 2 w tył dolnej półki ramy |
| [2](#krok-2-wtopki) | wtopka M4 | 4 | 2 w dolne końce szyn, 2 w okrągłe tuleje pokrywy |
| [3](#krok-3-haki-w-kieszeni) | M4×65 | 2 | od przodu kieszeni, w haki 02L i 02P |
| [3](#krok-3-haki-w-kieszeni) | nakrętka M4 samokontrująca | 4 | po jednej w haku i na końcu śruby |
| [4](#krok-4-kieszeń-do-deski) | wkręt ramki deski, o 5 mm dłuższy | 4 | 2 w górnych rogach kieszeni, 2 pod otworem |
| [5](#krok-5-ekran-i-pokrywa-do-ramy) | M3×8 | 3 | z góry, przez ramę w pokrywę |
| [5](#krok-5-ekran-i-pokrywa-do-ramy) | M3×10 | 2 | od tyłu, na dole pokrywy |
| [5](#krok-5-ekran-i-pokrywa-do-ramy) | M2,5×20 z podkładką | 4 | od tyłu, przez pokrywę i tulejki 04 w ekran |
| [5](#krok-5-ekran-i-pokrywa-do-ramy) | gumowa nóżka M4 | 2 | od tyłu, w okrągłe tuleje pokrywy |
| [6](#krok-6-ekran-na-kieszeń) | M4×16 | 2 | od dołu kieszeni, w szyny pokrywy |
| [7](#krok-7-panel-przycisków) | M4×12 z niskim łbem i nakrętka M4 | 2 + 2 | uchwyt panelu do nośnika 06 |
| [7](#krok-7-panel-przycisków) | wkręt 3×16 | 2 | od spodu ramy, w nośnik 06 |
| [opcja](#opcja-rozpórka-z-częścią-01e) | M4×50, wtopka M4, gumowa nakładka | po 1 | tylko z częścią 01E |

![Mapa](out/sruby/0_mapa.png)

## Krok 1: sklejenie ramy

![Krok 1](out/sruby/1_rama.png)

## Krok 2: wtopki

![Krok 2](out/sruby/2_wtopki.png)

## Krok 3: haki w kieszeni

Ten krok robisz na stole. Zanim włożysz kieszeń do auta, sprawdź, czy haki wychodzą na boki.

![Krok 3](out/sruby/3_lapacze.png)

## Krok 4: kieszeń do deski

Otwory w uszach kieszeni rozwierć na miejscu pod swoje wkręty. Przed krokiem 5 przeciągnij kable przez kieszeń.

![Krok 4](out/sruby/4_kieszen_auto.png)

## Krok 5: ekran i pokrywa do ramy

Najpierw włóż ekran w ramę i podłącz jego kable, potem załóż pokrywę. Śruby M3 wkręć przed M2,5.

Pod łby M2,5 daj podkładki: otwory w pokrywie są podłużne i szerokie na 3,6 mm, a łeb ma ok. 4,7 mm,
więc bez podkładki prawie nie ma się o co oprzeć.

![Krok 5](out/sruby/5_ekran.png)

## Krok 6: ekran na kieszeń

![Krok 6](out/sruby/6_zawieszenie.png)

## Krok 7: panel przycisków

![Krok 7](out/sruby/7_panel.png)

## Opcja: rozpórka z częścią 01E

![Opcja 01E](out/sruby/8_opcja_01E.png)

---

Rysunki powstają z modelu: `python sruby.py`. `tests/test_cad_sruby.py` sprawdza, że każda śruba
mieści się w otworach i sięga swojego gwintu. Długość wkrętów do ramki deski jest tylko poglądowa.
