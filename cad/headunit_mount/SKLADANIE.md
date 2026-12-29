# Składanie wydruków: co odciąć, czego nie ruszać i co z czym połączyć

Dla wydruków PETG z [`out/gcode_petg/`](out/gcode_petg/CZYTAJ.md). Trzy etapy:
[1. usuń brim i podpory](#1-co-usunąć-a-co-zostawić), [2. sklej części](#2-sklejanie-części),
[3. złóż całość](#3-składanie-całości). Okleina z forniru jest osobno: [FORNIR.md](FORNIR.md).

## Które części tworzą którą całość

| Całość | Z czego | Co to jest |
|---|---|---|
| **Kieszeń** (wkładka 1DIN, **01**) | 01A + 01B + 01C + 01D + 01E | Tuleja wsuwana w otwór radia. To 5 plastrów jednego pudełka. |
| **Łapacze** (**02**) | 02L, 02P | Dwa haki, które trzymają kieszeń w desce. Nie sklejasz ich. |
| **Rama** (**03**) | 03A + 03B + 03C | Widoczna obudowa ekranu i przycisków. |
| **Tulejki** (**04**) | 4 sztuki | Dystanse między ekranem a pokrywą. |
| **Pokrywa** (**05**) | 05A + 05B + 05C | Tył ramy z szynami, na których wisi ekran. |
| **Nośnik** (**06**) | 1 sztuka | Listwa, do której przykręcasz uchwyt panelu przycisków. |

![Całość rozsunięta](out/skladanie/4_calosc.png)

---

## 1. Co usunąć, a co zostawić

**Zasada:** odcinasz tylko cienką „skórkę” przy stole (brim), a podpory są **wyłącznie w ramie
03A i 03B**. Wszystko inne jest częścią konstrukcji, nawet jeśli wygląda jak wzmocnienie na czas druku.

| Kolor na obrazkach | Co to | Co zrobić |
|---|---|---|
| 🔴 czerwony | **Brim**: jedna warstwa 0,3 mm dookoła spodu. W pokrywie 05 także **krążki** na rogach (0,5 mm). | Odetnij |
| 🟠 pomarańczowy | **Podpory**: cienkie ścianki i kratki, tylko w 03A i 03B | Wyłam wszystkie |
| 🟢 zielony | Element, który łatwo pomylić z podporą | **Zostaw** |
| ⚪ szary | Reszta części | Zostaw |

Jeśli wydrukowałeś coś ze starszych plików, krążki mogą być też na rogach innych części. Je też odetnij.

**Nie masz pewności?** Brim da się zgiąć palcami jak folię. Jeżeli coś jest grubsze niż 1 mm i nie
jest w ramie 03A/03B, zostaw.

### Czym usuwać brim (i co z miniszlifierką)

1. Odłam brim palcami, ile się da. Resztę odetnij nożykiem przy samej krawędzi, ruchem od siebie.
2. Krawędź wyrównaj gratownikiem, a na końcu papierem 120–180 na klocku.
3. **Miniszlifierki nie polecam.** PETG mięknie od tarcia: zamiast się ścierać, topi się, maże
   i zalepia kamień, a jeden zły ruch zostawia rowek. Jeżeli już, to najniższe obroty, tarcza
   lub walec z papierem, dotknięcia po 1–2 s, okulary i maska. Nie używaj jej przy **piórach**,
   **ogonach** i **szynach**, bo tam liczą się dziesiąte części milimetra.

### Kieszeń 01A–01E

W **01A** wyłam podpory: dwie kratki przy krawędzi z przerwami, po obu stronach słupka na środku.
Gniazda „T” są puste, nic w nich nie wyłamuj. W 01B–01E **nie ma żadnych podpór**. Najważniejsze jest **pióro**: cienka (1,3 mm) ścianka
wysoka na 4 mm, dookoła górnej krawędzi. Wygląda jak resztka po druku, a to ono łączy części.

![01A](out/skladanie/usun_01A.png)
![01B](out/skladanie/usun_01B.png)
![01C](out/skladanie/usun_01C.png)
![01D](out/skladanie/usun_01D.png)
![01E](out/skladanie/usun_01E.png)

- **Żeberka** na zewnątrz są celowo za wysokie: mają się lekko zgnieść w otworze radia. Szlifuj je
  tylko wtedy, gdy kieszeń nie chce wejść w deskę.
- Brim usuń także z wycięć i z wnętrza części. Resztka na spodzie nie pozwoli dosunąć części.

### Łapacze 02L i 02P

Oba wyglądają tak samo i oba czyścisz tak samo.

![02](out/skladanie/usun_02L.png)

### Rama 03A i 03B: tu są podpory

![03A](out/skladanie/usun_03A.png)
![03B](out/skladanie/usun_03B.png)

1. Zacznij od brimu, potem łap podpory szczypcami i odginaj **do środka okna**.
2. **Uwaga na zieloną półkę pod szybą.** Ma tylko 2,5 mm grubości i podpory stoją tuż pod nią.
   Przytrzymaj ją palcem od drugiej strony, gdy je odrywasz.
3. Na ogonie 03A podpora jest pod spodem. Zeskrob ją do gładkiego, inaczej ogon nie wejdzie w 03B.
4. Wyczyść dwa otwory na wtopki z tyłu półki (wiertło Ø3 w palcach) i 4 gniazda na ogony 03C.

Widok z góry na same podpory: [03_podpory_do_wylamania.png](out/gcode_petg/03_podpory_do_wylamania.png).

### Listwa 03C

![03C](out/skladanie/usun_03C.png)

### Tulejki 04

Wewnętrzny otwór ma być drożny dla śruby M2,5.

![04](out/skladanie/usun_04.png)

### Pokrywa 05A–05C

Żebra, szyny i tuleje zostają. Czerwone krążki na rogach odetnij razem z brimem. Wyczyść też
wycięcia na zaczepy, bo brim lubi tam zostać.

![05A](out/skladanie/usun_05A.png)
![05B](out/skladanie/usun_05B.png)
![05C](out/skladanie/usun_05C.png)

### Nośnik 06

![06](out/skladanie/usun_06.png)

---

## 2. Sklejanie części

**Najpierw wszystko złóż na sucho.** Za ciasno: przeszlifuj pióro albo ogon papierem 240, po trochu.
Potem odtłuść IPA i klej epoksydem 5-minutowym (jest czas na poprawki) albo cyjanoakrylem w żelu.
Pełna wytrzymałość jest zwykle po 24 h.

### 2.1 Kieszeń: 01A → 01B → 01C → 01D → 01E

![Kieszeń](out/skladanie/1_wkladka_01A-01E.png)

**Jak poznać część** (wymiar = wysokość na stole, razem z piórem):

| Część | Wysokość | Po czym poznać |
|---|---|---|
| **01A** | 21 mm | Dwa głębokie gniazda w kształcie „T” z przodu |
| **01B** | 21 mm | **Dwa uszy** z otworami wystające z jednego boku |
| **01C** | 32 mm | Pełna ścianka z oknem, 3 żeberka u góry i po 2 na bokach |
| **01D** | 32 mm | Dwie duże obudowy łapaczy w środku |
| **01E** | 22 mm | Brak pióra, w środku klocek z otworem i dwa cienkie żebra |

1. Połóż **01A czołem w dół** (gniazda „T” do stołu, pióro do góry) na płaskim blacie.
2. Nałóż na nią **01B**: pióro 01A wchodzi w rowek na spodzie 01B. Uszy 01B są po tej samej stronie
   co zamknięte dno gniazd „T” w 01A. To **dół** kieszeni.
3. Tak samo dołóż **01C**, **01D** i **01E**. Żeberka na 01C, 01D i 01E mają tworzyć **3 proste
   linie po stronie przeciwnej do uszu** (góra kieszeni).
4. Kontrola przed klejeniem: przez całą długość widać prześwit w obu otworach na śruby łapaczy.
5. Klej po jednym styku. Klej na pióro i na płaskie powierzchnie, dociśnij i sprawdź kątownikiem, czy
   stoi prosto. Zetrzyj klej, który wypłynął na zewnątrz i do otworów.

Masz już 01B–01E, więc możesz je złożyć na sucho i sprawdzić pasowanie, zanim wydrukuje się 01A.
Z klejeniem poczekaj na 01A.

### 2.2 Rama: 03A + 03B, potem 03C

![Rama](out/skladanie/2_rama_03A-03C.png)

1. **03A wsuń w 03B od dołu.** Oba ogony (dolny i górny) wchodzą jednocześnie. Od góry nie wsuwaj:
   dolny ogon zahacza o półkę pod szybą.
2. Złóż na płaskim blacie licem w dół i sprawdź, czy lico jest równe. Klej daj na ogony i na styk.
3. Wkręć wkręt 3×10 od dołu w otwór przy złączu (z góry opcjonalnie 3×4).
4. **03C**: 4 ogony wsuń z góry w gniazda z tyłu górnej ścianki. Jeżeli będziesz oklejać ramę
   fornirem, wklej ją na stałe. Pokrywa 05 i tak wsuwa się od tyłu pod listwę.

### 2.3 Pokrywa: 05A + 05B + 05C

![Pokrywa](out/skladanie/3_pokrywa_05A-05C.png)

1. Połóż części na płaskim blacie, **szynami i żebrami do góry**.
2. 05A ma szynę i zaczepy, 05B ma otwory na środku, 05C ma szynę i duże okna. Gdy patrzysz na
   szyny, 05A leży po **prawej**, a 05C po lewej (od przodu jest odwrotnie).
3. Zaczepy 05A wciśnij z góry w wycięcia 05B, a zaczepy 05B w wycięcia 05C. Dociśnij, żeby spód
   był równy.

### 2.4 Wtopki

Wtop je po sklejeniu, a przed fornirem ([jak to zrobić](DRUK_KROK_PO_KROKU.md#112-wtopki-gwintowane-tulejki)).

| Gdzie | Wtopka | Szt. |
|---|---|---|
| 01E, klocek w środku, od tyłu | M4 | 1 |
| 03, tył dolnej półki | M3 | 2 |
| 05, dolne końce szyn | M4 | 2 |
| 05, tuleje odbojników | M4 | 2 |
| 05, górny pas, od góry | M3 | 3 |

---

## 3. Składanie całości

**Gdzie wchodzi która śruba: rysunki krok po kroku w [SRUBY.md](SRUBY.md).**

To skrót, żeby się nie zgubić. Dokładny opis śrub i ustawień jest w
[README → „Montaż w aucie”](README.md#montaż-w-aucie), a zakupy w
[README → „Lista zakupów”](README.md#lista-zakupów-śruby-i-drobnica).

1. **Kieszeń na stole:** łapacze 02L i 02P od tyłu w obudowy, śruby M4×65 od przodu, na końcu
   nakrętki samokontrujące. Sprawdź, czy przy kręceniu w prawo haki wychodzą na boki.
2. **Kieszeń do auta:** wsuń, przykręć 4 uszy, dokręć łapacze, wykręć rozpórkę do oporu.
   Przeciągnij kable, także kabel USB-C do ładowania panelu.
3. **Ekran do ramy:** pianka na rant ramy 03, szyba od tyłu, podłącz kable ekranu.
4. **Pokrywa 05 na ramę** od tyłu: 3 śruby M3 z góry (po to są otwory na górze ramy,
   [rysunek](out/skladanie/6_otwory_gora.png)) i 2 z tyłu. Potem 4 śruby M2,5 z podkładkami przez pokrywę
   i **tulejki 04** w słupki ekranu.
5. **Zespół ekranu na kieszeń:** szyny 05 z góry w gniazda „T” 01A, od dołu 2 śruby M4×16.
6. **Panel przycisków:** uchwyt przykręć do nośnika 06, nasuń panel z góry, wepnij wtyk USB-C
   i wsuń całość od przodu w ramę. Od spodu 2 wkręty 3×16.

**Rama z fornirem i zaślepką 08:** w kroku 6 wsuń panel bez wtyku, a wtyk wepnij na końcu od dołu
([FORNIR.md](FORNIR.md#zaślepka-08-i-otwór-na-wtyk-od-dołu)).

---

Obrazki powstają z modelu i z plików G-code: `python slicer/co_usunac.py` i `python skladanie.py`.
