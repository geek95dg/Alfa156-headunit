# Przymiarka z PLA: próbny komplet obudowy na Ender-3 (poradnik od zera)

Ten poradnik jest do **pierwszego, próbnego wydruku z PLA**: sprawdzasz, czy wszystko
pasuje w aucie (kieszeń, ramka, ekran, panel przycisków), zapisujesz, co trzeba poprawić,
i dopiero potem drukujesz komplet docelowy z PETG
([`DRUK_KROK_PO_KROKU.md`](DRUK_KROK_PO_KROKU.md)).

Poradnik jest **kompletny sam w sobie**: od używanej drukarki i instalacji Cury, przez
druk każdej części, po przymiarkę w aucie. Nie musisz czytać poradnika PETG.

**W skrócie:** 15 plików z [`out/druk_ender3/`](out/druk_ender3/) w 13 wydrukach, filament
**PLA 1,75 mm**, ok. **600 g**. Dwa profile do wyboru (rozdział 6):

- **„PLA szybki”** (warstwa 0,28 mm), polecany na przymiarkę: ok. **34 h** pracy drukarki,
  **prawie każdy wydruk 2–3,5 h**, najdłuższe są połówki ramy, ok. **4 h 25 min** (lewa) i **6 h** (prawa);
- **„PLA przymiarka”** (warstwa 0,2 mm, ładniejsza): ok. **50 h**, najdłuższy wydruk ok. **6 h**.

**Rama (03A/03B) leży na stole tyłem, licem do góry**: ślady stołu (wgniecenia w macie,
nierówności) trafiają na niewidoczny tył, a widoczne lico jest ostatnią, górną warstwą.
Dlatego rama drukuje się z **podporami** (tylko ona; rozdział 6).

> Czasy i gramy pochodzą z próbnego pocięcia tych plików w PrusaSlicerze z ustawieniami
> z rozdziału 6 (przyspieszenia fabryczne Ender-3). Cura pokaże własne liczby, zwykle
> podobne (±20 %). Wierz Curze.

> **Gotowe G-code (bez Cury):** próbki pasowania T1–T4 i test pierwszej warstwy T0 są
> w [`out/gcode_pla_probki/`](out/gcode_pla_probki/): skopiuj na kartę i `Print from TF`.
> Zacznij od `T0_test_pierwszej_warstwy` (8 min).

**Spis:** 1. Zanim zaczniesz · 2. Co kupić · 3. PLA · 4. Filament do drukarki · 5. Cura ·
6. Profil „PLA przymiarka” · 7. Kolejność wydruków · 8. Jeden wydruk krok po kroku ·
9. Przy drukarce · 10. Sklejanie i wtopki · 11. Przymiarka w aucie · 12. Poprawki ·
13. Typowe problemy

---

## 1. Zanim zaczniesz

**Drukarka jest używana?** Najpierw przejdź
[`PRZYGOTOWANIE_UZYWANEGO_ENDER3.md`](PRZYGOTOWANIE_UZYWANEGO_ENDER3.md): przegląd
mechaniki, nowa dysza, **reset ustawień do fabrycznych**, kalibracja podajnika. Zajmie to
1–2 h, a oszczędzi wielu nieudanych wydruków (poprzedni właściciel mógł zmienić ustawienia).

Pięć słów, które musisz znać:

| Słowo | Co to znaczy |
|---|---|
| **STL** | Plik z kształtem części. To dostajesz z projektu (`out/druk_ender3/`). Drukarka go nie rozumie. |
| **Slicer** (Cura) | Program, który „kroi” STL na warstwy po 0,2 mm i zamienia na instrukcje dla drukarki. |
| **G-code** (`.gcode`) | Plik z instrukcjami dla drukarki. Robi go Cura, kopiujesz go na kartę microSD. |
| **Brim** | Cienki „rondel” z 1 warstwy dookoła części na stole. Trzyma część na stole, po druku go odcinasz. |
| **Wypełnienie (infill)** | Ażurowa struktura w środku części. 15 % = w środku 15 % plastiku, reszta to powietrze. |

---

## 2. Co kupić i przygotować

