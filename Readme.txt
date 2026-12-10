# ddt4all-j2534 v1.1 (pre-release)

!!!!  DDT4ALL v3.1.7 "Aetherion Evolution"  !!!!!! Python 3.8.6 (32-bit) !!!! CAN only (no K-line / KWP)

Unofficial build of **DDT4ALL 3.1.7** with **J2534 (PassThru) adapter support** for Windows, plus several fixes to the CAN ECU scanner. Also submitted upstream as a pull request.

This release contains **only the files that are new or changed** compared with upstream 3.1.7. The complete source is in GitHub's automatic "Source code" archive of this release. 

## What's included

### J2534 (PassThru) support
- New **"J2534 PassThru"** tile in the device dialog. It lists the installed J2534 drivers and shows which interface is connected right now (OpenPort 2.0, GODIAG GD101, ... any J2534 04.04 driver).
- New backend (`core/j2534/j2534_device.py`): ISO15765 with ISO-TP and flow control done by the device, 11-bit and 29-bit CAN ids, 500/250 kbps, response-pending handling, configurable "Can timeout", thread-safe, device-loss detection with reconnect, CAN sniffer through a raw CAN channel.
- "ELM benchmark" button runs a J2534 check (battery voltage and opening an ISO15765 channel).

### CAN scanner fixes (`core/ecu/ecu_scanner.py`)
- **Tries every known CAN id pair of an address.** On the C1A platform (Sandero / Logan III) the engine (`7A`) and the ABS/ESP (`01`) answer on 29-bit ids (`18DA15F1`, `18DA2DF1`), but the scanner only tried the 11-bit pair, so they were never found. This also helps ELM327 users.
- **ECUs with ASCII versions are no longer dropped silently** (e.g. ABS `N58CG001321...`, UPC `v1900`). They are matched to the closest ECU file by text similarity and reported as "not perfect match".
- **ECUs that answer but have no ECU file** are now reported (red) instead of disappearing, and are listed in the ECU window (`ui/main_window/main_widget.py`). They cannot be opened from the list, because there is no file for them.
- Non-hexadecimal answers to `F194` / `F195` no longer abort the whole scan.
- A short reason is logged when an ECU answers but cannot be identified.
- Each physical ECU is counted once even when it answers under two logical addresses (`7A`/`15`, `01`/`2D`).
- The scan result is also written as a readable table to the console and to `scan_result.txt` in the logs folder (useful when the log window is flooded by tester-present lines).
- The journal (`elm_<name>.txt`) records which CAN id pair was used.

### Other changes
- `main.py`: also fixes `options.get_last_error()` being called twice (the first call clears the error), which left the DoIP error text empty.
- New tile icon registered in `icons_paths.py`, `resources.qrc`, `generated/resources_rc.py`.
- Experimental environment switches for the J2534 backend: DDT4ALL_J2534_PADDING=0 (unpadded ISO-TP frames), DDT4ALL_J2534_SAMPLE_POINT and DDT4ALL_J2534_SJW (best-effort bit timing, percent).

## Files (paths relative to the project root)

| File | Status |
|---|---|
| `src/ddt4all/core/j2534/j2534_device.py` | new |
| `src/ddt4all/core/j2534/__init__.py` | new (only if other packages have one) |
| `src/ddt4all/ui/main_window/j2534_tile.py` | new |
| `src/ddt4all/resources/icons/j2534.png` | new |
| `src/ddt4all/main.py` | replace |
| `src/ddt4all/core/elm/elm.py` | replace |
| `src/ddt4all/core/elm/device_manager.py` | replace |
| `src/ddt4all/core/ecu/ecu_scanner.py` | replace |
| `src/ddt4all/ui/main_window/main_window_options.py` | replace |
| `src/ddt4all/ui/main_window/main_widget.py` | replace |
| `src/ddt4all/ui/main_window/icons_paths.py` | replace |
| `resources.qrc` and `src/ddt4all/generated/resources_rc.py` | replace (icon registration; keep their locations as in the repository) |

## Installation

1. Back up your DDT4ALL folder.
2. Unzip `ddt4all-j2534-v1.1-overlay.zip` into the project root (the folder structure matches the repository) and confirm overwriting.
3. Run DDT4ALL with **32-bit Python** and the installed J2534 driver of your interface (GODIAG GD101 must be in J2534 mode).

Whole files are replaced, so local changes in them are lost. Use only with the upstream version these files are based on.

## Requirements

- **Windows** and a J2534 driver.
- **32-bit Python**: this is how it was tested and how it works properly. The OpenPort 2.0 driver is 32-bit; with 64-bit Python it is listed with the message "32-bit driver: run DDT4All with 32-bit Python". 64-bit drivers with 64-bit Python were **not** tested.

## Tested

