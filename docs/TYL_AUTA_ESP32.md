# Płytka z tyłu auta: czujniki parkowania i bagażnik (ESP32-S3)

**Stan na 1 stycznia 2027.** Jedna płytka ESP32-S3 obsługuje 4 czujniki parkowania
i otwiera bagażnik: telefonem albo przyciskiem w znaczku z Alfy 159.

| Etap | Stan |
|---|---|
| Program płytki | gotowy, **niesprawdzony na prawdziwej płytce** |
| Czujniki | czekają na test jednego czujnika ([`CZUJNIKI_PARKOWANIA.md`](CZUJNIKI_PARKOWANIA.md)) |
| Telefon | działa przez aplikację nRF Connect, własnej aplikacji jeszcze nie ma |
| Tag BLE | później (§8), najpierw trzeba wybrać model |

## 1. Jak to działa

- **Telefon:** parujesz go raz, kodem. Potem wysyła polecenie i klapa się otwiera.
- **Znaczek:** otwiera tylko wtedy, gdy sparowany telefon jest połączony i blisko.
  Bez tego bagażnik otworzyłby każdy, kto przechodzi obok auta.
- **Zapłon włączony:** płytka nie otworzy klapy nigdy. Pilot i linka działają po staremu.
- **Start i reset płytki** nie otwierają klapy. Jedno otwarcie na 3 sekundy.
- Sam adres Bluetooth nie wystarcza, bo da się go podrobić.
- Bagażnik działa też przy wyłączonym BCM.

## 2. Części

| Co | Ile | Uwaga |
|---|---|---|
| ESP32-S3 DevKitC-1, np. N16R8, z dwoma gniazdami USB | 1 | gniazdo „USB” musi być natywne, nie tylko „UART” |
| przetwornica MP1584 | 1 | 5 V ze stałych 12 V |
| LM2596 | 1 | masz; 8,5 V dla czujników |
| moduł przekaźnika 5 V, 1 kanał, ze stykami COM, NC i NO | 1 | ze zworką H/L, ustaw **L** |
| przycisk w znaczku z Alfy 159 z wtyczką | 1 | |
| BC547 | 9 | 8 do czujników, 1 do przekaźnika |
| PC817 | 1 | zapłon |
| rezystory 100 Ω | 4 | sygnał czujników |
| rezystory 1 kΩ | 6 | 4 czujniki, przekaźnik, znaczek |
| rezystor 2,2 kΩ | 1 | zapłon |
| rezystory 4,7 kΩ | 4 | czujniki |
| rezystory 10 kΩ | 7 | 4 czujniki, przekaźnik, zapłon, znaczek |
| rezystory 22 kΩ | 5 | 4 czujniki, akumulator |
| rezystor 100 kΩ | 1 | akumulator |
| rezystory 10 Ω / 1 W | 4 | zasilanie czujników |
| rezystor 100 Ω / 1 W | 1 | pierwsze włączenie czujnika |
| kondensatory 47 µF / 25 V | 4 | czujniki |
| kondensatory 100 nF | 2 | akumulator, znaczek |
| bezpieczniki z oprawkami: 2 × 1 A i F3 do zamka | 3 | wartość F3 wychodzi z pomiaru w §6 |
| kabel USB-A do USB-C, 3–4 m, do danych | 1 | taki, który ładuje i przesyła dane |

## 3. Schemat

![Schemat płytki z tyłu](design/tyl_auta_schemat.svg)

Kanały czujników są takie same jak w
[schemacie jednego czujnika](design/czujniki_parkowania_schemat.svg), zmieniają się tylko piny:

| Czujnik | Strzał (T1) | Nasłuch (T2) |
|---|---|---|
| 1 | GPIO4 | GPIO15 |
| 2 | GPIO5 | GPIO16 |
| 3 | GPIO6 | GPIO17 |
| 4 | GPIO7 | GPIO18 |

**Piny ESP32 znoszą najwyżej 3,3 V.** Żadnego przewodu z auta nie podłączaj do nich wprost.

## 4. Wgraj program

Na stole, zwykłym kablem USB do gniazda „USB”. Nic więcej nie podłączaj.

