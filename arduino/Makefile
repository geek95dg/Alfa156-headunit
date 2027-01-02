# BCM v8.5 — kompilacja i wgrywanie firmware Arduino przez arduino-cli
#
# Instalacja narzędzia (raz):
#   curl -fsSL https://raw.githubusercontent.com/arduino/arduino-cli/master/install.sh | sh
#   arduino-cli core update-index && arduino-cli core install arduino:avr
#
# Dla wyświetlacza na ESP32-S3 dodatkowo rdzeń Espressifa (~1 GB):
#   arduino-cli core update-index \
#     --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
#   arduino-cli core install esp32:esp32 \
#     --additional-urls https://espressif.github.io/arduino-esp32/package_esp32_index.json
#
# Użycie:
#   make            # kompiluje wszystkie sketche
#   make rotary_encoder | sensor_hub | output_controller | seat_controller | parking_sensors | esp32_display | esp32_cluster | rear_module
#   make rotary_encoder-upload PORT=/dev/ttyACM0
#   make sensor_hub-upload PORT=/dev/ttyUSB0
#   make sensor_hub-upload PORT=/dev/ttyUSB0 SENSOR_HUB_FEATURES=BATT_ADC
#                             # + funkcje zakomentowane w sketchu (flagą -D)
#   make sensor_hub-upload PORT=/dev/ttyUSB0 \
#        SENSOR_HUB_FEATURES="BATT_INA226 WAKE_IR WAKE_DOOR"
#                             # wersja z buforem: pobudka IR i drzwiami
#   make sensor_hub-upload PORT=/dev/ttyUSB0 SENSOR_HUB_FEATURES=ONLY_SENSORS
#                             # Nano tylko z DS18B20 i czujnikiem światła
#   make output_controller-upload PORT=/dev/ttyUSB1
#   make seat_controller-upload PORT=/dev/ttyUSB2 SEAT_VCC_MV=4650
#                             # fotele; SEAT_VCC_MV = zmierzone 5V Nano w mV
#   make esp32_display-upload PORT=/dev/ttyACM_display
#   make esp32_display-test   # testy hosta (g++), bez płytki i bez arduino-cli
#   make esp32_cluster-upload PORT=/dev/ttyACM_display  # ekranik 2" (ST7789)
#   make esp32_cluster-test   # testy hosta ekraniku 2"
#   make esp32_cluster-preview # rysuje jego widoki do PNG, bez płytki
#   make sensor_hub-test      # testy hosta: przycisk zasilania i wybudzanie (g++)
#   make rotary_encoder-test  # testy hosta Pro Micro: drabinki, OSD, polecenia,
#                             # czujnik światła, wskaźniki, telemetria (g++)
#   make output_controller-test # testy hosta Nano #1: szyby, parser HM-10,
#                             # walidacja MAC/RSSI, przepełnienie millis() (g++)
#   make seat_controller-test # testy hosta foteli: zabezpieczenia grzania (g++)
#   make parking_sensors-test # testy hosta czujników parkowania: echo, polecenia (g++)
#   make rear_module-test     # testy hosta ESP32 z tyłu: bagażnik, usypianie (g++)
#   make test                 # wszystkie powyższe
#   make sensor_hub-variants  # sensor_hub z każdą opcjonalną funkcją osobno
#                             # i z zestawami (WAKE_* razem z BATT_*)
#
# Wersje płytek i bibliotek są przypięte w sketch.yaml każdego sketcha
# (profile arduino-cli) — kompilacja jest powtarzalna bez globalnego
# stanu bibliotek.

ARDUINO_CLI ?= arduino-cli
AVR_SKETCHES := rotary_encoder sensor_hub output_controller seat_controller parking_sensors
SKETCHES := $(AVR_SKETCHES) esp32_display esp32_cluster rear_module
PORT ?=