**Setup:** Windows 10 x64, Python 3.8.6 (32-bit), Dacia Sandero 2023 1.0 Eco-G. Interfaces: Tactrix OpenPort 2.0, GODIAG GD101 (J2534 mode), VX Nano NX200. The detected ECUs were the same with every interface.

**CAN scan result on the vehicle above:** 11 ECUs answer, the same 11 that pyren (CLIP data over J2534) lists.

| Result | ECUs |
|---|---|
| Identified with an ECU file | BCM, front radar, airbag, instrument cluster, A-IVC, CAN gateway |
| Closest file ("not perfect match") | ABS/ESP, UPC |
| Found, but no matching ECU file in the database used | engine, EPS, ULC (navigation) |

## Not tested / known limitations

- **Writing to ECUs (expert mode, macros): not tested.**
- CAN sniffer, automatic reconnect after unplugging the device, DDT2000 macro plugin: implemented, **not tested on hardware**.
- **CAN only.** K-line (KWP2000 / ISO8) is not supported; a warning is logged if such an ECU is opened.
- No "double BRP" auto-detection (250 then 500 kbps): 500 kbps is used unless the ECU file or the "CAN line" selector says 250.
- Raw ELM commands (`AT...`, `_xxx` in DDT2000 macros) are ignored by the J2534 backend.
- Other J2534 interfaces should work (the implementation is generic) but only the three above were tested.
- Some entries of the address table look wrong (`D5`, `E6`, `E4`); they were not changed.

Developed with the help of **Claude (Anthropic)**. The code was written with AI assistance and tested manually by me on real hardware, as listed above.

Opis po polsku

# ddt4all-j2534 v1.1 (pre-release)

!!!!  DDT4ALL v3.1.7 "Aetherion Evolution"  !!!!!! Python 3.8.6 (32-bit) !!!! CAN only (no K-line / KWP)


Nieoficjalna wersja **DDT4ALL 3.1.7** z obsługą interfejsów **J2534 (PassThru)** dla Windows oraz kilkoma poprawkami skanera ECU na CAN. Zmiany są też zgłoszone do oryginalnego projektu jako pull request.

Release zawiera **tylko pliki nowe lub zmienione** względem wersji oryginalnej 3.1.7 . Pełny kod źródłowy jest w automatycznym archiwum „Source code” tego release. Baza ECU (`ecu.zip` / dane DDT2000) **nie jest** dołączona.

## Co zawiera

### Obsługa J2534 (PassThru)
- Nowy kafelek **„J2534 PassThru”** w oknie wyboru urządzenia. Pokazuje zainstalowane sterowniki J2534 i zaznacza, który interfejs jest teraz podłączony (OpenPort 2.0, GODIAG GD101, ... każdy sterownik J2534 04.04).
- Nowy backend (`core/j2534/j2534_device.py`): ISO15765 z ISO-TP i flow control po stronie urządzenia, identyfikatory CAN 11- i 29-bitowe, 500/250 kbps, obsługa „response pending”, konfigurowalny „Can timeout”, bezpieczny wątkowo, wykrywanie utraty urządzenia z ponownym połączeniem, sniffer CAN przez surowy kanał CAN.
- Przycisk „ELM benchmark” wykonuje test J2534 (napięcie akumulatora i otwarcie kanału ISO15765).

### Poprawki skanera CAN (`core/ecu/ecu_scanner.py`)
- **Próbuje każdej znanej pary identyfikatorów CAN dla adresu.** Na platformie C1A (Sandero / Logan III) silnik (`7A`) i ABS/ESP (`01`) odpowiadają na identyfikatorach 29-bitowych (`18DA15F1`, `18DA2DF1`), a skaner próbował tylko pary 11-bitowej, więc nigdy ich nie znajdował. Poprawka pomaga także użytkownikom ELM327.
- **ECU z wersją w ASCII nie znikają po cichu** (np. ABS `N58CG001321...`, UPC `v1900`). Są dopasowywane do najbliższego pliku ECU przez podobieństwo tekstu i opisane jako „not perfect match”.
- **ECU, które odpowiadają, ale nie mają pliku ECU**, są teraz zgłaszane (na czerwono) zamiast znikać i są wyświetlane na liście ECU (`ui/main_window/main_widget.py`). Nie da się ich otworzyć z listy, bo nie ma dla nich pliku.
- Niehexadecymalne odpowiedzi na `F194` / `F195` nie przerywają już całego skanu.
- Gdy ECU odpowiada, ale nie da się go rozpoznać, w logu pojawia się krótki powód.
- Każdy fizyczny ECU jest liczony raz, nawet jeśli odpowiada pod dwoma adresami logicznymi (`7A`/`15`, `01`/`2D`).
- Wynik skanu jest zapisywany jako czytelna tabela w konsoli i w pliku `scan_result.txt` w folderze logów (przydatne, gdy okno logów jest zalane liniami tester-present).
- Dziennik (`elm_<nazwa>.txt`) zapisuje, jakiej pary identyfikatorów CAN użyto.