1. Arduino IDE → Preferences → Additional boards manager URLs:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
2. Boards Manager → **esp32** (Espressif Systems) → wersja **3.1.1** → Install.
3. Library Manager → **NimBLE-Arduino** (h2zero) → wersja **2.2.3** → Install.
4. Otwórz `arduino/rear_module/rear_module.ino`. Płytka: **ESP32S3 Dev Module**.
   Tools → USB CDC On Boot: **Enabled**, USB Mode: **Hardware CDC and JTAG**.
5. Upload. Nie wchodzi? Przytrzymaj BOOT, naciśnij RST, puść BOOT i spróbuj jeszcze raz.
6. Serial Monitor: 115200, **Newline**. Wyślij `PING`. Ma wrócić `PONG:PDC,1`.

## 5. Test na stole

Dalej na zasilaniu z USB, bez MP1584 i bez auta. Podłącz przekaźnik z tranzystorem
(VCC do pinu 5V) i rezystory 10 kΩ z GPIO12 i GPIO13 do 3,3 V.

**Przekaźnik i reset**

1. Naciśnij RST dziesięć razy, potem wyjmij i włóż kabel. **Przekaźnik nie może kliknąć ani razu.**
   Klika? Sprawdź 10 kΩ z bazy do masy i zworkę L. Nie idź dalej.

**Zapłon**

2. Wyślij `STATUS`. Ma być `IGN:0` i `WIRED:0`.
3. Zewrzyj GPIO12 z GND na sekundę. To udaje włączony zapłon. `STATUS` pokaże teraz
   `WIRED:1` i zapamięta to na stałe. Bez tego płytka nie otworzy klapy, bo odpięty
   przewód zapłonu wyglądałby jak postój.

**Parowanie telefonu (Android)**

4. Zainstaluj **nRF Connect for Mobile** (Nordic Semiconductor).
5. W Serial Monitor wyślij `PAIR`. Masz 2 minuty.
6. W telefonie: Scan → **Alfa tyl** → Connect → menu z trzema kropkami → **Bond**.
7. Serial Monitor pokaże `PAIR:` i 6 cyfr. Wpisz je w telefonie. Ma być `PAIR:OK`.

**Otwieranie**

8. W nRF Connect rozwiń „Unknown Service”, przy charakterystyce naciśnij strzałkę
   w górę, wybierz **TEXT**, wpisz `OPEN`, Send. Przekaźnik klika na pół sekundy,
   Serial Monitor pokazuje `TRUNK:OPEN`.
9. Trzymaj GPIO12 na GND i wyślij jeszcze raz: ma być `TRUNK:DENY,IGNITION`.
10. Telefon połączony: zewrzyj na chwilę GPIO13 z GND (to udaje znaczek). Ma być `TRUNK:OPEN`.
11. Rozłącz telefon i powtórz. Po 10 s ma być `TRUNK:DENY,NO_PHONE`.

| Odpowiedź | Co znaczy |
|---|---|
| `TRUNK:DENY,NOT_TRUSTED` | telefon niesparowany kodem |
| `TRUNK:DENY,IGNITION` | zapłon włączony |
| `TRUNK:DENY,NO_IGN_WIRE` | płytka nigdy nie widziała zapłonu (krok 3) |
| `TRUNK:DENY,NO_PHONE` | znaczek wciśnięty, telefonu nie ma w pobliżu |
| `TRUNK:DENY,BAD_COMMAND` | coś innego niż `OPEN` |
| `TRUNK:DENY,TOO_SOON` | drugie otwarcie w ciągu 3 s |
| `PAIR:FULL` | są już 2 telefony; `FORGET` usuwa wszystkie |

Po `FORGET` usuń „Alfa tyl” także w ustawieniach Bluetooth telefonu. Zgubiony telefon:
od razu `FORGET` i sparuj drugi na nowo.

## 6. Zmierz zamek i znaczek

Opisu tego obwodu w 156 nie znalazłem, więc pomiar jest konieczny.

**Zamek klapy.** Klapa otwarta, zapłon wyłączony, wtyczka zamka wpięta. Miernik na 20 V DC,
czarna sonda na gołą blachę. Dotykaj po kolei styków zamka i naciskaj otwieranie na pilocie:

| Co widać | Co robić |
|---|---|
| jeden styk stale 0 V, drugi na chwilę ok. 12 V | układ ze schematu, czytaj dalej |
| jeden styk stale ok. 12 V, drugi na chwilę spada do 0 V | **nie podłączaj**, przyślij pomiar |
| coś innego | **nie podłączaj**, przyślij pomiar |