| Co | Ile | Uwagi |
|---|---|---|
| **Filament PLA 1,75 mm** | **1 szpula 1 kg** | Komplet zużyje ok. 600 g, reszta to zapas na poprawki. Dowolny kolor. |
| Karta microSD + czytnik | 1 | Zwykle jest w zestawie z drukarką. |
| Alkohol izopropylowy (IPA) + ręcznik papierowy | — | Odtłuszczanie stołu przed każdym drukiem. |
| Suwmiarka cyfrowa | 1 | Sprawdzanie wymiarów i przymiarka w aucie. |
| Nożyk (skalpel / nóż do tapet) i gratownik | 1 + 1 | Odcinanie brimu i fazowanie krawędzi. |
| Papier ścierny 120 i 240 | kilka arkuszy | Dopasowanie złączy i żeberek. |
| Klej: **cyjanoakryl w żelu** | 1 | Sklejanie części (PLA klei się nim bardzo dobrze). |
| Lutownica z regulacją temperatury | 1 | Do **wtopek** (gwintowanych tulejek wtapianych w plastik). |
| Marker, linijka | — | Kalibracja podajnika (poradnik używanej drukarki). |
| Dysza MK8 0,4 mm | 1–2 | Zapas, w używanej drukarce warto wymienić od razu. |