### Pozostałe zmiany
- `main.py`: naprawia też podwójne wywołanie `options.get_last_error()` (pierwsze zeruje błąd), przez które tekst błędu DoIP był pusty.
- Nowa ikona kafelka zarejestrowana w `icons_paths.py`, `resources.qrc` i `generated/resources_rc.py`.
- Eksperymentalne przełączniki środowiskowe backendu J2534: DDT4ALL_J2534_PADDING=0 (ramki ISO-TP bez dopełnienia), DDT4ALL_J2534_SAMPLE_POINT i DDT4ALL_J2534_SJW (opcjonalny bit timing w procentach).

## Pliki (ścieżki względem katalogu głównego projektu)

| Plik | Status |
|---|---|
| `src/ddt4all/core/j2534/j2534_device.py` | nowy |
| `src/ddt4all/core/j2534/__init__.py` | nowy (tylko jeśli inne pakiety go mają) |
| `src/ddt4all/ui/main_window/j2534_tile.py` | nowy |
| `src/ddt4all/resources/icons/j2534.png` | nowy |
| `src/ddt4all/main.py` | podmienić |
| `src/ddt4all/core/elm/elm.py` | podmienić |
| `src/ddt4all/core/elm/device_manager.py` | podmienić |
| `src/ddt4all/core/ecu/ecu_scanner.py` | podmienić |
| `src/ddt4all/ui/main_window/main_window_options.py` | podmienić |
| `src/ddt4all/ui/main_window/main_widget.py` | podmienić |
| `src/ddt4all/ui/main_window/icons_paths.py` | podmienić |
| `resources.qrc` i `src/ddt4all/generated/resources_rc.py` | podmienić (rejestracja ikony; w tych samych miejscach co w repozytorium) |

## Instalacja

1. Zrób kopię zapasową folderu DDT4ALL.
2. Rozpakuj `ddt4all-j2534-v1.1-overlay.zip` w katalogu głównym projektu (struktura folderów jest taka jak w repozytorium) i potwierdź nadpisanie plików.
3. Uruchamiaj DDT4ALL na **Pythonie 32-bitowym** z zainstalowanym sterownikiem J2534 interfejsu (GODIAG GD101 musi być w trybie J2534).

Pliki są podmieniane w całości, więc lokalne zmiany w nich zostaną utracone. Używaj tylko z wersją oryginalną, na której oparte są te pliki.

## Wymagania

- **Windows** i sterownik J2534.
- **Python 32-bitowy**: tak to testowano i tak działa poprawnie. Sterownik OpenPort 2.0 jest 32-bitowy; na 64-bitowym Pythonie jest widoczny z komunikatem „32-bit driver: run DDT4All with 32-bit Python”. Sterowniki 64-bitowe z 64-bitowym Pythonem **nie były** testowane.

## Przetestowano

**Środowisko:** Windows 10 x64, Python 3.8.6 (32-bit), Dacia Sandero 2023 1.0 Eco-G. Interfejsy: Tactrix OpenPort 2.0, GODIAG GD101 (tryb J2534), VX Nano NX200. Z każdym interfejsem wykryto te same ECU.

**Wynik skanu CAN na powyższym pojeździe:** odpowiada 11 ECU, te same 11, które wylistowuje pyren (dane CLIP przez J2534).

| Wynik | ECU |
|---|---|
| Rozpoznane z plikiem ECU | BCM, radar przedni, airbag, zegary, A-IVC, brama CAN |
| Najbliższy plik („not perfect match”) | ABS/ESP, UPC |
| Znalezione, ale bez pasującego pliku w użytej bazie | silnik, EPS, ULC (nawigacja) |

## Nietestowane / znane ograniczenia

- **Zapis do ECU (tryb eksperta, makra): nie testowano.**
- Sniffer CAN, automatyczne ponowne połączenie po odłączeniu urządzenia, wtyczka makr DDT2000: zaimplementowane, **niesprawdzone na sprzęcie**.
- **Tylko CAN.** K-line (KWP2000 / ISO8) nie jest obsługiwana; po otwarciu takiego ECU w logu pojawia się ostrzeżenie.
- Brak automatycznego wykrywania „double BRP” (250, potem 500 kbps): używane jest 500 kbps, chyba że plik ECU lub wybór „CAN line” wskazuje 250.
- Surowe komendy ELM (`AT...`, `_xxx` w makrach DDT2000) są ignorowane przez backend J2534.
- Inne interfejsy J2534 powinny działać (implementacja jest ogólna), ale testowano tylko trzy powyższe.
- Niektóre wpisy tablicy adresów wyglądają na błędne (`D5`, `E6`, `E4`); nie były zmieniane.

Powstało z pomocą **Claude (Anthropic)**. Kod był pisany z pomocą AI i ręcznie przetestowany przeze mnie na prawdziwym sprzęcie w zakresie wymienionym powyżej.