# Konfiguracja panelu dla TFT_eSPI. Biblioteka domyślnie czyta ją z własnego
# User_Setup.h — czyli z katalogu biblioteki, spoza repo. Podanie kompletu
# flagami trzyma ustawienia TUTAJ i sprawia, że kompilacja na cudzej maszynie
# daje ten sam wynik. ST7735 chodzi w kilku odmianach ("taby") różniących się
# przesunięciem obrazu i inwersją kolorów; jeśli obraz jest przesunięty albo
# ma odwrócone barwy, podmień ST7735_GREENTAB3 na ST7735_REDTAB,
# ST7735_BLACKTAB albo ST7735_GREENTAB.
TFT_ESPI_FLAGS ?= -DUSER_SETUP_LOADED=1 -DST7735_DRIVER=1 -DST7735_GREENTAB3=1 \
                  -DTFT_WIDTH=128 -DTFT_HEIGHT=160 \
                  -DTFT_MISO=-1 -DTFT_MOSI=11 -DTFT_SCLK=12 \
                  -DTFT_CS=10 -DTFT_DC=13 -DTFT_RST=14 \
                  -DLOAD_GLCD=1 -DSPI_FREQUENCY=27000000

# Testy hosta: protocol.h, state.h, font_draw.h i text_layout.h są czystym
# C++ i kompilują się zwykłym g++ — bez Arduino, bez płytki, bez arduino-cli.
CXX ?= g++
HOST_CXXFLAGS ?= -std=c++17 -Wall -Wextra -Werror
ESP32_TEST_BIN := $(CURDIR)/esp32_display/build/test_host

CLUSTER_TEST_DIR = $(VARIANTS_BUILD_DIR)/esp32_cluster-test
# Sanitizer pilnuje, żeby żaden widok nie rysował poza buforem klatki.
CLUSTER_SANITIZE ?= -O1 -fsanitize=address,undefined -fno-sanitize-recover

# Opcjonalne funkcje sensor_hub, które w sketchu są domyślnie wyłączone
# (zakomentowane #define). Zwykłe `make` ich nie kompiluje, więc bez tego celu
# nikt by nie zauważył, że się zepsuły. Każdy wariant to osobna kompilacja
# z flagami -DFEATURE_<nazwa> i WŁASNYM katalogiem build: arduino-cli trzyma
# w nim skompilowany rdzeń i obiekty, a flagi różnią się między wariantami.
# Wariant z kilkoma funkcjami łączy nazwy plusem (WAKE_IR+BATT_ADC →
# -DFEATURE_WAKE_IR -DFEATURE_BATT_ADC): wybudzanie sprawdza napięcie banku
# tylko z BATT_*, więc CI kompiluje oba zestawienia. Katalogi leżą
# w arduino/build/ — poza folderem sketcha (arduino-cli nie zbiera z niego
# plików) i pod regułą `build/` z .gitignore.
SENSOR_HUB_VARIANTS ?= BATT_ADC BATT_INA226 WAKE_DOOR WAKE_EXT WAKE_IR \
                       WAKE_DOOR+WAKE_EXT+WAKE_IR+BATT_ADC WAKE_IR+WAKE_DOOR+BATT_INA226 \
                       FUEL_ADC+BATT_ADC FUEL_ADC+FUEL_DRIVE+BATT_ADC ONLY_TEMP \
                       ONLY_SENSORS LUX+BATT_INA226
VARIANTS_BUILD_DIR := $(CURDIR)/build

# Funkcje sensor_hub do włączenia w ZWYKŁEJ kompilacji i wgraniu, np.
#   make sensor_hub-upload PORT=/dev/ttyUSB0 SENSOR_HUB_FEATURES=BATT_ADC
# Kilka: SENSOR_HUB_FEATURES="BATT_INA226 AIRBAG", wersja z buforem
# i wybudzaniem: SENSOR_HUB_FEATURES="BATT_INA226 WAKE_IR WAKE_DOOR"
# (WAKE_DOOR / WAKE_EXT / WAKE_IR — ZASILANIE_BUFOROWANE.md, „Wybudzanie”).
# Pusta (domyślnie) = sketch
# jak w repo. Flaga zamiast odkomentowania #define: repo zostaje czyste
# (git pull bez konfliktów), a BATT_* muszą zostać zakomentowane, bo tak je
# sprawdzają testy i kompiluje CI. Dozwolone są tylko nazwy zakomentowanych
# przełączników ze sketcha — literówka (BAT_ADC) skompilowałaby po cichu
# firmware BEZ tej funkcji. sed nie dostaje niczego od użytkownika.
SENSOR_HUB_FEATURES ?=
SENSOR_HUB_OPTIONAL = $(shell sed -n 's|^// *.define FEATURE_\([A-Z0-9_]*\).*|\1|p' \
                        $(CURDIR)/sensor_hub/sensor_hub.ino)