Zamknij zatrzask śrubokrętem przed każdą próbą i pamiętaj go zwolnić.

Potem odepnij wtyczkę i zmierz opór zamka między tymi stykami. Prąd to 12 podzielone
przez opór. Wynik powyżej 8 A albo opór poniżej 1,5 Ω: przyślij, nie podłączaj. W innym
wypadku F3 ma mieć najbliższą wartość w górę, **najwyżej 10 A**.

**Znaczek.** Nie podłączaj go do 12 V. Miernik na ciągłość, szukasz dwóch styków, które
łączą się tylko przy wciśniętym przycisku. Jeden idzie do GND płytki, drugi przez 1 kΩ do
GPIO13. Więcej niż dwa styki albo stałe połączenie: przyślij pomiary.

## 7. Montaż w aucie

Odłącz minus akumulatora.

1. **MP1584 najpierw bez płytki:** ustaw 5,0 V miernikiem. Wejście ze **stałych 12 V**
   przez F1, wyjście do pinu **5V** i GND płytki.
2. **Kabel USB:** przetnij czerwoną żyłę (5 V), resztę zostaw. Inaczej zasilacz M910q
   i MP1584 zasilałyby płytkę jednocześnie.
3. **Zapłon:** 12 V po kluczyku przez F2 do PC817 i do LM2596.
4. **Akumulator:** dzielnik 100 kΩ i 22 kΩ ze stałych 12 V, za F1.
5. **Zamek:** przetnij przewód, na którym pojawia się 12 V. Koniec od **zamka** do COM,
   koniec od **auta** do NC. NO przez F3 do stałych 12 V. W spoczynku pilot działa jak
   dotąd, także przy odłączonej płytce, a 12 V z przekaźnika nie wraca do elektroniki auta.
6. **Znaczek** do GPIO13 i GND. Przewód w klapie przeprowadź przez oryginalną gumę.
7. Podłącz akumulator. Najpierw sprawdź pilota i linkę, potem włącz na chwilę zapłon,
   wyłącz i otwórz klapę telefonem. Na końcu sprawdź, że przy włączonym zapłonie nie działa.
8. `STATUS`: `BATT` ma się zgadzać z miernikiem na akumulatorze do ok. 0,3 V.
9. Stań z telefonem przy klapie i odczytaj `RSSI`, potem kilka metrów dalej. Znaczek
   działa od −80 w górę (bliżej zera to bliżej). Ta liczba to założenie. Zmienia ją
   `PHONE_NEAR_DBM` w `rear_logic.h`.

**BCM:** nazwa portu według `config/udev/99-bcm-rear-module.rules`. Potem
w `config/local.yaml` zamiast portu Nano:

```yaml
modules:
  parking: true
parking:
  port: /dev/ttyBCM_REAR
```

`pulse` i `order` wpisujesz tak samo jak w [`CZUJNIKI_PARKOWANIA.md`](CZUJNIKI_PARKOWANIA.md) §6.
BCM trzyma ten port otwarty, więc do `PAIR`, `FORGET` i `STATUS` w aucie podłącz laptopa
albo na chwilę wyłącz moduł `parking`.

## 8. Co warto wiedzieć

- **Postój.** Przez dobę po wyłączeniu zapłonu płytka słucha bez przerwy. Potem budzi się
  na ok. 1 s co 4 s, więc łączenie trwa dłużej, a znaczek budzi ją od razu. Poniżej
  11,9 V śpi do włączenia zapłonu albo powrotu do 12,2 V (sprawdza co godzinę).
  Wtedy zostają pilot i linka.
- **Pobór prądu** zmierz miernikiem w szereg z F1, zaraz po wyłączeniu zapłonu i po
  dobie. Nie mam pomiaru, więc nie zostawiaj auta na tygodnie, zanim go nie zrobisz.
- **Znaczek bez wyjmowania telefonu** wymaga, by telefon sam łączył się z płytką
  w tle. nRF Connect ma łączenie automatyczne, ale Android może je uśpić. Jeśli tak
  będzie, kolejnym krokiem jest własna mała aplikacja.
- **Tag BLE.** Tani breloczek nadaje tylko swój adres, który można skopiować, więc płytka
  go nie przyjmie. Potrzebny jest tag, który paruje się z szyfrowaniem i kodem. Nie kupuj,
  zanim nie sprawdzimy modelu.
