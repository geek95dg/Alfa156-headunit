# Druk obudowy na Ender-3 krok po kroku (dla początkujących)

Ten poradnik prowadzi od rozpakowanego filamentu do gotowych części, zakładając, że
**nigdy wcześniej nic nie drukowałeś**. Skrócona wersja ustawień jest w
[README → „Druk — Creality Ender-3, Cura, PETG”](README.md#druk--creality-ender-3-cura-petg);
tutaj jest to samo, tylko z wyjaśnieniem każdego kroku.

**W skrócie:** drukujesz 15 plików z [`out/druk_ender3/`](out/druk_ender3/) w 13 osobnych
wydrukach, z filamentu **PETG 1,75 mm**, ok. **700–780 g**. Pocięte na krótkie wydruki:
wkładka 01 w 5 częściach, pokrywa 05 w 3, rama 03 w 2 połówki + listwa górna. Dwa profile:

- **„PETG obudowa”** (warstwa 0,2 mm): ok. **63 h**, każdy wydruk **≤ ~7 h**,
- **„PETG szybki”** (warstwa 0,28 mm, rozdział 6.1): ok. **42 h**, prawie każdy wydruk
  **3–4½ h**, najdłuższe połówki ramy ok. **5 h 20 min**.

**Rama (03A/03B) leży na stole tyłem, licem do góry**: ślady stołu trafiają na niewidoczny
tył, a widoczne lico jest ostatnią, górną warstwą. Dlatego tylko rama drukuje się
z **podporami** (6.2). Pliki są już obrócone i ułożone do druku, niczego w nich nie zmieniasz.
Do „pocięcia” (slicowania) używasz darmowej **UltiMaker Cura**.

> **Gotowe G-code PETG (bez Cury):** wszystkie części są w [`out/gcode_petg/`](out/gcode_petg/),
> nazwane jak pliki STL. Lista do odhaczania z obrazkami: [`CZYTAJ.md`](out/gcode_petg/CZYTAJ.md).
>
> **Drukarka używana?** Zacznij od [`PRZYGOTOWANIE_UZYWANEGO_ENDER3.md`](PRZYGOTOWANIE_UZYWANEGO_ENDER3.md)
> (przegląd, reset ustawień do fabrycznych, kalibracja podajnika).
>
> **Najpierw próbny komplet z PLA?** Osobny, kompletny poradnik od zera:
> [`DRUK_PLA_PRZYMIARKA.md`](DRUK_PLA_PRZYMIARKA.md) (profil PLA, czasy, co sprawdzić w aucie,
> jak nanieść poprawki). Ten poradnik (PETG) jest do kompletu docelowego.

> Czasy i gramy w tym poradniku pochodzą z próbnego pocięcia tych plików z takimi samymi
> ustawieniami (PrusaSlicer, profil Ender-3). Cura pokaże własne liczby, zwykle podobne
> (±20 %). Wierz Curze.

---

## 1. Słowniczek (5 pojęć, które musisz znać)

| Słowo | Co to znaczy |
|---|---|
| **STL** | Plik z kształtem części (siatka trójkątów). To dostajesz z projektu. Drukarka go nie rozumie. |
| **Slicer** (Cura) | Program, który „kroi” STL na warstwy po 0,2 mm i zamienia na instrukcje dla drukarki. |
| **G-code** (`.gcode`) | Plik z instrukcjami dla drukarki (ruchy, temperatury). Robi go Cura, kopiujesz go na kartę SD. |
| **Brim** | Cienki „rondel” z 1 warstwy dookoła części na stole. Zwiększa przyczepność, po druku go odcinasz. |
| **Wypełnienie (infill)** | Ażurowa struktura w środku części. 30 % = w środku jest 30 % plastiku, reszta to powietrze. |

---

## 2. Co kupić i przygotować

| Co | Ile | Uwagi |
|---|---|---|
| **Filament PETG 1,75 mm** | **2 szpule po 1 kg** | Komplet zużyje ok. 750 g, druga szpula to zapas na nieudane próby. Jeden kolor (np. czarny), jedna marka. |
| Karta microSD + czytnik | 1 | Karta jest zwykle w zestawie z drukarką. |
| Alkohol izopropylowy (IPA) + ręcznik papierowy | — | Odtłuszczanie stołu przed każdym drukiem. |
| Klej w sztyfcie (zwykły, biurowy) | 1 | Tylko jeśli masz **stół ze szkła** (patrz rozdział 7). |
| Suwmiarka cyfrowa | 1 | Sprawdzanie wymiarów, ustawianie odbojników. |
| Nożyk (typu „skalpel”/nóż do tapet) i gratownik (deburring tool) | 1 + 1 | Odcinanie brimu i fazowanie krawędzi. |
| Papier ścierny 240 | kilka arkuszy | Dopasowanie złączy, przygotowanie do klejenia. |
| Lutownica z regulacją temperatury | 1 | Do **wtopek** (gwintowanych tulejek wtapianych w plastik). Najlepiej z końcówką do wtopek. |
| Klej: cyjanoakryl w **żelu** albo epoksyd 5-minutowy | 1 | Sklejanie części wkładki 01A–01E, połówek ramy 03A + 03B i pokrywy 05A–05C. |
| Suszarka do filamentu | opcjonalnie | PETG chłonie wilgoć z powietrza. Bardzo przydatna, patrz rozdział 4. |

Śruby, wtopki i resztę drobnicy znajdziesz w [README → „Lista zakupów”](README.md#lista-zakupów-śruby-i-drobnica).

---

## 3. Jaki masz model Ender-3? (ważne dla 2 ustawień)

| Model | Podawanie filamentu | Retrakcja (rozdział 6) | Poziomowanie stołu |
|---|---|---|---|
| Ender-3, Ender-3 Pro, Ender-3 V2, V2 Neo | **Bowden** (długa rurka od silnika do głowicy) | **5,5 mm**, 30 mm/s | ręczne (kartka papieru) |
| Ender-3 S1 / S1 Pro, V3 SE, V3 KE, V3 | **Direct drive** (silnik na głowicy) | **1 mm**, 35 mm/s | automatyczne czujnikiem (i tak zrób test pierwszej warstwy) |

Jeśli nie wiesz: spójrz, czy filament wchodzi do silnika z boku ramy i dalej idzie długą
białą rurką do głowicy (Bowden), czy wchodzi prosto w głowicę (direct drive). Reszta
poradnika jest taka sama dla wszystkich modeli. Pole robocze stołu we wszystkich to co
najmniej 220 × 220 mm i wszystkie pliki się w nim mieszczą.

**Stary Ender-3 / Pro / V2 (hotend z rurką PTFE do samej dyszy): nie ustawiaj dyszy powyżej
240 °C.** Rurka teflonowa zaczyna się wtedy rozkładać.

---

## 4. Przygotowanie drukarki i filamentu (raz, przed pierwszym drukiem)

### 4.1 Drukarka

1. Postaw drukarkę na **stabilnym, ciężkim stole**, z dala od okna i przeciągów (przeciąg
   na dużej płaskiej części = odklejające się rogi).
2. **Paski** osi X i Y: naciśnięte palcem uginają się lekko i „brzęczą” jak gruba struna.
   Luźny pasek = przesunięte warstwy.
3. **Kółka** wózków (głowicy i stołu): wózek nie może się kiwać, ale kółko da się obrócić
   palcem z lekkim oporem. Reguluje się je mimośrodem (nakrętka z kreską pod kółkiem).
4. **Stół** przetrzyj IPA. Od teraz nie dotykaj go palcami w miejscu druku (tłuszcz ze
   skóry = nic się nie klei).

### 4.2 Filament PETG

- **Wilgoć:** PETG z otwartej szpuli po kilku dniach w pokoju może być wilgotny. Objawy:
  **trzaski i syczenie** przy dyszy, bąbelki, dużo „nitek” (stringing), szorstka, matowa
  powierzchnia. Lekarstwo: **suszenie 65 °C przez 4–6 h** w suszarce do filamentu.
  Przechowuj szpulę w worku strunowym z pochłaniaczem wilgoci (saszetki silica gel).
- **Wkładanie filamentu** (Ender-3 / Pro, wyświetlacz z pokrętłem):
  1. `Control → Temperature → Nozzle` → **235 °C**, poczekaj aż się nagrzeje.
  2. Jeśli w środku jest stary filament: ściśnij dźwignię podajnika (przy silniku na ramie)
     i wyciągnij go.
  3. Nowy filament utnij **na skos** obcinaczkami, wyprostuj ostatnie 10 cm.
  4. Ściśnij dźwignię i wpychaj filament przez podajnik i rurkę, aż **wypłynie z dyszy**.
     Przepchnij jeszcze kilka centymetrów, aż płynie czysty kolor nowego filamentu.
  5. Wypływ usuń pęsetą (dysza jest gorąca!).

  Na V2/S1/V3 menu wygląda trochę inaczej, ale jest to samo: nagrzej dyszę, wymień
  filament (często jest gotowa opcja „Filament change / Load”).

---

## 5. Cura: instalacja i dodanie drukarki (raz)

1. Pobierz **UltiMaker Cura** (najnowsza wersja 5.x) ze strony
   <https://ultimaker.com/software/ultimaker-cura/> i zainstaluj. Program jest darmowy;
   logowania do konta UltiMaker możesz pominąć.
2. **Język:** w tym poradniku nazwy ustawień są po angielsku, dokładnie tak, jak w Curze
   (tak też jest w większości poradników w internecie). Jeśli Cura uruchomi się po polsku,
   przełącz ją na angielski, żeby nazwy się zgadzały: `Preferencje → Konfiguruj Cura… →
   Ogólne → Język: English` (`Preferences → Configure Cura → General → Language`)
   i uruchom Curę ponownie.
3. **Dodaj drukarkę** (przy pierwszym uruchomieniu kreator zrobi to sam):
   `Add printer → Non UltiMaker printer → Add a non-networked printer → Creality3D →`
   wybierz swój model, np. **Creality Ender-3 / Ender-3 v2**, **Creality Ender-3 Pro** albo
   **Creality Ender-3 S1**. Ustawień maszyny (`Machine Settings`) nie zmieniaj.
   Cura pokaże stół nieco większy niż 220 × 220 z dwoma szarymi paskami z przodu i z tyłu
   (miejsce na klipsy szyby) — tak ma być.
4. **Materiał:** w panelu ustawień druku (prawy górny róg) → `Material → Generic → PETG`.

---

## 6. Profil „PETG obudowa” (ustawiasz raz i zapisujesz)

1. Otwórz panel ustawień druku (prawy górny róg) i kliknij **Custom**.
2. Obok pola wyszukiwania kliknij ikonę ☰ → **All** (pokaż wszystkie ustawienia).
3. Ustaw poniższe wartości. Każde ustawienie najszybciej znajdziesz, wpisując jego nazwę w
   **pole wyszukiwania** (lupa). Zmienione pola Cura oznacza ikonką ↺ (cofnij).

| Ustawienie w Curze | Wartość | Dlaczego |
|---|---|---|
| `Layer Height` | **0.2** mm | Standard: dobra jakość przy rozsądnym czasie. |
| `Initial Layer Height` | **0.28** mm | Grubsza pierwsza warstwa lepiej się trzyma i wybacza mały błąd poziomowania. |
| `Wall Line Count` | **6** | Grube ścianki (2,4 mm): wtopki i wkręty siedzą w pełnym materiale. |
| `Top Layers` / `Bottom Layers` | **5** / **5** | Pełne powierzchnie góra i dół. |
| `Infill Density` | **30 %** (wydruk nr 1: **100 %**) | Wystarczająco sztywno; łapacze 02 muszą być pełne. |
| `Infill Pattern` | **Gyroid** | Wytrzymały we wszystkich kierunkach, dysza nie zahacza o wypełnienie. |
| `Printing Temperature` | **240 °C** | PETG: 235–240 °C. Max 240 na starym Ender-3 (rozdział 3). |
| `Printing Temperature Initial Layer` | **240 °C** | |
| `Build Plate Temperature` | **80 °C** | PETG: 75–80 °C. |
| `Build Plate Temperature Initial Layer` | **80 °C** | |
| `Print Speed` | **45** mm/s | Spokojnie, Ender-3 to nie wyścigówka. |
| `Initial Layer Speed` | **20** mm/s | Wolna pierwsza warstwa = dobra przyczepność. |
| `Enable Retraction` | ✔ | Cofanie filamentu przy przejazdach, mniej nitek. |
| `Retraction Distance` | **5.5** mm (direct drive: **1** mm) | Patrz rozdział 3. |
| `Retraction Speed` | **30** mm/s (direct drive: **35**) | |
| `Z Hop When Retracted` | ✔, `Z Hop Height` **0.2** mm | Dysza podnosi się przy przejazdach i nie szoruje po wydruku. |
| `Combing Mode` | **Not in Skin** | Po włączeniu Z Hop profil Creality wyłącza combing; włącz go z powrotem (mniej retrakcji). |
| `Enable Print Cooling` | ✔ | |
| `Fan Speed` | **40 %** | PETG lubi mało chłodzenia; 100 % osłabia sklejenie warstw. |
| `Initial Fan Speed` | **0 %** | Pierwsze warstwy bez wiatraka (lepiej się kleją). |
| `Regular Fan Speed at Layer` | **4** | Od 4. warstwy wiatrak na 40 %. |
| `Generate Support` | **✘ wyłączone**, **✔ tylko rama 03A/03B** (6.2) | Reszta części jest zaprojektowana do druku **bez podpór**. |
| `Enable Bridge Settings` | ✔ | Ładniejsze krótkie „mosty” nad otworami. |
| `Build Plate Adhesion Type` | **Brim** | |
| `Brim Width` | wg tabeli w rozdziale 8 (3–8 mm) | Zmieniasz przy każdym wydruku. |
| `Brim Only on Outside` | ✔ | Brim tylko na zewnątrz, nie w otworach (łatwo go zdjąć). |
| `Initial Layer Horizontal Expansion` | **−0.15** mm | Kompensacja „stopy słonia” (rozlanej pierwszej warstwy), żeby złącza pasowały. |

4. Zapisz profil: rozwiń listę **Profile** (u góry panelu) → **Create profile from current
   settings/overrides…** → nazwa np. `PETG obudowa`. Przy kolejnych wydrukach wybierasz ten
   profil i zmieniasz tylko `Brim Width` (i `Infill Density` przy wydruku nr 1).

**Wkładka 01A–01D: 4 obrysy, 20 %.** Części wkładki są szerokie i pełne, więc z 6 obrysami
i 30 % drukują się do ~8 h. Wkładka w kieszeni pracuje na ściskanie i nie ma wtopek
(oprócz 01E), więc przy wydrukach 2–5 ustaw `Wall Line Count` **4** i `Infill Density`
**20 %**: każda część wychodzi wtedy w ~5½–6½ h. 01E drukuj w zwykłym profilu (wtopka M4
rozpórki siedzi w pełnych 6 obrysach).

### 6.1 Profil „PETG szybki” (wydruki 3–5 h)

Wczytaj `PETG obudowa`, zmień poniższe pola i zapisz jako **nowy** profil `PETG szybki`.
Grubsza warstwa jest trochę bardziej widoczna na bokach, wymiary i pasowania się nie
zmieniają. 4 obrysy (1,6 mm) wystarczają też pod wtopki.

| Ustawienie | „PETG obudowa” | **„PETG szybki”** |
|---|---|---|
| `Layer Height` | 0.2 mm | **0.28** mm |
| `Wall Line Count` | 6 (wkładka 01A–01D: 4) | **4** (wszystkie części) |
| `Top Layers` / `Bottom Layers` | 5 / 5 | **3** / **3** |
| `Infill Density` | 30 % (01A–01D: 20 %) | **15 %** (wydruk nr 1 nadal **100 %**) |
| `Print Speed` | 45 mm/s | **50** mm/s (wypełnienie może iść 60) |
| `Outer Wall Speed` | 45 mm/s | **40** mm/s |

Temperatury, chłodzenie, retrakcja i brim bez zmian.

### 6.2 Podpory: tylko rama 03A/03B

Rama leży tyłem na stole, więc kilka miejsc wewnątrz (półka pod szybą, tylna ściana półki
pod panelem, rant okna od środka, wypust jaskółczego ogona) zaczyna się „w powietrzu”.
Cura postawi pod nimi podpory **od stołu**; wszystkie są w środku ramy, na niewidocznych
powierzchniach. Przy wydrukach ramy ustaw:

| Ustawienie w Curze | Wartość | Dlaczego |
|---|---|---|
| `Generate Support` | **✔** | |
| `Support Structure` | **Normal** | |
| `Support Placement` | **Touching Buildplate** | Podpory tylko od stołu, nie na samej ramie. |
| `Support Overhang Angle` | **60°** | Skosy 45° drukują się bez podpór. |
| `Support Pattern` | **Zig Zag** | Odrywa się jednym pasem. |
| `Support Density` | **15 %** | |
| `Support Z Distance` | **0.24** mm (przy warstwie 0,28: **0.28**) | PETG mocno klei się sam do siebie: większa szczelina = łatwiejsze odrywanie. |
| `Support Interface` | **✘** | |

Ramę drukuj z **4 obrysami** i **20 %** wypełnienia także w profilu „PETG obudowa”
(rama nie przenosi dużych sił, a 6 obrysów + podpory to ~7½ h). Podpory wyglądają jak wzmocnienia,
ale nimi nie są: muszą zniknąć przed przymiarką. Po wydruku odłam je
szczypcami, resztki zeskrob nożykiem; jeśli w **otworach na wtopki** w tylnej ścianie
półki został słupek podpory, wypchnij go wiertłem Ø3. Podpory pod rantem okna usuń
dokładnie (szyba z pianką ma dochodzić do rantu).

---

## 7. Stół: przyczepność PETG

PETG klei się do stołu **mocniej** niż PLA. Na czystej szybie potrafi przy zdejmowaniu
wyrwać kawałek szkła.

| Twój stół | Co robić |
|---|---|
| **Szyba** (gładka lub z powłoką „carborundum”, Ender-3 V2) | IPA, potem **cienka warstwa kleju w sztyfcie** w miejscu druku (klej działa tu jak **separator**, ułatwia zdjęcie). Zdejmuj część dopiero po ostygnięciu stołu. |
| **Mata** (czarna, chropowata; Ender-3 / Pro) | IPA, bez kleju. Mata magnetyczna: po ostygnięciu zdejmij ją i lekko wygnij, część odskoczy. Mata naklejona na stałe: szpachelka pod brim, płasko i delikatnie. |
| **Blacha sprężynowa PEI/PC** (S1, V2 Neo, V3) | IPA, bez kleju na PEI strukturalnym; na gładkim PEI cienka warstwa kleju (separator). Po ostygnięciu wygnij blachę. |

**Fabryczny Ender-3 (pierwsza wersja, bez dopisków) ma matę magnetyczną**, czarną,
chropowatą, którą da się zdjąć i wygiąć. To **nie jest PEI** (PEI to cienka powłoka na
stalowej, sprężystej blasze; w Ender-3 dochodzi dopiero w nowszych modelach).

**Mata z wgnieceniami** (np. dysza wtopiła się przy złym poziomowaniu): przesuń model
w Curze na gładki fragment albo wymień matę (ok. 30–50 zł). Lico ramy i tak drukuje się
na górze, więc nierówności maty trafiają tylko na niewidoczny tył.

---

## 8. Plan wydruków (kolejność ma znaczenie)

Zaczynasz od małych części, żeby nauczyć się drukarki na czymś, co drukuje się godzinę.
Potem wkładka 01 (5 części), bo od niej zależy, czy całość pasuje do kieszeni w aucie
(przymiarka po wydruku nr 6, po sklejeniu). Jeśli najpierw drukowałeś próbny komplet z PLA
([`DRUK_PLA_PRZYMIARKA.md`](DRUK_PLA_PRZYMIARKA.md)), przymiarkę masz już za sobą.

| Nr | Pliki z `out/druk_ender3/` | Szt. | `Brim Width` | Obrysy / infill („PETG obudowa”) | Czas „PETG obudowa” | Czas „PETG szybki” | Filament (ok.) |
|---|---|---|---|---|---|---|---|
| **1** | `02L_lapacz_lewy`, `02P_lapacz_prawy`, `04_tulejka` | 1 + 1 + **4** | 3 mm | 6 / **100 %** | ~1 h | ~50 min | ~7 g |
| **2** | `01A_wkladka_czolo` | 1 | 5 mm | 4 / 20 % | ~5 h 40 min | ~3 h 40 min | ~60 g |
| **3** | `01B_wkladka_kolnierz` | 1 | 5 mm | 4 / 20 % | ~6 h 25 min | ~4 h 10 min | ~68 g |
| **4** | `01C_wkladka_tuleja_przod` | 1 | 5 mm | 4 / 20 % | ~6 h 25 min | ~4 h 20 min | ~75 g |
| **5** | `01D_wkladka_lapacze` | 1 | 5 mm | 4 / 20 % | ~5 h 50 min | ~4 h | ~62 g |
| **6** | `01E_wkladka_tyl` | 1 | 5 mm | 6 / 30 % | ~3 h 50 min | ~2 h 50 min | ~44 g |
| **7** | `05A_pokrywa_lewa` | 1 | 4 mm | 6 / 30 % | ~5 h 30 min | ~3 h 10 min | ~65 g |
| **8** | `05B_pokrywa_srodek` | 1 | 4 mm | 6 / 30 % | ~5 h 40 min | ~3 h 15 min | ~70 g |
| **9** | `05C_pokrywa_prawa` | 1 | 4 mm | 6 / 30 % | ~5 h | ~2 h 50 min | ~57 g |
| **10** | `03A_rama_lewa` (tyłem w dół, **podpory** 6.2) | 1 | 10 mm | 4 / 20 % | ~6 h 20 min | ~4 h 50 min | ~85 g |
| **11** | `03B_rama_prawa` (tyłem w dół, **podpory** 6.2) | 1 | 10 mm | 4 / 20 % | **~8 h 50 min** | **~6 h 40 min** | ~120 g |
| **12** | `03C_listwa_gorna` (płasko, po przekątnej) | 1 | 5 mm | 6 / 30 % | ~40 min | ~30 min | ~8 g |
| **13** | `06_nosnik_paska` | 1 | 5 mm | 6 / 30 % | ~3 h 30 min | ~2 h 15 min | ~44 g |
| | **Razem** | | | | **~64 h** | **~43 h** | **~700–780 g** |

Połówki ramy są najdłuższe; krócej się nie da bez cięcia ramy na więcej części, a to
osłabiłoby jej cienkie boki. Rama jest **na wymiar** (bez zapasu na szlif).

**Zanim wydrukujesz duże części (nr 2–12):** sprawdź listę pomiarów
[README → „Lista pomiarów”](README.md#lista-pomiarów--zmierz-w-paramspy). Jeśli zmieniasz
wartość w `params.py`, trzeba przegenerować pliki (`python build.py`), inaczej wydrukujesz
starą wersję.

---

## 9. Jeden wydruk w Curze, krok po kroku

1. **Otwórz plik(i):** `File → Open File(s)…` albo przeciągnij STL z folderu
   `out/druk_ender3/` na okno Cury. Przy wydruku nr 1 otwórz trzy pliki naraz.
2. **Nie obracaj i nie kładź części.** Pliki są już ustawione właściwą stroną do stołu.
   Nie używaj narzędzi `Lay flat` ani `Select face to align to build plate`. Nośnik 06 ma
   leżeć **po przekątnej** stołu — to celowe, inaczej się nie zmieści.
3. **Tulejki 04 ×4:** kliknij tulejkę prawym przyciskiem → `Multiply Selected` → `4`.
   Potem `Ctrl+R` (`Arrange All Models`) rozłoży wszystko równo na stole.
4. **Sprawdź kolor części:** żółta = OK. **Szara w paski** = część wystaje poza pole druku
   (najczęściej zła drukarka wybrana w Curze albo za szeroki brim).
5. Wybierz profil **PETG obudowa** albo **PETG szybki** (6.1); przy ramie 03A/03B włącz
   podpory (6.2) i 4 obrysy / 20 %. Ustaw
   `Brim Width` (i przy wydruku nr 1 `Infill Density` 100 %) wg tabeli z rozdziału 8.
6. Kliknij **Slice** (prawy dolny róg). Po chwili Cura pokaże **czas druku i gramy
   filamentu**.
7. Zakładka **Preview** (u góry): suwakiem po prawej przejdź przez warstwy. Sprawdź, że:
   - na pierwszej warstwie jest brim dookoła części,
   - podpory (niebieskie) są **tylko** przy ramie 03A/03B,
   - nic nie wisi w powietrzu.
8. **Zapisz G-code na kartę:** włóż kartę microSD do komputera → przycisk
   `Save to Removable Drive` (albo `Save to Disk` i skopiuj plik na kartę). Nazwa pliku:
   **krótka, bez polskich znaków i spacji**, np. `05A.gcode` (stary wyświetlacz Ender-3
   ma problem z długimi nazwami, np. `01C.gcode`). Bezpiecznie wysuń kartę.

---

## 10. Przy drukarce

### 10.0 Lustro 20 × 20 cm na stole

Gotowe pliki z `out/gcode_petg/` są ustawione pod lustro 200 × 200 × 4 mm w **lewym przednim
rogu** stołu. Zwykłe lustro się nadaje. Rób po kolei, na zimnej i **wyłączonej** drukarce:

**A. Ułożenie lustra**

1. Zdejmij matę magnetyczną i zerwij taśmę. Pod lustrem nie może zostać pęcherz ani okruch.
2. Krawędzie lustra są ostre: przetrzyj je drobnym papierem ściernym na mokro. Obejrzyj
   szkło; pękniętego lub wyszczerbionego nie używaj.
3. Połóż lustro **odbijającą, szklaną stroną do góry** (malowany tył na dół), równo z lewą
   i przednią krawędzią stołu.
4. Przyklej krawędzie taśmą **kaptonową** (żółta, odporna na temperaturę). Taśma może wejść na
   lustro najwyżej **3 mm**. Zwykła taśma puści na gorącym stole.
5. Klipsy są dodatkiem: **najwyżej 2, tylko na lewej krawędzi**, między 10 a 14 cm od przodu.
   Mogą zachodzić na lustro do 1 cm. Wybierz płaskie i zdejmij z nich uchwyty.

Przy przedniej krawędzi nie ma miejsca na klipsy: rama 03B i pokrywa 05 zaczynają się 4–5 mm od
niej. Na prawej i tylnej krawędzi klips nie ma czego złapać, bo stół wystaje poza lustro.
Lustro waży ok. 0,4 kg i przy przyspieszeniach z tych plików sama taśma wystarczy.

**B. Podniesienie krańcówki Z**

Krańcówka Z to mały wyłącznik na dole lewego słupka. Mówi drukarce, na jakiej wysokości jest
„zero”. Lustro podnosi powierzchnię o 4 mm, więc krańcówka też musi iść w górę.

1. Kręcąc pokrętłem na lewej śrubie pociągowej, podnieś ręką głowicę o ok. 5 cm.
2. Dokręć 4 pokrętła pod stołem tak, żeby sprężyny były ściśnięte mniej więcej do połowy.
3. Poluzuj (nie wykręcaj) dwie śrubki uchwytu krańcówki i przesuń uchwyt w górę o ok. 4 mm.
   Lekko dokręć.
4. Przesuń ręką głowicę nad lustro i opuszczaj ją powoli śrubą pociągową. Krańcówka ma
   **kliknąć, gdy dysza jest jeszcze ok. 1 mm nad lustrem**.
5. Klika za wcześnie: uchwyt niżej. Dysza dochodzi do szkła bez kliknięcia: uchwyt wyżej.
   Gdy jest dobrze, dokręć śrubki.

W niektórych Enderach uchwyt ma plastikowy ząbek, który nie pozwala go podnieść. Wtedy trzeba
go odciąć obcinaczkami, ale dopiero gdy bez tego naprawdę brakuje wysokości.

Przy pierwszym `Auto Home` trzymaj rękę na wyłączniku. Zanim go wybierzesz, zawsze podnieś
głowicę o 2 cm, żeby nie zahaczyła o klipsy (gotowe pliki robią to same).

**C. Poziomowanie i próba**

1. Wypoziomuj na gorąco (10.2): 4 rogi **lustra**, dwa okrążenia, potem środek.
2. Puść `00_proba_lustra.gcode`. Na ekranie widać numer kroku:

| Krok | Co powinno być widać |
|---|---|
| 1 | Dysza jest nad lewym przednim rogiem lustra. Różnica do 3 mm jest w porządku. |
| 2–5 | Dysza stoi kolejno nad 4 rogami, za każdym razem **nad lustrem**. |
| 6–8 | Dysza zjeżdża na 2 mm w pobliżu klipsów. Nic nie dotyka klipsa: ani dysza, ani wentylator. |

Różnica w kroku 1 większa niż 3 mm: przesuń lustro tak, żeby jego róg był pod dyszą, albo podaj
różnicę w mm, wtedy przesunie się pliki. Wentylator zaczepia o klips: zdejmij klipsy i zostaw
samą taśmę.

**D. Przed każdym drukiem na lustrze**

- Zimne lustro przetrzyj IPA i nałóż **cienką warstwę kleju w sztyfcie**. PETG na gołym szkle
  potrafi wyrwać jego kawałek.
- Nie kładź zimnego lustra na gorący stół i nie chłodź go wodą ani wentylatorem, bo pęknie.
- Część zdejmuj dopiero, gdy lustro jest zimne.

### 10.1 Lista kontrolna przed **każdym** wydrukiem

- [ ] Na szpuli jest dość filamentu (Cura pokazała gramy; zważ szpulę i odejmij wagę pustej
      szpuli, zwykle 150–250 g, często podaną na etykiecie). Na każdą część wkładki i ramy
      wystarczy **≥ 100 g**.
- [ ] Stół przetarty IPA (+ klej, jeśli szyba lub lustro).
- [ ] Lustro: nie rusza się pod palcem, klipsy tylko na lewej krawędzi (10.0).
- [ ] Stół wypoziomowany (10.2) — **zawsze przed szeroką częścią** (01A–01E, 03A, 03B).
- [ ] Właściwy plik na karcie.
- [ ] Będziesz przy drukarce przez **pierwsze 10–15 minut**.

### 10.2 Poziomowanie stołu kartką papieru (Ender-3 / Pro / V2)

Stół i dysza muszą być **nagrzane**, bo metal się rozszerza:

1. Nagrzej stół do **80 °C** (lustro: **85 °C**) i dyszę do **150 °C** (ciepła, ale nie
   cieknie) i odczekaj 5 minut (lustro: 10 minut).
2. `Prepare → Auto Home` (głowica zjedzie do narożnika).
3. `Prepare → Disable Steppers` — teraz głowicę i stół możesz przesuwać ręką.
4. Przesuń dyszę nad pierwszy narożnik stołu albo lustra (ok. 3 cm od krawędzi). Wsuń pod dyszę
   **zwykłą kartkę papieru do drukarki**.
5. Kręć pokrętłem pod stołem w tym narożniku, aż kartka **przesuwa się z lekkim oporem**
   (dysza ją lekko „drapie”, ale kartka się nie zgina i nie blokuje).
6. To samo w pozostałych 3 narożnikach, potem **drugie okrążenie** (narożniki wpływają na
   siebie), na koniec sprawdź środek.
7. Dla PETG ustaw raczej **odrobinę luźniej** niż do PLA (PETG nie lubi zgniatania).

Ender-3 S1 / V3: drukarka mierzy stół sama czujnikiem; ty ustawiasz tylko `Z-Offset`
(odległość dyszy) tą samą metodą z kartką, zgodnie z instrukcją drukarki.

### 10.3 Start i pierwsza warstwa (najważniejsze 10 minut)

1. Włóż kartę → `Print from TF` (V2/S1/V3: `Print`) → wybierz plik.
2. Drukarka sama nagrzeje stół i dyszę, zbazuje osie i narysuje linię czyszczącą przy
   krawędzi (gotowe pliki PETG: przy prawej krawędzi lustra, po 10 min czekania na szkło).
3. **Obserwuj brim i pierwszą warstwę:**

| Jak wygląda pierwsza warstwa | Co znaczy | Co zrobić |
|---|---|---|
| Linie płaskie, lekko spłaszczone, **stykają się ze sobą**, bez szpar | Dobrze | Nic, zostaw drukarkę. |
| Okrągłe „sznurki” leżące obok siebie, szpary, linie się odrywają i ciągną za dyszą | Dysza **za wysoko** | Przerwij (`Stop Print`), stół wyżej (pokrętła), ponów. |
| Linie przezroczyste, cienkie, z grzbietami; dysza szoruje, zbiera plastik w kulki | Dysza **za nisko** | Przerwij, stół niżej, ponów. |
| W jednym rogu dobrze, w drugim źle | Stół krzywo wypoziomowany | Przerwij, poprawiaj ten róg. |

Przerwanie i ponowny start to normalna rzecz, nie porażka. Lepiej stracić 5 minut niż 6 h.

4. Potem zaglądaj co jakiś czas. Długie wydruki (01: ponad doba) zostawiaj na noc dopiero,
   gdy kilka krótszych udało się bez problemu.

### 10.4 Zdejmowanie wydruku

1. Poczekaj, aż stół **ostygnie do temperatury pokojowej** (PETG sam „puszcza” przy
   stygnięciu, szczególnie z klejem).
2. Mata / blacha: zdejmij i wygnij. Szyba: szpachelka pod brim, płasko i delikatnie, bez
   podważania na siłę.
3. Brim odetnij nożykiem (**zawsze ruchem od siebie**), krawędzie przy stole wyrównaj
   gratownikiem.

---

## 11. Po druku: sprawdzenie i obróbka

> Obrazek do każdej części (co odciąć, a co zostawić) i składanie krok po kroku: [`SKLADANIE.md`](SKLADANIE.md).
> Okleina z forniru: [`FORNIR.md`](FORNIR.md).

### 11.1 Szybkie sprawdzenie każdej części

| Wydruk | Co sprawdzić |
|---|---|
| 1 (02, 04) | Nakrętka M4 wchodzi w sześciokątne gniazdo łapacza, śruba M4 przechodzi przez piastę. Tulejki 04 mają ok. **11,85 mm** długości. |
| 2–6 (01A–01E) | Złóż części **na sucho** czołem 01A w dół: pióro każdej części wchodzi we wpust następnej z lekkim oporem, styki bez szczeliny, śruba M4 łapacza przechodzi od czoła do obudowy w 01D. Za ciasno → przeszlifuj pióro z zewnątrz papierem 240 albo zeskrob „stopę słonia” z krawędzi wpustu. Po sklejeniu (11.3) suwmiarką: tuleja ok. **181,0 × 54,0 mm** (na żeberkach 182,0 / 55,2). **Przymierz 01 w kieszeni auta** (bez wtopek i łapaczy). Szynę 05A przymierz w gnieździe w czole 01A dopiero po wtopieniu wtopki w szynę (11.2): ma zjechać z lekkim oporem. |
| 7–9 (05A–05C) | Złóż je **na sucho** (bez kleju) na płaskim stole: wpusty mają wejść z lekkim oporem. Za ciasno → przeszlifuj boki wpustów papierem 240. |
| 10–12 (03A, 03B, 03C) | Usuń podpory (6.2). Złóż połówki na sucho: złącze jaskółczy ogon wsuwa się pionowo. Rama ma ok. **265,9 mm** szerokości i **178,0 mm** wysokości. Wsuń listwę 03C z góry: ogony mają wejść w gniazda obu połówek z lekkim oporem (za ciasno → przeszlifuj boki ogonów papierem 240). |
| 12 (06) | Prosty (nie wygięty w łuk), otwory na wkręty od spodu są drożne. |

**Otwory za ciasne?** To normalne w druku 3D (otwory wychodzą zwykle o 0,1–0,2 mm mniejsze).
Rozwierć je **ręcznie** wiertłem odpowiedniej średnicy (np. Ø3,4 dla śrub M3, Ø4,5 dla M4),
trzymając wiertło w palcach albo w uchwycie ręcznym, nie wkrętarką na pełnych obrotach.

### 11.2 Wtopki (gwintowane tulejki)

Wtopka to mosiężna tulejka z gwintem, którą wtapiasz lutownicą w otwór w plastiku.
Daje mocny gwint metalowy w części z PETG. Gdzie są wtopki i jakie:
[README → „Wtopki”](README.md#druk--creality-ender-3-cura-petg) (tabela pod ustawieniami druku).

1. **Przećwicz** na odpadzie (np. nieudanym wydruku albo grubym brimie).
2. Lutownica na **220–230 °C**, końcówka do wtopek albo stożkowa.
3. Połóż wtopkę na otworze (węższym końcem w dół), wsuń końcówkę lutownicy w wtopkę.
4. **Nie pchaj na siłę.** Lekki nacisk, wtopka sama zapada się w miarę topnienia plastiku
   (5–10 s). Trzymaj lutownicę **pionowo**.
5. Zatrzymaj się, gdy wtopka jest równo z powierzchnią. Od razu dociśnij ją płasko czymś
   zimnym i metalowym (np. płaską stroną klucza) na 5–10 s, żeby stygła prosto.
6. Wtopki w szynach 05 wtapiaj **przed** przymiarką szyn w gniazdach 01 (wtopka może lekko
   wypchnąć ściankę szyny).

### 11.3 Sklejanie części

1. Powierzchnie złącza przeszlifuj papierem 240 i odtłuść IPA.
2. Klej: **cyjanoakryl w żelu** (szybki) albo **epoksyd 5-min** (więcej czasu na ułożenie).
3. Złóż **na płaskim stole** (np. na szybie), dociśnij, sprawdź, że płyta/rama leży płasko.
4. Odczekaj według instrukcji kleju (pełna wytrzymałość zwykle po 24 h).
5. Rama 03A + 03B: dodatkowo wkręt 3×10 od dołu (i opcjonalnie 3×4 od góry). **Listwa 03C**
   (górna półka nad pokrywą): jej 4 „ogony” wsuń **z góry** w gniazda w tylnej krawędzi
   górnej ścianki obu połówek. Trzymają ją 3 wkręty M3 z góry (te same, którymi rama
   jest przykręcona do pokrywy); kropla CA na ogonach opcjonalnie.
6. Wkładka 01A–01E: klej po kolei (01A + 01B, potem + 01C, + 01D, + 01E), **czołem 01A w
   dół** na płaskim stole; po każdej części sprawdź kątownikiem, że tuleja stoi prosto.
   Klej na czoło pióra i na pełne powierzchnie styku (01A/01B to prawie pełny przekrój).
7. Pokrywa 05A + 05B + 05C: wpusty dociskaj prostopadle do płyty, wszystko na raz albo po
   kolei od lewej.

### 11.4 Wykończenie ramy (opcjonalnie)

Rama nie wymaga obróbki: lico drukuje się na górze (bez śladów stołu), boki mają zwykłe
prążki warstw. Szczelinę złącza 03A/03B na licu możesz zostawić albo wypełnić szpachlówką
i pomalować całą ramę (podkład do tworzyw + czarny mat w sprayu, otwory i pasowania
zamaskuj taśmą). Jeśli kiedyś zechcesz ramę szlifować do gładkości, wygeneruj ją z zapasem
0,4 mm na bokach i u góry: `python build.py --set sand_allow=0.4`.

Dalej: montaż wg [README → „Montaż w aucie”](README.md#montaż-w-aucie).

---

## 12. Najczęstsze problemy

| Problem | Najczęstsza przyczyna | Co zrobić |
|---|---|---|
| Nic nie trzyma się stołu | Dysza za wysoko, tłusty stół, zimny stół | Poziomowanie (10.2), IPA, stół 80 °C (lustro 85 °C), klej na szybie |
| Rogi dużych części się podnoszą (warping) | Przeciąg, za mały brim, za mocny nawiew | Podpory tego nie naprawią. Gotowe G-code mają krążki na rogach pokrywy, szeroki brim i nawiew 20 %. Matę przetrzyj IPA, drukarkę osłoń od przeciągów (karton/pudło), wentylator 0 % na pierwszych warstwach (jest w profilu) |
| Dużo „nitek” między częściami | Mokry filament, za gorąco | Wysusz filament, spróbuj 235 °C, retrakcja +0,5 mm |
| Trzaski, bąbelki, szorstka powierzchnia | **Mokry filament** | Suszenie 65 °C, 4–6 h |
| Warstwy pękają / łatwo się rozdzielają | Za zimno, za mocne chłodzenie | 240 °C, wentylator 30 % |
| Warstwy przesunięte w bok („schodek”) | Luźny pasek, dysza zahaczyła o wydruk | Napnij paski (4.1), sprawdź Z Hop |
| Dziury w ściankach, cienkie linie (niedoekstruzja) | Zapchana dysza, ślizgający się podajnik, mokry filament | Wyczyść dyszę; obejrzyj ramię podajnika (w starszych Ender-3 plastikowe ramię często pęka — wymiana na metalowe jest tania i prosta) |
| Rozlana pierwsza warstwa („stopa słonia”), złącza za ciasne | Dysza za nisko | Poziomowanie luźniej; po druku zfazuj krawędź gratownikiem |
| Podpory ramy nie chcą się oderwać | PETG skleja się z podporą | `Support Z Distance` większy (0.28–0.32), podpory odginaj szczypcami w poprzek |
| PETG wyrwał kawałek szyby | Brak kleju-separatora | Klej w sztyfcie przed każdym drukiem, zdejmuj po ostygnięciu |
| Drukarka zatrzymuje się w połowie | Karta SD, długa nazwa pliku | Krótka nazwa (`05A.gcode`), inna karta |

Jeśli coś wygląda dziwnie, zrób zdjęcie wydruku (z bliska, w dobrym świetle) — po zdjęciu
łatwo rozpoznać przyczynę.

---

## 13. Bezpieczeństwo

- Dysza ma 240 °C, stół 80 °C. Nie dotykaj w czasie druku i tuż po nim.
- Drukarka na niepalnym podłożu, w przewietrzanym pomieszczeniu, z dala od firanek.
- Czujnik dymu w pomieszczeniu z drukarką to dobry pomysł, szczególnie przy wydrukach
  nocnych.
- Pierwsze wydruki obserwuj. Nocne i całodzienne zostawiaj dopiero, gdy drukarka kilka
  razy wydrukowała bez problemu.