SENSOR_HUB_UNKNOWN = $(filter-out $(SENSOR_HUB_OPTIONAL),$(SENSOR_HUB_FEATURES))

# Własny (prywatny) kod IR budzenia BEZ edycji śledzonego wake_logic.h —
# tam trafiłby do gita przy następnym commicie. Np.
#   make sensor_hub-upload PORT=/dev/ttyUSB0 SENSOR_HUB_FEATURES="WAKE_IR ..." \
#        WAKE_IR_ADDRESS=0x1B2C WAKE_IR_COMMAND=0x3D
# Te same wartości w config/local.yaml (power.remote_session.ir_address /
# ir_command). Tylko jedno słowo „0x” + cyfry szesnastkowe — sprawdzane
# w samym make (nic nie idzie do powłoki); zakres (adres do 0xFFFF,
# polecenie do 0xFF) pilnuje #error w wake_logic.h.
WAKE_IR_ADDRESS ?=
WAKE_IR_COMMAND ?=
_HEX_DIGITS := 0 1 2 3 4 5 6 7 8 9 a b c d e f A B C D E F
# $(call _strip,tekst,znaki): tekst bez podanych znaków.
_strip = $(if $(2),$(call _strip,$(subst $(firstword $(2)),,$(1)),$(wordlist 2,99,$(2))),$(1))
# $(call _hex_bad,ZMIENNA): nazwa zmiennej, gdy jej wartość nie jest pusta
# i nie jest jednym słowem 0x<cyfry szesnastkowe>.
_hex_bad = $(if $(strip $($(1))),$(if $(and $(filter 1,$(words $($(1)))),$(filter 0x%,$($(1))),\
             $(patsubst 0x%,%,$($(1)))),$(if $(call _strip,$(patsubst 0x%,%,$($(1))),\
             $(_HEX_DIGITS)),$(1)),$(1)))
SENSOR_HUB_IR_BAD = $(strip $(call _hex_bad,WAKE_IR_ADDRESS) $(call _hex_bad,WAKE_IR_COMMAND))
SENSOR_HUB_DEFINES = $(strip $(addprefix -DFEATURE_,$(SENSOR_HUB_FEATURES)) \
                     $(if $(strip $(WAKE_IR_ADDRESS)),-DWAKE_IR_ADDRESS=$(strip $(WAKE_IR_ADDRESS))) \
                     $(if $(strip $(WAKE_IR_COMMAND)),-DWAKE_IR_COMMAND=$(strip $(WAKE_IR_COMMAND))))
SENSOR_HUB_FLAGS = $(if $(SENSOR_HUB_DEFINES),--build-property \
                     "compiler.cpp.extra_flags=$(SENSOR_HUB_DEFINES)")
SENSOR_HUB_TEST_BIN := $(VARIANTS_BUILD_DIR)/sensor_hub-test/test_power_logic
SENSOR_HUB_WAKE_TEST_BIN := $(VARIANTS_BUILD_DIR)/sensor_hub-test/test_wake_logic
OUTPUT_TEST_BIN := $(VARIANTS_BUILD_DIR)/output_controller-test/test_output_logic
# Zmierzone napięcie pinu 5V Nano foteli [mV] (docs/FOTELE.md); puste = 4700.
SEAT_VCC_MV ?=
SEAT_FLAGS = $(if $(strip $(SEAT_VCC_MV)),--build-property \
               "compiler.cpp.extra_flags=-DSEAT_VCC_MV=$(strip $(SEAT_VCC_MV))")
