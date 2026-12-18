# Druk obudowy na Ender-3 krok po kroku (dla początkujących)

Ten poradnik prowadzi od rozpakowanego filamentu do gotowych części, zakładając, że
**nigdy wcześniej nic nie drukowałeś**. Skrócona wersja ustawień jest w
[README → „Druk — Creality Ender-3, Cura, PETG”](README.md#druk--creality-ender-3-cura-petg);
tutaj jest to samo, tylko z wyjaśnieniem każdego kroku.

**W skrócie:** drukujesz 14 plików z [`out/druk_ender3/`](out/druk_ender3/) w 12 osobnych
wydrukach, z filamentu **PETG 1,75 mm**. Komplet to ok. **800 g** filamentu i ok. **73 godzin**
pracy drukarki, ale pocięty na krótkie wydruki: wkładka 01 w 5 częściach, pokrywa 05 w 3,
rama 03 w 2. Wkładka i pokrywa drukują się **po maks. ~6½ h**, połówki ramy w profilu
gładkim po ~12 h (z warstwą 0,2 mm ~7 h, patrz 6.1). Pliki są już obrócone i ułożone
do druku, niczego w nich nie zmieniasz. Do „pocięcia” (slicowania) używasz darmowej
**UltiMaker Cura**.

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
| `Generate Support` | **✘ wyłączone** | Części są zaprojektowane do druku **bez podpór**. |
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

### 6.1 Profil „PETG rama gładka” (tylko wydruki 10 i 11: rama 03A / 03B)

Rama 03 to jedyna część widoczna w aucie. Drukuje się **licem do stołu**, więc lico
(przód) nie ma warstw: wychodzi z fakturą stołu (rozdział 7). Warstwy są widoczne tylko na
**bokach, górze i dole ramy** (krawędzie zewnętrzne). Ten profil robi je możliwie drobne,
a resztę załatwia szlif (rozdział 11.4).

1. Wybierz profil **PETG obudowa**, zmień poniższe pola i zapisz jako nowy profil
   `PETG rama gładka` (tak samo jak w kroku 4 wyżej).

| Ustawienie w Curze | Wartość | Dlaczego |
|---|---|---|
| `Layer Height` | **0.12** mm | Drobniejsze warstwy = płytsze prążki, mniej szlifowania. 0,12 to wielokrotność 0,04 mm (pełny krok silnika osi Z w Ender-3), więc warstwy są równe. Druk trwa ok. 1,6× dłużej: **~12 h na połówkę**. Jeśli wydruk ma się zamknąć w ~7 h: **0.2** mm + `Wall Line Count` **4** (więcej szlifowania prążków; 0.16 mm to ~8½ h). |
| `Initial Layer Height` | **0.28** mm | Bez zmian (pierwsza warstwa = lico na stole). |
| `Outer Wall Speed` | **25** mm/s | Wolna ściana zewnętrzna = równiejsza, bez falowania. |
| `Z Seam Alignment` | **User Specified** | Szew (miejsce, gdzie każda warstwa zaczyna obrys, widoczny jako rząd kropek) w jednym, wybranym miejscu… |
| `Z Seam Position` | **Back** | …z tyłu stołu. W plikach 03A/03B z tyłu stołu leży **dół ramy** (krawędź z otworem pod wkręt nośnika), niewidoczny z fotela. |
| `Enable Ironing` | **✘ wyłączone** | Prasowanie wygładza tylko górne powierzchnie wydruku, a górą przy druku jest **tył ramy** (schowany w desce). Nic by nie dało, a wydłuża druk. |

2. Po `Slice` w **Preview** sprawdź szew: przełącz `Color scheme` na `Line Type` i obejrzyj
   ramę od tyłu stołu — rząd kropek/zgrubień ma być na krawędzi dolnej ramy (tej z otworem),
   nie na boku ani na górze.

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

**Jak wyjdzie lico ramy na tej macie:** bez warstw, ale z drobną, równą, matową fakturą
(odbicie powierzchni maty). Wygląda jak fabryczny plastik z fakturą i jest równe na całym
licu. Nie da się z tej maty dostać lustrzanej gładkości.

**Opcja: szyba na gładkie, błyszczące lico.** Szyba hartowana do Ender-3 (235 × 235 mm,
kilkadziesiąt zł) kładzie się na macie albo zamiast niej i trzyma 4 biurowymi klipsami
do papieru (z przodu i z tyłu stołu, poza polem druku). Lico wyjdzie wtedy gładkie jak
szkło. Uwagi:
- szyba ma ok. 4 mm: po założeniu **wypoziomuj stół od nowa** (10.2); jeśli pokrętła
  nie dają rady, podnieś krańcówkę osi Z o grubość szyby,
- PETG na szybie: **zawsze klej w sztyfcie jako separator** (tabela wyżej), zdejmuj po
  ostygnięciu,
- **nie musisz jej kupować**, jeśli ramę będziesz malować (11.4): złącze połówek 03A/03B
  wypada na licu i i tak trzeba je zaszpachlować, więc lico dostaje podkład i farbę,
  które przykryją fakturę maty.

---

## 8. Plan wydruków (kolejność ma znaczenie)

Zaczynasz od małych części, żeby nauczyć się drukarki na czymś, co drukuje się godzinę.
Potem wkładka 01 (5 części), bo od niej zależy, czy całość pasuje do kieszeni w aucie
(przymiarka po wydruku nr 6, po sklejeniu). Jeśli najpierw drukowałeś próbny komplet z PLA
([`DRUK_PLA_PRZYMIARKA.md`](DRUK_PLA_PRZYMIARKA.md)), przymiarkę masz już za sobą.

| Nr | Pliki z `out/druk_ender3/` | Szt. | `Brim Width` | `Infill Density` | Czas (ok.) | Filament (ok.) |
|---|---|---|---|---|---|---|
| **1** | `02L_lapacz_lewy`, `02P_lapacz_prawy`, `04_tulejka` | 1 + 1 + **4** | 3 mm | **100 %** | ~1 h | ~7 g |
| **2** | `01A_wkladka_czolo` (4 obrysy) | 1 | 5 mm | 20 % | ~5 h 40 min | ~63 g |
| **3** | `01B_wkladka_kolnierz` (4 obrysy) | 1 | 5 mm | 20 % | ~6 h 20 min | ~70 g |
| **4** | `01C_wkladka_tuleja_przod` (4 obrysy) | 1 | 5 mm | 20 % | ~6 h 25 min | ~77 g |
| **5** | `01D_wkladka_lapacze` (4 obrysy) | 1 | 5 mm | 20 % | ~5 h 50 min | ~64 g |
| **6** | `01E_wkladka_tyl` | 1 | 5 mm | 30 % | ~4 h | ~46 g |
| **7** | `05A_pokrywa_lewa` | 1 | 4 mm | 30 % | ~5 h 30 min | ~68 g |
| **8** | `05B_pokrywa_srodek` | 1 | 4 mm | 30 % | ~5 h 40 min | ~73 g |
| **9** | `05C_pokrywa_prawa` | 1 | 4 mm | 30 % | ~5 h | ~60 g |
| **10** | `03B_rama_prawa` (profil **PETG rama gładka**, 6.1) | 1 | 8 mm | 30 % | ~12 h 40 min | ~94 g |
| **11** | `03A_rama_lewa` (profil **PETG rama gładka**, 6.1) | 1 | 8 mm | 30 % | ~11 h 50 min | ~88 g |
| **12** | `06_nosnik_paska` | 1 | 5 mm | 30 % | ~3 h 30 min | ~44 g |
| | **Razem** | | | | **~73 h** | **~800 g** |

Czasy ramy (10 i 11) są dla warstwy 0,12 mm z profilu 6.1. Z warstwą 0,2 mm i 4 obrysami
każda połówka to ~7 h (więcej szlifowania). Rama ma w plikach **0,4 mm zapasu na szlif** na
bokach i u góry (rozdział 11.4); jeśli nie zamierzasz szlifować, nic się nie stanie, rama
będzie po prostu o 0,8 mm szersza i 0,4 mm wyższa.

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
5. Wybierz profil **PETG obudowa** (przy ramie 03A/03B: **PETG rama gładka**, 6.1), ustaw
   `Brim Width` (i przy wydruku nr 1 `Infill Density` 100 %) wg tabeli z rozdziału 8.
6. Kliknij **Slice** (prawy dolny róg). Po chwili Cura pokaże **czas druku i gramy
   filamentu**.
7. Zakładka **Preview** (u góry): suwakiem po prawej przejdź przez warstwy. Sprawdź, że:
   - na pierwszej warstwie jest brim dookoła części,
   - nie ma podpór (niebieskich struktur),
   - nic nie wisi w powietrzu.
8. **Zapisz G-code na kartę:** włóż kartę microSD do komputera → przycisk
   `Save to Removable Drive` (albo `Save to Disk` i skopiuj plik na kartę). Nazwa pliku:
   **krótka, bez polskich znaków i spacji**, np. `05A.gcode` (stary wyświetlacz Ender-3
   ma problem z długimi nazwami, np. `01C.gcode`). Bezpiecznie wysuń kartę.

---

## 10. Przy drukarce

### 10.1 Lista kontrolna przed **każdym** wydrukiem

- [ ] Na szpuli jest dość filamentu (Cura pokazała gramy; zważ szpulę i odejmij wagę pustej
      szpuli, zwykle 150–250 g, często podaną na etykiecie). Na każdą część wkładki i ramy
      wystarczy **≥ 100 g**.
- [ ] Stół przetarty IPA (+ klej, jeśli szyba).
- [ ] Stół wypoziomowany (10.2) — **zawsze przed szeroką częścią** (01A–01E, 03A, 03B).
- [ ] Właściwy plik na karcie.
- [ ] Będziesz przy drukarce przez **pierwsze 10–15 minut**.

### 10.2 Poziomowanie stołu kartką papieru (Ender-3 / Pro / V2)

Stół i dysza muszą być **nagrzane**, bo metal się rozszerza:

1. Nagrzej stół do **80 °C** i dyszę do **150 °C** (ciepła, ale nie cieknie) i odczekaj
   5 minut.
2. `Prepare → Auto Home` (głowica zjedzie do narożnika).
3. `Prepare → Disable Steppers` — teraz głowicę i stół możesz przesuwać ręką.
4. Przesuń dyszę nad pierwszy narożnik stołu (ok. 3 cm od krawędzi). Wsuń pod dyszę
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
   lewej krawędzi stołu.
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

### 11.1 Szybkie sprawdzenie każdej części

| Wydruk | Co sprawdzić |
|---|---|
| 1 (02, 04) | Nakrętka M4 wchodzi w sześciokątne gniazdo łapacza, śruba M4 przechodzi przez piastę. Tulejki 04 mają ok. **11,85 mm** długości. |
| 2–6 (01A–01E) | Złóż części **na sucho** czołem 01A w dół: pióro każdej części wchodzi we wpust następnej z lekkim oporem, styki bez szczeliny, śruba M4 łapacza przechodzi od czoła do obudowy w 01D. Za ciasno → przeszlifuj pióro z zewnątrz papierem 240 albo zeskrob „stopę słonia” z krawędzi wpustu. Po sklejeniu (11.3) suwmiarką: tuleja ok. **181,0 × 54,0 mm** (na żeberkach 182,0 / 55,2). **Przymierz 01 w kieszeni auta** (bez wtopek i łapaczy). Szynę 05A przymierz w gnieździe w czole 01A dopiero po wtopieniu wtopki w szynę (11.2): ma zjechać z lekkim oporem. |
| 7–9 (05A–05C) | Złóż je **na sucho** (bez kleju) na płaskim stole: wpusty mają wejść z lekkim oporem. Za ciasno → przeszlifuj boki wpustów papierem 240. |
| 10 + 11 (03A, 03B) | Złóż połówki na sucho: złącze jaskółczy ogon wsuwa się pionowo. Łącznie rama ma ok. **266,7 mm** szerokości i **174,4 mm** wysokości (z zapasem 0,4 mm na szlif; po szlifie ok. 265,9 × 174,0). |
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
5. Rama 03A + 03B: dodatkowo wkręt 3×10 od dołu (i opcjonalnie 3×4 od góry).
6. Wkładka 01A–01E: klej po kolei (01A + 01B, potem + 01C, + 01D, + 01E), **czołem 01A w
   dół** na płaskim stole; po każdej części sprawdź kątownikiem, że tuleja stoi prosto.
   Klej na czoło pióra i na pełne powierzchnie styku (01A/01B to prawie pełny przekrój).
7. Pokrywa 05A + 05B + 05C: wpusty dociskaj prostopadle do płyty, wszystko na raz albo po
   kolei od lewej.

### 11.4 Gładkie krawędzie ramy: szlif, podkład, malowanie

Na samym druku warstwy na bokach ramy zawsze będzie trochę czuć pod palcem, nawet przy
0,12 mm. Żeby były niewyczuwalne, trzeba je zeszlifować i przykryć podkładem. Dlatego
pliki 03A/03B mają **0,4 mm zapasu** na zewnętrznych krawędziach (boki i góra ramy; lico
leży na stole i nie ma warstw, dół ramy jest niewidoczny). Okno ekranu, otwór panelu,
pokrętło, otwory i pasowania mają wymiar nominalny, ich **nie szlifujesz**.

**Ważne o PETG:** szlifuje się trudniej niż PLA, bo się **mechaci** (zostają włoski)
i **bieleje** w miejscu szlifu, szczególnie czarny. Dlatego: szlifuj **na mokro**, lekkim
dociskiem, i planuj **malowanie** na końcu. Szlif bez malowania da jaśniejsze, matowe
przetarcia.

**Kup (market budowlany albo sklep z lakierami samochodowymi):**

| Co | Po co |
|---|---|
| Papier wodny **180, 240, 400, 800** | Szlif na mokro (od grubego do drobnego). |
| Twardy klocek do szlifowania (albo kawałek płaskiej deseczki) | Krawędź zostaje prosta, nie robią się „fale”. |
| Szpachlówka wykończeniowa (akrylowa w tubce albo samochodowa 2K) | Szczelina złącza 03A/03B na licu i bokach. |
| Podkład do tworzyw sztucznych (spray, „promotor przyczepności”) | Farba trzyma się PETG. |
| **Podkład wypełniający** (spray, akrylowy, „filler”) | Wypełnia resztki prążków i rysy po papierze. |
| Farba w sprayu: **czarny mat albo satyna** (akrylowa, do plastików/wnętrz auta) | Kolor końcowy; opcjonalnie lakier bezbarwny mat. |
| Taśma malarska | Maskowanie otworów. |

**Kolejno:**

1. **Najpierw sklej połówki** (11.3) i odczekaj 24 h. Szlifujesz i malujesz ramę już
   w całości.
2. **Złącze 03A/03B:** szczelinę na licu i bokach wypełnij szpachlówką (z lekkim
   nadmiarem), wysusz wg opakowania, zeszlifuj na płasko papierem 240 na klocku.
3. **Boki i góra (zapas 0,4 mm):** papier **180** na klocku, na mokro (miska wody, papier
   często płucz), ruchem wzdłuż krawędzi. Szlifuj, aż **znikną prążki warstw**. Kontroluj
   suwmiarką: nie schodź poniżej ok. **265,9 mm** szerokości i **174,0 mm** wysokości (to
   wymiar nominalny; zapas jest właśnie na to). Potem **240**, potem **400**, zawsze na mokro.
4. **Fazka lica** (skośna krawędź dookoła przodu): ręcznie papierem 240 → 400, bez klocka,
   tylko wygładzić, żeby nie zmienić jej kształtu.
5. **Lico:** tylko zmatowić papierem **400** na mokro (faktura maty zostaje, podkład ją
   przykryje). Na licu z szyby: też tylko zmatowić, inaczej farba odpadnie.
6. **Włoski (mechacenie):** zbierz je papierem 400 na mokro, przy lekkim docisku;
   pojedyncze odstające włókna obetnij ostrym nożykiem. Opłucz, wysusz, odtłuść **IPA**.
7. **Maskowanie** taśmą malarską: boki otworu na panel przycisków (luz tylko 0,3 mm,
   farba mogłaby go zablokować), wycięcie pokrętła, gniazda USB-C, rowek i wpusty pod
   pokrywę, całe wnętrze ramy od tyłu. Malujesz tylko **lico, boki, górę i dół**.
8. **Podkład do tworzyw:** 1 cienka warstwa, wg puszki (zwykle 10–15 min schnięcia).
9. **Podkład wypełniający:** 2–3 cienkie warstwy co ok. 10 min, z odległości ok. 25 cm.
   Po wyschnięciu (wg puszki, zwykle kilka godzin) szlif na mokro **400**. Jeśli widać
   jeszcze prążek albo rysę: punktowo podkład i znów 400. Na koniec całość **800** na mokro.
   **Nie przeszlifuj się do plastiku** na krawędziach; jeśli się stanie, punktowo podkład.
10. **Farba:** 2–3 cienkie warstwy co 10 min (grube warstwy spływają i robią zacieki),
    w ciepłym pomieszczeniu bez kurzu. Opcjonalnie lakier bezbarwny mat po ok. 1 h.
11. Zdejmij taśmę, gdy farba jest jeszcze lekko świeża (równa krawędź). Odczekaj **24 h**
    przed montażem ekranu, a ok. **tydzień**, zanim farba osiągnie pełną twardość (nie
    zarysuj jej przy montażu w aucie).

**Jeśli wolisz bez szlifu:** rama działa bez zmian, zapas 0,4 mm niczemu nie przeszkadza
(dookoła ramy nic nie pasuje „na styk”). Plik bez zapasu: w katalogu `cad/headunit_mount`
uruchom `python build.py --set sand_allow=0` i drukuj nowe `out/druk_ender3/03A…`/`03B…`.

Dalej: montaż wg [README → „Montaż w aucie”](README.md#montaż-w-aucie).

---

## 12. Najczęstsze problemy

| Problem | Najczęstsza przyczyna | Co zrobić |
|---|---|---|
| Nic nie trzyma się stołu | Dysza za wysoko, tłusty stół, zimny stół | Poziomowanie (10.2), IPA, stół 80 °C, klej na szybie |
| Rogi dużych części się podnoszą (warping) | Przeciąg, za mały brim | Brim 8 mm, drukarkę osłoń od przeciągów (karton/pudło), wentylator 0 % na pierwszych warstwach (jest w profilu) |
| Dużo „nitek” między częściami | Mokry filament, za gorąco | Wysusz filament, spróbuj 235 °C, retrakcja +0,5 mm |
| Trzaski, bąbelki, szorstka powierzchnia | **Mokry filament** | Suszenie 65 °C, 4–6 h |
| Warstwy pękają / łatwo się rozdzielają | Za zimno, za mocne chłodzenie | 240 °C, wentylator 30 % |
| Warstwy przesunięte w bok („schodek”) | Luźny pasek, dysza zahaczyła o wydruk | Napnij paski (4.1), sprawdź Z Hop |
| Dziury w ściankach, cienkie linie (niedoekstruzja) | Zapchana dysza, ślizgający się podajnik, mokry filament | Wyczyść dyszę; obejrzyj ramię podajnika (w starszych Ender-3 plastikowe ramię często pęka — wymiana na metalowe jest tania i prosta) |
| Rozlana pierwsza warstwa („stopa słonia”), złącza za ciasne | Dysza za nisko | Poziomowanie luźniej; po druku zfazuj krawędź gratownikiem |
| Przy szlifie PETG się mechaci, robi się biały | Tak ma PETG; za mocny docisk, szlif na sucho | Szlif na mokro, lekko; włoski papierem 400 albo nożykiem; biel przykryje podkład i farba (11.4) |
| Szew (rząd kropek) wypadł na boku ramy | Inne ustawienie szwu | Profil **PETG rama gładka** (6.1): `Z Seam Position` = `Back` |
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