Śruby, wtopki i resztę drobnicy znajdziesz w [README → „Lista zakupów”](README.md#lista-zakupów-śruby-i-drobnica).

---

## 3. PLA: co trzeba wiedzieć

| | PLA | PETG (docelowo) |
|---|---|---|
| Łatwość druku | **najłatwiejszy**, mało nitek, nie przykleja się za mocno | trudniejszy, ciągnie nitki |
| Dysza / stół | **200–210 °C / 60 °C** | 235–240 °C / 75–80 °C |
| Wentylator | **100 %** (od 3. warstwy) | 40 % |
| Mięknie od | **~55–60 °C** | ~75–80 °C |
| Wymiary | praktycznie takie same jak PETG (oba kurczą się bardzo mało) | |

**Najważniejsze: PLA w aucie tylko na próbę.** W słońcu deska rozdzielcza nagrzewa się
do 70–90 °C, a PLA mięknie już od ~55 °C: rama z ekranem może się wygiąć, a wkładka
„usiąść” w kieszeni. Przymierz, sprawdź, pojeździj chwilę, ale **nie zostawiaj komplet
z PLA w zaparkowanym aucie** w ciepły dzień. Docelowo te same pliki drukujesz z PETG.

PLA jest też **sztywniejszy i bardziej kruchy** niż PETG: przy dokręcaniu łapaczy 02,
rozpórki i wkrętów nie dociągaj „na siłę”, bo plastik pęknie zamiast się ugiąć. Żeberka
zgniatane na wkładce (wcisk 0,2 mm) w PLA dadzą większy opór niż w PETG; jeśli wkładka
nie wchodzi, zeszlifuj je papierem 120 (rozdział 12).


---

## 4. Filament do drukarki (wkładanie i wymiana)

1. `Control → Temperature → Nozzle` → **205 °C**, poczekaj, aż się nagrzeje.
2. Jeśli w środku jest stary filament: ściśnij dźwignię podajnika (przy silniku na ramie,
   po lewej) i wyciągnij go do końca.
3. Nowy filament utnij **na skos** obcinaczkami, wyprostuj ostatnie 10 cm.
4. Ściśnij dźwignię i wpychaj filament przez podajnik i białą rurkę, aż **wypłynie z dyszy**.
   Przepchnij jeszcze kilka centymetrów, aż płynie czysty kolor nowego filamentu.
5. Wypływ usuń pęsetą (dysza jest gorąca!). Koniec szpuli zawsze zaczepiaj w otworze na
   jej brzegu, inaczej filament się rozwinie i splącze.

PLA praktycznie nie chłonie wilgoci w ciągu kilku tygodni; przechowuj go w worku z
saszetką silica gel i wszystko będzie dobrze.

---

## 5. Cura: instalacja i dodanie drukarki (raz)

1. Pobierz **UltiMaker Cura** (najnowsza 5.x) ze strony
   <https://ultimaker.com/software/ultimaker-cura/> i zainstaluj. Jest darmowa; logowanie
   do konta UltiMaker możesz pominąć.
2. **Język:** nazwy ustawień w tym poradniku są po angielsku, dokładnie tak, jak w Curze.
   Jeśli Cura uruchomi się po polsku, przełącz: `Preferencje → Konfiguruj Cura… → Ogólne
   → Język: English` i uruchom Curę ponownie.
3. **Dodaj drukarkę:** `Add printer → Non UltiMaker printer → Add a non-networked printer →
   Creality3D →` swój model (**Creality Ender-3 / Ender-3 v2** albo **Creality Ender-3
   Pro**). Ustawień maszyny (`Machine Settings`) nie zmieniaj.
4. U góry okna wybierz materiał **Generic PLA** i dyszę **0.4mm Nozzle**.

---

## 6. Profil Cury „PLA przymiarka” (ustawiasz raz i zapisujesz)

1. W Curze wybierz drukarkę **Creality Ender-3** i materiał **Generic PLA**.
2. Otwórz panel ustawień druku (prawy górny róg), kliknij **Custom**, obok pola
   wyszukiwania ☰ → **All** (wszystkie ustawienia). Każde pole najszybciej znajdziesz,
   wpisując jego nazwę w wyszukiwarkę (lupa). Zmienione pola Cura oznacza ikonką ↺.
3. Ustaw:

| Ustawienie w Curze | Wartość | Dlaczego |
|---|---|---|
| `Layer Height` | **0.2** mm | Także rama: na przymiarkę nie potrzeba drobnych warstw. |
| `Initial Layer Height` | **0.28** mm | Lepsza przyczepność, wybacza mały błąd poziomowania. |
| `Wall Line Count` | **3** | Ścianki 1,2 mm wystarczą na próbę i skracają druk. Wymiary części się nie zmieniają. |
| `Top Layers` / `Bottom Layers` | **4** / **4** | |
| `Infill Density` | **15 %** (wydruk nr 1: **100 %**) | Łapacze 02 zawsze pełne (ramię pracuje na zginanie). |
| `Infill Pattern` | **Gyroid** | |
| `Printing Temperature` | **205 °C** | PLA: 200–210 °C (patrz etykieta szpuli). |
| `Printing Temperature Initial Layer` | **210 °C** | |
| `Build Plate Temperature` | **60 °C** | |
| `Build Plate Temperature Initial Layer` | **60 °C** | |
| `Print Speed` | **50** mm/s | |
| `Outer Wall Speed` | **40** mm/s | |
| `Initial Layer Speed` | **20** mm/s | |
| `Enable Retraction` | ✔, `Retraction Distance` **5** mm, `Retraction Speed` **45** mm/s | Bowden w Ender-3. Z Hop niepotrzebny (PLA nie ciągnie nitek jak PETG). |
| `Enable Print Cooling` | ✔, `Fan Speed` **100 %** | PLA lubi mocne chłodzenie: ostre krawędzie, ładne nawisy 45°. |
| `Initial Fan Speed` | **0 %**, `Regular Fan Speed at Layer` **3** | |
| `Generate Support` | **✘ wyłączone**, **✔ tylko dla ramy 03A/03B** | Reszta części jest zaprojektowana do druku bez podpór. Ustawienia podpór ramy: tabela niżej. |
| `Enable Bridge Settings` | ✔ | |
| `Build Plate Adhesion Type` | **Brim**, `Brim Width` wg tabeli w rozdziale 7 | |
| `Brim Only on Outside` | ✔ | |
| `Initial Layer Horizontal Expansion` | **−0.15** mm | Kompensacja „stopy słonia”: pióra, wpusty i jaskółcze ogony muszą pasować. |

4. Zapisz: rozwiń listę **Profile** (u góry panelu) → **Create profile from current
   settings/overrides…** → `PLA przymiarka`. Przy kolejnych wydrukach wybierasz ten profil
   i zmieniasz tylko `Brim Width` (i `Infill Density` przy wydruku nr 1).

### 6.1 Profil „PLA szybki” (polecany na przymiarkę: wydruki 2–4 h)

Wczytaj `PLA przymiarka`, zmień poniższe pola i zapisz jako **nowy** profil `PLA szybki`
(`Create profile from current settings/overrides…`). Grubsza warstwa jest bardziej widoczna
na bokach ramy, ale wymiary i pasowania są te same, a na przymiarkę to nie ma znaczenia.

| Ustawienie | „PLA przymiarka” | **„PLA szybki”** |
|---|---|---|
| `Layer Height` | 0.2 mm | **0.28** mm |
| `Top Layers` / `Bottom Layers` | 4 / 4 | **3** / **3** |
| `Infill Density` | 15 % | **10 %** (wydruk nr 1 nadal **100 %**) |
| `Print Speed` | 50 mm/s | **60** mm/s |
| `Outer Wall Speed` | 40 mm/s | **45** mm/s |
| `Printing Temperature` | 205 °C | **210 °C** (szybciej = trochę cieplej) |

Pozostałe pola bez zmian (`Wall Line Count` 3, brim, chłodzenie, retrakcja).

### 6.2 Podpory: tylko rama 03A/03B

Rama leży tyłem na stole, więc kilka miejsc wewnątrz (półka pod szybą, tylna ściana półki
pod panelem, rant okna od środka, wypust jaskółczego ogona) zaczyna się „w powietrzu”.
Pod nimi Cura postawi podpory **od stołu**. Wszystkie są w środku ramy, na niewidocznych
powierzchniach. Przy wydrukach ramy zaznacz w profilu:

| Ustawienie w Curze | Wartość | Dlaczego |
|---|---|---|
| `Generate Support` | **✔** | |
| `Support Structure` | **Normal** | Proste do usunięcia. |
| `Support Placement` | **Touching Buildplate** | Podpory tylko od stołu, nie na samej ramie. |
| `Support Overhang Angle` | **60°** | Skosy 45° (fazki) drukują się bez podpór. |
| `Support Pattern` | **Zig Zag** | Odrywa się jednym pasem. |
| `Support Density` | **15 %** | |
| `Support Z Distance` | **0.2** mm (przy warstwie 0,28: **0.28**) | Szczelina = łatwe odrywanie. |
| `Support Interface` | **✘** | |

W **Preview** podpory są niebieskie. Po wydruku odłam je szczypcami i płaskim śrubokrętem,
resztki zeskrob nożykiem. Zajrzyj do **otworów na wtopki** w tylnej ścianie półki (od strony
pokrywy): jeśli w środku jest słupek podpory, wypchnij go wiertłem Ø3 albo wtopką na gorąco.
Podpory wewnątrz okna (pod rantem) też usuń, żeby szyba z pianką dochodziła do rantu.

Podpory to nie wzmocnienia: muszą zniknąć przed przymiarką.

**Stół (fabryczna mata magnetyczna):** przetrzyj IPA, **bez kleju**. PLA trzyma się maty
dobrze na 60 °C. Jeśli dysza wtopiła się w matę (wgniecenia, zgrubienia), stawiaj części na
**gładkim kawałku maty** (w Curze przesuń model) albo odwróć matę na drugą stronę, jeśli
druga strona też jest do druku; nowa mata kosztuje ok. 30–50 zł. Część zdejmuj po ostygnięciu stołu: zdejmij matę i lekko ją wygnij.
Poziomowanie kartką: rozdział 9.2.

---

## 7. Kolejność wydruków (2–4,5 h w profilu „PLA szybki”, prawa połówka ramy ~6 h)

Pliki z `out/druk_ender3/` są już ułożone i obrócone na stole. **Nie obracaj ich i nie
używaj „Lay flat”** (nośnik 06 i listwa 03C mają leżeć po przekątnej, rama tyłem w dół).

| Nr | Plik z `out/druk_ender3/` | Szt. | `Brim Width` | Podpory | Czas „PLA szybki” | Czas „PLA przymiarka” | PLA (ok.) |
|---|---|---|---|---|---|---|---|
| **1** | `02L_lapacz_lewy`, `02P_lapacz_prawy`, `04_tulejka` (infill **100 %**) | 1 + 1 + **4** | 3 mm | ✘ | ~45 min | ~1 h | ~7 g |
| **2** | `01A_wkladka_czolo` | 1 | 5 mm | ✘ | ~2 h 55 min | ~4 h 30 min | ~48 g |
| **3** | `01B_wkladka_kolnierz` | 1 | 5 mm | ✘ | ~3 h 15 min | ~5 h | ~55 g |
| **4** | `01C_wkladka_tuleja_przod` | 1 | 5 mm | ✘ | ~3 h 25 min | ~5 h 20 min | ~65 g |
| **5** | `01D_wkladka_lapacze` | 1 | 5 mm | ✘ | ~3 h | ~4 h 50 min | ~54 g |
| **6** | `01E_wkladka_tyl` | 1 | 5 mm | ✘ | ~2 h 10 min | ~3 h 15 min | ~40 g |
| | → **sklej wkładkę i przymierz w aucie** (rozdział 10 i 11) | | | | | | |
| **7** | `05A_pokrywa_lewa` | 1 | 4 mm | ✘ | ~2 h 35 min | ~3 h 50 min | ~49 g |
| **8** | `05B_pokrywa_srodek` | 1 | 4 mm | ✘ | ~2 h 40 min | ~3 h 55 min | ~53 g |
| **9** | `05C_pokrywa_prawa` | 1 | 4 mm | ✘ | ~2 h 20 min | ~3 h 30 min | ~43 g |
| **10** | `03A_rama_lewa` (tyłem w dół) | 1 | 10 mm | **✔** (6.2) | ~4 h 25 min | ~5 h 25 min | ~76 g |
| **11** | `03B_rama_prawa` (tyłem w dół) | 1 | 10 mm | **✔** (6.2) | **~6 h** | **~7 h 25 min** | ~107 g |
| **12** | `03C_listwa_gorna` (płasko, po przekątnej) | 1 | 5 mm | ✘ | ~30 min | ~40 min | ~7 g |
| **13** | `06_nosnik_paska` | 1 | 5 mm | ✘ | ~1 h 40 min | ~2 h 40 min | ~29 g |
| | **Razem** | | | | **~36 h** | **~51 h** | **~600 g** |

Czasy z podporami ramy wg 6.2 (PrusaSlicer); Cura pokaże własne liczby. Szybciej niż ~4 h
się nie da bez cięcia ramy na więcej części, a to osłabiłoby cienkie boki ramy, więc
połówki ramy zostają najdłuższymi wydrukami.

Dlaczego wkładka najpierw: od niej zależy, czy cokolwiek pasuje w kieszeni. Jeśli trzeba
coś w niej zmienić, poprawiasz `params.py` **zanim** wydrukujesz pokrywę i ramę (zmiana
w kieszeni potrafi przesunąć też szyny na pokrywie).

Dlaczego tak krótko: wkładka 01 w całości to ~19 h w PLA (~29 h w PETG). Teraz jest pocięta
w poprzek na 5 niskich „plastrów” (21–32 mm wysokości na stole), rama na 2 połówki
i listwę górną 03C, a pokrywa na 3 części. Podglądy: `out/preview/22_wkladka_dzielona.png`, `21_rama_dzielona.png`,
`20_pokrywa_dzielona.png`.

Części wkładki leżą na stole **stroną bliżej czoła w dół**; na górze każdej (oprócz 01E)
wystaje **pióro**: wąski (1,5 mm) pasek ścianki o wysokości 4 mm dookoła tulei. W spodzie
każdej (oprócz 01A) jest pasujący **wpust** ze skosem 45°. To normalne, że pióro wygląda
delikatnie. Nie zrywaj części ze stołu za pióro.

---

## 8. Jeden wydruk w Curze, krok po kroku

1. **Otwórz plik(i):** `File → Open File(s)…` albo przeciągnij STL z folderu
   `out/druk_ender3/` na okno Cury. Przy wydruku nr 1 otwórz trzy pliki naraz.
2. **Nie obracaj i nie kładź części.** Pliki są już ustawione właściwą stroną do stołu.
   Nie używaj `Lay flat` ani `Select face to align to build plate`.
3. **Tulejki 04 ×4:** prawy przycisk na tulejce → `Multiply Selected` → `4`, potem `Ctrl+R`
   (`Arrange All Models`).
4. **Kolor części:** żółta = OK. **Szara w paski** = wystaje poza stół (zła drukarka
   w Curze albo za szeroki brim).
5. Wybierz profil **PLA szybki** (albo **PLA przymiarka**), ustaw `Brim Width` (i przy
   wydruku nr 1 `Infill Density` 100 %) wg tabeli z rozdziału 7. **Rama 03A/03B:** włącz
   podpory wg 6.2.
6. Kliknij **Slice** (prawy dolny róg). Cura pokaże **czas druku i gramy**.
7. Zakładka **Preview**: suwakiem po prawej przejdź przez warstwy. Na pierwszej warstwie
   jest brim dookoła części. Podpory (niebieskie) są **tylko** przy ramie 03A/03B; w innych
   częściach nic nie wisi w powietrzu.
8. **Zapisz na kartę:** `Save to Removable Drive` (albo `Save to Disk` i skopiuj na kartę).
   Nazwa **krótka, bez polskich znaków i spacji**, np. `01C.gcode` (stary wyświetlacz
   Ender-3 nie lubi długich nazw). Bezpiecznie wysuń kartę.

---

## 9. Przy drukarce

### 9.1 Lista kontrolna przed **każdym** wydrukiem

- [ ] Na szpuli jest dość filamentu (każda część to < 70 g; zważ szpulę i odejmij wagę
      pustej szpuli z etykiety, zwykle 150–250 g).
- [ ] Stół przetarty IPA, bez odcisków palców w miejscu druku.
- [ ] Stół wypoziomowany (9.2), **zawsze przed szeroką częścią** (01A–01E, 03A, 03B).
- [ ] Właściwy plik na karcie.
- [ ] Będziesz przy drukarce przez **pierwsze 10–15 minut**.

### 9.2 Poziomowanie stołu kartką papieru

Stół i dysza muszą być **nagrzane**, bo metal się rozszerza:

1. `Control → Temperature`: stół **60 °C**, dysza **150 °C** (ciepła, ale nie cieknie);
   odczekaj 5 minut.
2. `Prepare → Auto Home` (głowica zjedzie do narożnika).
3. `Prepare → Disable Steppers`: teraz głowicę i stół przesuwasz ręką.
4. Przesuń dyszę nad pierwszy narożnik stołu (ok. 3 cm od krawędzi), wsuń pod nią
   **zwykłą kartkę papieru do drukarki**.
5. Kręć pokrętłem pod stołem w tym narożniku, aż kartka **przesuwa się z lekkim oporem**
   (dysza lekko ją drapie, ale kartka się nie zgina).
6. To samo w pozostałych 3 narożnikach, potem **drugie okrążenie** (narożniki wpływają na
   siebie), na koniec sprawdź środek.

### 9.3 Start i pierwsza warstwa (najważniejsze 10 minut)

1. Włóż kartę → `Print from TF` → wybierz plik. Drukarka sama się nagrzeje, zbazuje osie
   i narysuje linię czyszczącą przy lewej krawędzi stołu.
2. **Obserwuj brim i pierwszą warstwę:**

| Jak wygląda pierwsza warstwa | Co znaczy | Co zrobić |
|---|---|---|
| Linie płaskie, lekko spłaszczone, **stykają się ze sobą**, bez szpar | Dobrze | Nic, zostaw drukarkę. |
| Okrągłe „sznurki” obok siebie, szpary, linie odrywają się i ciągną za dyszą | Dysza **za wysoko** | `Stop Print`, stół wyżej (pokrętła), ponów. |
| Linie przezroczyste, cienkie, z grzbietami; dysza szoruje, zbiera plastik w kulki | Dysza **za nisko** | Przerwij, stół niżej, ponów. |
| W jednym rogu dobrze, w drugim źle | Stół krzywo wypoziomowany | Przerwij, poprawiaj ten róg. |

Przerwanie i ponowny start to normalna rzecz. Lepiej stracić 5 minut niż 5 h.

3. Potem zaglądaj co jakiś czas. Na noc zostawiaj drukarkę dopiero wtedy, gdy kilka
   krótszych wydruków udało się bez problemu.

### 9.4 Zdejmowanie wydruku

1. Poczekaj, aż stół **ostygnie** (PLA sam „puszcza” przy stygnięciu).
2. Mata magnetyczna: zdejmij ją i lekko wygnij, część odskoczy. Szyba: szpachelka pod brim,
   płasko i delikatnie.
3. Brim odetnij nożykiem (**zawsze ruchem od siebie**), krawędzie przy stole wyrównaj
   gratownikiem.
4. Otwory wychodzą zwykle o 0,1–0,2 mm za ciasne: rozwierć je **ręcznie** wiertłem (Ø3,4
   dla M3, Ø4,5 dla M4), trzymając wiertło w palcach albo w uchwycie ręcznym.

---

## 10. Sklejanie i wtopki

Klej: **cyjanoakryl w żelu** (np. Loctite Super Glue Gel). Na przymiarkę wystarczy; PLA
z CA trzyma mocno. Najpierw **wszystko na sucho**, dopiero potem klej.

**Wkładka 01A → 01E** (podgląd `22_wkladka_dzielona.png`):
1. Na sucho: nasuń 01B na pióro 01A, 01C na pióro 01B i tak dalej. Pióro ma wejść we wpust
   z lekkim oporem i części mają się stykać **na całym obwodzie bez szczeliny**. Za ciasno:
   przeszlifuj pióro z zewnętrznej strony papierem 240 (najczęściej winna jest „stopa słonia”
   na spodzie wyższej części; zeskrob ją nożykiem z krawędzi wpustu).
2. Sprawdź, że **otwory się pokrywają**: śruba M4 łapacza przechodzi od czoła 01A przez
   01B i 01C do obudowy w 01D; kanały w górnych narożnikach tworzą prosty rowek przez
   wszystkie części.
3. Klej: kropelki co 2–3 cm na czole pióra i na pełnych powierzchniach styku (01A/01B to
   prawie pełny przekrój), złóż, dociśnij na **płaskim stole czołem 01A w dół** i sprawdź
   kątownikiem, że tuleja stoi prosto. Klej po kolei: 01A + 01B, potem + 01C, + 01D, + 01E.
4. Na przymiarkę możesz też skleić tylko kilkoma kroplami: łatwiej potem rozdzielić, jeśli
   jedną część trzeba będzie wydrukować ponownie.

**Pokrywa 05A + 05B + 05C:** na płaskim stole, wpusty „jaskółczy ogon” w płycie dociskaj
**prostopadle do płyty**. Najpierw na sucho (z lekkim oporem), potem CA.

**Rama 03A + 03B + listwa 03C:** złącze połówek (jaskółczy ogon) wsuwa się **pionowo**
(u dołu w półce pod panelem i u góry nad oknem). Na sucho, potem CA i wkręt **3×10 od dołu**
(opcjonalnie 3×4 od góry). **Listwa 03C** to górna półka ramy wystająca do tyłu nad
pokrywę: ma 4 „ogony”, które wsuwasz **z góry** w gniazda w tylnej krawędzi górnej ścianki
obu połówek (listwa spina je też u góry). Wsuń ją na sucho; trzymają ją te same 3 wkręty M3
z góry, którymi ramę przykręcasz do pokrywy. Na przymiarkę nie klej listwy, kropla CA
dopiero w wersji docelowej (jeśli w ogóle).

**Wtopki** (mosiężne tulejki z gwintem; gdzie są i jakie: [README → „Wtopki”](README.md#druk--creality-ender-3-cura-petg)):
1. Przećwicz na odpadzie (nieudany wydruk, gruby brim).
2. Lutownica na **180–200 °C** (PLA topi się niżej niż PETG; za gorąco = wtopka „pływa”
   i wchodzi krzywo), końcówka do wtopek albo stożkowa.
3. Połóż wtopkę na otworze węższym końcem w dół, wsuń w nią końcówkę lutownicy.
4. **Nie pchaj na siłę**: lekki nacisk, wtopka sama się zapada (5–10 s). Lutownica pionowo.
5. Zatrzymaj się, gdy wtopka jest równo z powierzchnią, i od razu dociśnij ją płasko czymś
   zimnym i metalowym (płaska strona klucza) na 5–10 s.
6. Wtopki w szynach 05 wtapiaj **przed** przymiarką szyn w gniazdach 01A.

---

## 11. Przymiarka w aucie: co sprawdzić i zapisać

Weź suwmiarkę i kartkę. Przy każdym punkcie zapisz **co nie pasuje i o ile (mm)**.
W kolumnie po prawej jest parametr z `params.py`, który to zmienia.

**Etap A: sama wkładka 01 (po wydruku nr 6, przed resztą)**

| Sprawdź | Dobrze, gdy… | Parametr |
|---|---|---|
| Wkładka wchodzi w kieszeń | wchodzi z oporem na żeberkach, bez luzu na boki i w pionie | `din_w`, `din_h`, `crush_rib_h`, `side_rib_h` |
| Kanały w górnych narożnikach | języczki ramki z wkrętami przejeżdżają nimi bez zaczepiania | `corner_tab_w`, `corner_tab_h` |
| Kołnierz z uszami | czoło przylega do ramki; otwory pilotowe w uszach są nad otworami wkrętów ramki (± 2 mm da się rozwiercić) | `ear_top_dx`, `ear_top_dz`, `ear_low_xs`, `ear_low_dz`, `ear_top_lug` |
| Łapacze 02 (wkręć śruby M4×65) | ramię wychodzi z tulei na zewnątrz i łapie za krawędź ścianki kieszeni, wkładka się dociąga | `side_edge_y`, `side_edge_t` |
| Rozpórka tylna | nakładka dosięga panelu na dole kieszeni | `panel_y` |
| Czoło wkładki pod daszkiem | czoło nie ociera o daszek ramki zegarów | `brow_protrusion` |

**Etap B: cała Część 2 (rama 03 + pokrywa 05 + nośnik 06, z ekranem i panelem)**

| Sprawdź | Dobrze, gdy… | Parametr |
|---|---|---|
| Szyba ekranu w ramie | wchodzi od tyłu, lekki luz, rant zakrywa czarną ramkę szyby | `glass_w`, `glass_h`, `glass_clr`, `lip_overlap` |
| Słupki ekranu w pokrywie | śruby M2.5 trafiają w fasolki, ekran dociśnięty do pianki | `standoff_*`, `standoff_tip` |
| Panel przycisków | panel z pokrętłem przechodzi przez otwór w ramie, nośnik 06 siedzi na półce | `bar_w`, `bar_h`, `bar_d`, `bracket_*` |
| Wtyk USB-C panelu | wtyk kątowy mieści się w kanale pod panelem | `usb_c_x`, `usb_c_mirror`, `usb_c_tol` |
| Wsuwanie z góry na szyny | Część 2 zjeżdża po szynach **przed daszkiem**, nie ociera, dół ramy siada na dnie kieszeni | `brow_protrusion`, `brow_clr` |
| Odbojniki | gumowe nóżki trafiają w czoło daszka | `bumper_z` |
| Kable | HDMI / USB-C ekranu mieszczą się we wnęce za szybą i przechodzą przez otwory | `cable_*`, `conn_window` |

Zrób zdjęcia miejsc, które nie pasują (z suwmiarką w kadrze, jeśli się da).

---

## 12. Naniesienie poprawek

1. **Drobne rzeczy popraw ręcznie na PLA** i sprawdź dalej: za ciasne otwory rozwierć,
   za ciasne żeberka zeszlifuj, zaczepiające krawędzie zeszlifuj. Zapisz, ile zebrałeś (mm),
   bo to jest poprawka do modelu.
2. **Wymiary zmieniasz w `params.py`** (jedno miejsce, reszta liczy się sama), potem
   `python build.py` (README → „Generowanie plików”). Najprościej: napisz mi listę z
   kartki (co, o ile) albo wrzuć zdjęcia, a ja zmienię parametry, przegeneruję pliki
   i sprawdzę testami, że nic się nie zderza.
3. **Drukuj ponownie tylko to, co się zmieniło.** Zwykle:

| Zmieniasz | Drukujesz ponownie |
|---|---|
| kieszeń, żeberka, kanały języczków (`din_*`, `*_rib_h`, `corner_tab_*`) | całą wkładkę 01A–01E |
| uszy kołnierza (`ear_*`) | 01A i 01B |
| łapacze (`side_edge_*`, `claw_*`) | 01A–01D i łapacze 02 |
| rozpórka (`panel_y`, `brace_*`) | 01E |
| ekran, słupki (`glass_*`, `standoff_*`) | rama 03, pokrywa 05, tulejki 04 |
| panel, USB-C (`bar_*`, `bracket_*`, `usb_c_*`) | rama 03, nośnik 06, pokrywa 05 (wycięcia na kabel) |
| daszek (`brow_*`) | prawie wszystko (zmienia głębokość ramy i położenie szyn) |
| odbojniki (`bumper_z`) | pokrywa 05 |

Pliki STL **nie zmieniają nazw** po przegenerowaniu, więc w Curze po prostu otwierasz
nowy plik o tej samej nazwie. Jeśli PLA pasuje bez poprawek, komplet PETG drukujesz z tych
samych plików wg [`DRUK_KROK_PO_KROKU.md`](DRUK_KROK_PO_KROKU.md).

---

## 13. Typowe problemy z PLA

| Objaw | Przyczyna | Co zrobić |
|---|---|---|
| Rogi odstają od stołu (warping) przy ramie 03 | za zimny stół, przeciąg | stół 65 °C, brim 8 mm, osłoń drukarkę od przeciągu (karton), nie otwieraj okna |
| Pióro na wkładce wyszło postrzępione | za szybko / za gorąco przy cienkiej ściance | `Outer Wall Speed` 30 mm/s, 200 °C |
| Pióro nie wchodzi we wpust | „stopa słonia” na spodzie części | `Initial Layer Horizontal Expansion` −0.2; zeskrob krawędź wpustu nożykiem |
| Nawisy 45° zwisają | za słabe chłodzenie | wentylator 100 %, sprawdź, czy kręci się wentylator części (ten z przodu głowicy) |
| Dysza „zahacza” o wydruk, stuki | PLA podwija krawędzie na nawisach | włącz `Z Hop When Retracted` 0.2 mm |
| Wkręt/wtopka rozsadza część | PLA kruchy | otwór rozwierć o 0,1–0,2 mm, wtopkę wtapiaj wolniej, wkręty dokręcaj z wyczuciem |
| Filament przestaje wychodzić, podajnik klika | zatkana / zużyta dysza, pęknięte ramię podajnika | nowa dysza, sprawdź ramię ([`PRZYGOTOWANIE_UZYWANEGO_ENDER3.md`](PRZYGOTOWANIE_UZYWANEGO_ENDER3.md), rozdz. 2–3) |
| Ścianki za cienkie / szpary między liniami, pasowania luźne | podajnik podaje za mało (zła wartość e-steps) | kalibracja e-steps ([`PRZYGOTOWANIE_UZYWANEGO_ENDER3.md`](PRZYGOTOWANIE_UZYWANEGO_ENDER3.md), rozdz. 5) |