PARKING_TEST_BIN := $(VARIANTS_BUILD_DIR)/parking_sensors-test/test_parking_logic
SEAT_TEST_BIN := $(VARIANTS_BUILD_DIR)/seat_controller-test/test_seat_logic
ROTARY_PRESS_TEST_BIN := $(VARIANTS_BUILD_DIR)/rotary_encoder-test/test_press_logic
# Testy hosta Pro Micro: rotary_encoder/test/test_<nazwa>.cpp
ROTARY_HOST_TESTS := press_logic ladder_logic osd_logic cmd_parse lux_logic gauge_logic telemetry_fmt reverse_logic

.PHONY: all $(SKETCHES) $(addsuffix -upload,$(SKETCHES)) esp32_display-test \
        esp32_cluster-test esp32_cluster-preview test clean \
        sensor_hub-variants sensor_hub-test rotary_encoder-test output_controller-test seat_controller-test parking_sensors-test rear_module-test

all: $(SKETCHES)

test: esp32_display-test esp32_cluster-test sensor_hub-test rotary_encoder-test output_controller-test seat_controller-test parking_sensors-test rear_module-test

$(filter-out sensor_hub seat_controller,$(AVR_SKETCHES)):
	$(ARDUINO_CLI) compile --profile default --warnings default $(CURDIR)/$@

# Bez SENSOR_HUB_FEATURES polecenie jest identyczne jak dla pozostałych AVR.
# sensor_hub-upload (reguła %-upload niżej) najpierw robi ten cel, więc wgrywa
# firmware z tymi samymi flagami (arduino-cli przebudowuje wszystko, gdy
# flagi zmieniły się od poprzedniej kompilacji).
sensor_hub:
	$(if $(strip $(SENSOR_HUB_UNKNOWN)),$(error SENSOR_HUB_FEATURES: nieznane \
		"$(SENSOR_HUB_UNKNOWN)" - dozwolone: $(SENSOR_HUB_OPTIONAL)))
	$(if $(SENSOR_HUB_IR_BAD),$(error $(SENSOR_HUB_IR_BAD): tylko 0x i cyfry \
		szesnastkowe, np. WAKE_IR_ADDRESS=0x1B2C WAKE_IR_COMMAND=0x3D))
	$(ARDUINO_CLI) compile --profile default --warnings default $(SENSOR_HUB_FLAGS) \
		$(CURDIR)/sensor_hub

seat_controller:
	$(if $(call _strip,$(SEAT_VCC_MV),0 1 2 3 4 5 6 7 8 9),$(error SEAT_VCC_MV: tylko cyfry, np. 4650))
	$(ARDUINO_CLI) compile --profile default --warnings default $(SEAT_FLAGS) \
		$(CURDIR)/seat_controller

esp32_display:
	$(ARDUINO_CLI) compile --profile default --warnings default \
		--build-property "compiler.cpp.extra_flags=$(TFT_ESPI_FLAGS)" \
		$(CURDIR)/esp32_display

# Ekranik 2": bez bibliotek zewnętrznych, piny i panel są w szkicu.
esp32_cluster:
	$(ARDUINO_CLI) compile --profile default --warnings default $(CURDIR)/esp32_cluster

# ESP32-S3 z tyłu auta: czujniki parkowania i bagażnik przez Bluetooth.
rear_module:
	$(ARDUINO_CLI) compile --profile default --warnings default $(CURDIR)/rear_module

# Budżet RAM wariantów. Nano (ATmega328P) ma 2048 B RAM; arduino-cli przy
# zbyt dużym programie przerywa kompilację (flash pilnuje sam), ale przy RAM
# tylko OSTRZEGA („Low memory available” od 75 %). Stos (przerwania, Serial,
# zmienne lokalne) rośnie w dół na zmienne globalne — przepełnienie to
# losowe resety w aucie, nie błąd kompilacji. Dlatego każdy wariant musi
# zmieścić zmienne globalne w SENSOR_HUB_RAM_MAX (domyślnie 75 % = 1536 B,
# reszta na stos); brak podsumowania w wyjściu arduino-cli też jest błędem
# (inaczej sprawdzenie po cichu by nie działało). LC_ALL=C: komunikat po
# angielsku niezależnie od języka systemu.
SENSOR_HUB_RAM_MAX ?= 1536

sensor_hub-variants:
	@mkdir -p $(VARIANTS_BUILD_DIR); \
	for v in $(SENSOR_HUB_VARIANTS); do \
		flags="-DFEATURE_$$(echo $$v | sed 's/+/ -DFEATURE_/g')"; \
		log="$(VARIANTS_BUILD_DIR)/sensor_hub-$$v.log"; \
		echo "== sensor_hub + $$flags"; \
		LC_ALL=C $(ARDUINO_CLI) compile --profile default --warnings default \
			--build-path $(VARIANTS_BUILD_DIR)/sensor_hub-$$v \
			--build-property "compiler.cpp.extra_flags=$$flags" \
			$(CURDIR)/sensor_hub > "$$log" 2>&1; rc=$$?; \
		cat "$$log"; \
		[ $$rc -eq 0 ] || exit 1; \
		ram=$$(sed -n 's/^Global variables use \([0-9][0-9]*\) bytes.*/\1/p' "$$log" | head -n 1); \
		if [ -z "$$ram" ]; then \
			echo "!! sensor_hub + $$v: brak podsumowania RAM w wyjściu arduino-cli"; exit 1; \
		fi; \
		if [ "$$ram" -gt $(SENSOR_HUB_RAM_MAX) ]; then \
			echo "!! sensor_hub + $$v: zmienne globalne $$ram B > SENSOR_HUB_RAM_MAX $(SENSOR_HUB_RAM_MAX) B (z 2048 B)"; \
			exit 1; \
		fi; \
		echo "   RAM: $$ram B z 2048 B (limit $(SENSOR_HUB_RAM_MAX) B)"; \
	done

esp32_display-test:
	@mkdir -p $(dir $(ESP32_TEST_BIN))
	$(CXX) $(HOST_CXXFLAGS) -o $(ESP32_TEST_BIN) \
		$(CURDIR)/esp32_display/test/test_host.cpp
	$(ESP32_TEST_BIN)

esp32_cluster-test:
	@mkdir -p $(CLUSTER_TEST_DIR)
	$(CXX) $(HOST_CXXFLAGS) $(CLUSTER_SANITIZE) -o $(CLUSTER_TEST_DIR)/test_host \
		$(CURDIR)/esp32_cluster/test/test_host.cpp
	$(CLUSTER_TEST_DIR)/test_host

# Arkusze PNG wszystkich widoków w trzech motywach (wymaga: pip install pillow).
esp32_cluster-preview:
	@mkdir -p $(CLUSTER_TEST_DIR)/ppm
	$(CXX) $(HOST_CXXFLAGS) -O1 -o $(CLUSTER_TEST_DIR)/render_views \
		$(CURDIR)/esp32_cluster/test/render_views.cpp
	@for t in 0 1 2; do $(CLUSTER_TEST_DIR)/render_views $(CLUSTER_TEST_DIR)/ppm $$t || exit 1; done
	python3 $(CURDIR)/esp32_cluster/test/sheet.py $(CLUSTER_TEST_DIR)/ppm $(CLUSTER_TEST_DIR)

# power_logic.h i wake_logic.h to czysty C++ (decyzje przycisku zasilania
# M910q, wybudzanie z zewnątrz, dekoder NEC, czytnik linii — bez I/O).
# Binarki w arduino/build/, poza folderem sketcha.
sensor_hub-test:
	@mkdir -p $(dir $(SENSOR_HUB_TEST_BIN))
	$(CXX) $(HOST_CXXFLAGS) -o $(SENSOR_HUB_TEST_BIN) \
		$(CURDIR)/sensor_hub/test/test_power_logic.cpp
	$(SENSOR_HUB_TEST_BIN)
	$(CXX) $(HOST_CXXFLAGS) -o $(SENSOR_HUB_WAKE_TEST_BIN) \
		$(CURDIR)/sensor_hub/test/test_wake_logic.cpp
	$(SENSOR_HUB_WAKE_TEST_BIN)

# Nano #1 — output_logic.h: szyby (puszczenie, limit 8 s, nawrót, tag BLE),
# strumieniowy parser odpowiedzi HM-10, walidacja MAC i progu RSSI.
output_controller-test:
	@mkdir -p $(dir $(OUTPUT_TEST_BIN))
	$(CXX) $(HOST_CXXFLAGS) -o $(OUTPUT_TEST_BIN) \
		$(CURDIR)/output_controller/test/test_output_logic.cpp
	$(OUTPUT_TEST_BIN)

# Fotele — seat_logic.h: przegrzanie, czujnik, utrata łączności, napięcie,
# zwarty klucz mocy, limit czasu, wentylatory.
seat_controller-test:
	@mkdir -p $(dir $(SEAT_TEST_BIN))
	$(CXX) $(HOST_CXXFLAGS) -o $(SEAT_TEST_BIN) \
		$(CURDIR)/seat_controller/test/test_seat_logic.cpp
	$(SEAT_TEST_BIN)

# Czujniki parkowania — parking_logic.h: echo, dzwonienie, brak odpowiedzi.
parking_sensors-test:
	@mkdir -p $(dir $(PARKING_TEST_BIN))
	$(CXX) $(HOST_CXXFLAGS) -o $(PARKING_TEST_BIN) \
		$(CURDIR)/parking_sensors/test/test_parking_logic.cpp
	$(PARKING_TEST_BIN)

# Pro Micro — czysty C++ z nagłówków sketcha, test na hoście (g++):
#   press_logic.h  potwierdzanie odczytu drabinki i długie naciśnięcie PLAY
#   ladder_logic.h tabela Ω → progi ADC, dwie drabinki (A0, A6)
#   osd_logic.h    kolejka naciśnięć przycisków OSD (jasność), czasy, STOP
#   cmd_parse.h    polecenia z portu: biała lista, długość, tempo, śmieci
#   lux_logic.h    BH1750 / VEML7700: luksy, automatyczny zakres, LUX:
#   gauge_logic.h  mediana próbek wskaźników, napięcie w aucie
rotary_encoder-test:
	@mkdir -p $(dir $(ROTARY_PRESS_TEST_BIN))
	@set -e; for t in $(ROTARY_HOST_TESTS); do \
		echo "$(CXX) $(HOST_CXXFLAGS) rotary_encoder/test/test_$$t.cpp"; \
		$(CXX) $(HOST_CXXFLAGS) -o $(dir $(ROTARY_PRESS_TEST_BIN))test_$$t \
			$(CURDIR)/rotary_encoder/test/test_$$t.cpp; \
		$(dir $(ROTARY_PRESS_TEST_BIN))test_$$t; \
	done

rear_module-test:
	@mkdir -p $(VARIANTS_BUILD_DIR)/rear_module-test
	$(CXX) $(HOST_CXXFLAGS) -o $(VARIANTS_BUILD_DIR)/rear_module-test/test_rear_logic \
		$(CURDIR)/rear_module/test/test_rear_logic.cpp
	$(VARIANTS_BUILD_DIR)/rear_module-test/test_rear_logic

# Statyczna reguła wzorcowa, nie zwykłe „%-upload: %”: cele *-upload są w
# .PHONY, a dla celów .PHONY make w ogóle nie szuka reguł wzorcowych — zwykły
# wzorzec kończył się cichym „Nothing to be done” i niczego nie wgrywał.
$(addsuffix -upload,$(SKETCHES)): %-upload: %
	@test -n "$(PORT)" || { echo "Podaj port: make $@ PORT=/dev/ttyACM0"; exit 1; }
	$(ARDUINO_CLI) upload --profile default -p $(PORT) $(CURDIR)/$*

clean:
	rm -rf $(addsuffix /build,$(SKETCHES)) $(VARIANTS_BUILD_DIR)
