# Plan: Physical play — computer vision + smart board (phases 11–13)

## Problem
Today the engine can only be played through a UCI GUI (cutechess). The goal is three ways to play:
1. **On screen** (existing, via GUI / new controller).
2. **Live on an ordinary board** watched by a camera: the human moves pieces, the engine announces
   its reply, the human executes it, and the camera checks the result.
3. **Smart board**: an ESP32-driven XY gantry with an electromagnet moves the engine's pieces.
   Hall sensors detect a lifted piece and per-square LEDs show that piece's legal moves.

## Decisions (confirmed)
- Timing: these phases come **after phase 10 (C++ port)**. Phase 11 (vision) already exists in the
  roadmap and becomes phases 11–13.
- Smart-board scope: **host software + serial protocol only**. The ESP32 firmware and hardware
  build live outside this repo. This repo holds the protocol spec and a board simulator.
- Lift detection uses Hall sensors (64 squares, multiplexed). The controller is an ESP32 connected
  over USB serial.
- **Movement happens entirely under the board. Nothing is mounted above it and there is no robotic
  arm.**
  - A 2-axis XY (or CoreXY) carriage runs below the playing surface and carries an electromagnet.
  - Each piece has a magnet in its base. When the magnet is switched on, the piece follows the
    carriage and slides across the surface. It is never lifted.
  - The surface has to be thin and low-friction (1.5 mm acrylic, felt pads on pieces).
  - The Hall sensors and LEDs sit on thin PCB tiles glued under the top sheet, with the carriage
    underneath. The circuit board material and copper aren't magnetic, so no holes are needed.
    What matters is that the total gap stays small (see [board-design.md](board-design.md)).
  - Because pieces slide, they cannot pass over each other. That is why the path planner routes
    along the lines between squares. This only works if piece bases are at most 21 mm wide
    (19 mm recommended).
- Camera mode: the engine announces its move, the human executes it, and the camera verifies.

## Architecture
The engine stays a **pure UCI process** with no hardware code in `src/engine`. That way the C++
binary can replace the Python engine without any changes here.

A new package, `src/controller/`, sits between the engine and the board:

```
          UCI (stdin/stdout)
 engine  <-------------------  controller.game.GameController
 (py/C++)                         |  owns game state, turn logic, move validation
                                  v
                       BoardBackend (Protocol)
           ┌──────────────┬────────────────┬─────────────────┐
     ScreenBackend   CameraBackend    SmartBoardBackend   SimulatedSmartBoard
     (terminal/GUI)  (OpenCV)         (ESP32 serial)      (tests / dev)
```

- `BoardBackend` protocol: `wait_for_human_move(legal) -> Move`, `show_engine_move(move)`,
  `highlight(squares, style)`, `sync(position)`, `close()`.
- The controller uses `chess` (python-chess) for rules, SAN/PGN and game-over detection. It is
  already a dev dependency and becomes part of the runtime `play` extra. This keeps the controller
  independent of the engine's internals.
- The controller has one CLI entry point:
  `chess-play --engine <cmd> --board screen|camera|smart [--port /dev/ttyUSB0] [--camera 0]`.
- Extras in `pyproject.toml`: `play = ["chess"]`, `vision = ["opencv-python-headless", ...]`, and
  `smartboard = ["pyserial"]`.

## Phase 11 — Game controller and on-screen backend
- UCI client: spawn the engine subprocess, then handle the `uci`/`isready` handshake,
  `position ... moves`, `go` with time controls, and `bestmove` parsing, with timeouts.
- `GameController`: turn loop, side selection, clocks, resignation/draw handling, and PGN export.
- `ScreenBackend`: a terminal board that takes moves in SAN or UCI. This is the reference backend.
- Tests: fake UCI engine script, controller turn loop, PGN output.

## Phase 12 — Camera on an ordinary board
- **Calibration (no markers):** this is a one-off step with the board empty.
  - `cv2.findChessboardCornersSB` finds the 7×7 inner grid. The 9×9 square corners are
    extrapolated from it, and the homography is saved to a config file.
  - A manual 4-click corner fallback is available if detection fails.
  - The camera is assumed fixed. If it moves, run calibration again.
  - Board orientation (which side is White) is detected automatically from the start-position
    snapshot.
- **Rectification:** warp each frame to a top-down 8×8 grid and crop the squares with a margin.
- **Square classification:** label each square empty, white or black. Each square is compared with
  its empty-square reference from calibration, using colour/edge statistics on the base region of
  the square. Full piece identity is not needed
  because the game starts from a known position.
- **Stability gate:** accept a frame only after N consecutive identical classifications. This
  rejects frames where a hand covers the board.
- **Move inference:** compare the occupancy before and after, then match the change against the
  legal moves. This covers captures, castling (4 squares change), en passant (3 squares) and
  ambiguous cases. Promotions show a prompt on screen.
- **Engine turn:** show and speak (optional TTS) the move. The camera waits until the board matches
  the expected position and flags a mismatch ("expected Nf3, board differs at g1/f3").
- Tests: recorded image fixtures plus synthetic rendered boards, no camera needed in CI.

## Phase 13 — Smart board (host side)
- **Serial protocol spec** (`docs/smartboard-protocol.md`): line-based ASCII over USB-CDC at
  115200 baud, with message IDs and ACKs.
  - Host → board: `HELLO`, `SCAN`, `LED <sq,...> <colour>`, `LEDOFF`,
    `MOVE <id> <path waypoints>`, `HOME`.
  - Board → host: `READY <fw-version>`, `OCC <16-hex-digit bitboard>`, `LIFT <sq>`, `PLACE <sq>`,
    `DONE <id>`, `ERR <id> <reason>`.
- **Lift/place state machine** (host):
  - The human lifts their own piece: light its legal targets (green) and captures (red).
  - The human places the piece: infer and validate the move.
  - If the piece returns to its origin square, cancel the highlight.
  - For a capture, the opponent's piece is lifted first. Handle that ordering, along with castling
    (rook follow-up), en passant and promotion (screen prompt).
  - An illegal placement flashes the square and waits until the board is restored.
- **Engine moves via the under-board magnetic carriage:** pieces are always slid, never lifted.
  - The path planner on the host moves straight paths in the centre of squares when the route is
    clear. Otherwise it routes along the lines between squares, so knights and blocked paths never
    touch other pieces.
  - Captured pieces go to graveyard slots on the board edge first.
  - Castling becomes two sequential moves. For promotion, the pawn goes to the graveyard and the
    carriage brings a captured queen back from the graveyard if there is one. Otherwise the LEDs
    ask the human to place a spare queen.
- **Verification:** after each engine move, request `OCC` and compare it with the expected
  occupancy. Retry or ask the human to fix the board.
- **`SimulatedSmartBoard`:** an in-memory implementation of the protocol, used by tests and for
  development without hardware.
- Tests: protocol parser, state machine (every special move), path planner (no collisions, valid
  graveyard handling), plus end-to-end runs against the simulator.

## Cross-cutting
- Update the README roadmap rows 11–13 and the overview, and add CHANGELOG entries per phase.
- CI runs without a camera or serial device. Hardware tests are marked `hardware` and skipped by
  default.
- `mypy --strict` and `ruff` apply to `src/controller` as they do to the engine.

## Hardware bill of materials
These are search-friendly part names and quantities. Prices are left for you to look up.

The detailed design is in [board-design.md](board-design.md). Assumptions:
- 45 mm squares, so the playing area is 360 × 360 mm.
- **Two** graveyard columns on each side, which gives 16 slots per colour. One column is not
  enough, because each side can lose up to 15 pieces. The active area is 540 × 360 mm, and the
  frame is about 660 × 500 mm.
- The graveyard cells get sensors and LEDs too, so there are 96 cells in total.
- The carriage must be able to reach the graveyard columns.
- The quantities assume build Variant A (custom SMD PCB tiles). Variant B (perfboard) needs a
  stronger electromagnet and bigger piece magnets. See section 3.3 of the design.

### Camera setup (phase 12)
| Item | Qty | Notes |
|---|---|---|
| USB webcam, 1080p (e.g. Logitech C920/C922 class) | 1 | Autofocus/exposure lockable is a plus |
| Overhead camera mount: desk-clamp boom arm or overhead tripod with 1/4" screw | 1 | Must stay fixed (calibration) |

### Pieces and playing surface (3D printed)
| Item | Qty | Notes |
|---|---|---|
| PLA/PETG filament (two colours) | ~1 kg | Pieces, board frame, carriage parts |
| Neodymium disc magnets, 10×3 mm N52 (or 12×3 mm) | 40 | 32 pieces + 2 spare queens + spares. All glued with the **south pole down** |
| Self-adhesive felt pads, 18 mm round | 40 | Low-friction sliding, quiet. Piece bases are 19 mm (max 21 mm) |
| Top surface sheet: 1.5 mm acrylic, ~660×500 mm | 1 | Squares printed/vinyl/engraved, with translucent windows over the LEDs. Total magnet gap ≤ 6 mm |

### Under-board XY carriage
| Item | Qty | Notes |
|---|---|---|
| NEMA 17 stepper motor (e.g. 17HS4401, ~40 Ncm) | 2 | CoreXY or H-bot uses 2 motors |
| TMC2209 stepper driver module (UART) | 2 | Silent, and supports sensorless homing |
| 2020 aluminium V-slot extrusion | ~4.5 m | Frame (~660×500 mm) + rails (or 8 mm rods + LM8UU bearings, or MGN12 rails) |
| V-slot wheels / mini gantry plates (if V-slot) | ~3 sets | Carriage + Y axes |
| GT2 timing belt, 6 mm wide | 6 m | Two CoreXY loops of ~2.5 m each |
| GT2 20T pulley, 5 mm bore | 2 | On the motors |
| GT2 20T idler pulleys (toothed + smooth), 3 mm/5 mm bore | 8 | CoreXY routing |
| Microswitch endstops (or rely on TMC2209 sensorless homing) | 2 | Homing X/Y |
| Corner brackets, T-nuts, M3/M5 screw assortment | 1 kit | |
| 100 µF / 25 V electrolytic capacitor | 2 | One at each TMC2209 motor supply |

### Electromagnet
| Item | Qty | Notes |
|---|---|---|
| 12 V holding electromagnet, ~20×15 mm (P20/15, 2–3 kg) | 1–2 | Spare recommended. Variant B needs a P25/20 or P30/22 instead |
| Logic-level MOSFET module (e.g. IRLZ44N or IRF520 module driven at 3.3 V carefully) | 1 | Switches the magnet from the ESP32 |
| Flyback diode (1N5819 / 1N4007) | 2 | Across the coil |
| MG90S metal-gear micro servo | 1 | Raises the magnet to slide pieces and lowers it otherwise, so the iron core doesn't drag pieces |
| Small compression springs (assortment) | 1 set | Press the magnet's glide pad against the panel |
| PTFE (Teflon) sheet or tape, 0.5 mm | 1 | Glide pad on the magnet face |

### Sensing (piece lift detection)
| Item | Qty | Notes |
|---|---|---|
| Digital unipolar Hall switch (DRV5032 SOT-23 for Variant A; A3144 / AH3144 for Variant B) | 100 | 96 cells + spares. Analog SS49E is an alternative |
| 74HC165 parallel-in shift register | 12 | One per 2×4-cell tile; 96 inputs → 3 ESP32 pins |
| 10 kΩ resistors (pull-ups, if the sensor is open-drain) | 100 | |
| 100 nF decoupling capacitors | 30 | |

### LEDs (move highlights)
| Item | Qty | Notes |
|---|---|---|
| WS2812B 5050 LEDs (Variant A) or individual WS2812B / SK6812 modules (Variant B) | 100 | One per cell + spares. Strip spacing rarely matches 45 mm squares |
| 74AHCT125 level shifter | 1 | 3.3 V data → 5 V |
| 330 Ω resistor (data line) + 1000 µF capacitor (LED power) | 1 each | |

### Controller, power and wiring
| Item | Qty | Notes |
|---|---|---|
| ESP32-S3 DevKitC-1 (native USB) or ESP32-DevKitC | 1 | |
| 12 V DC power supply, ≥ 5 A | 1 | Steppers + electromagnet. Typical load ≈ 1 A, worst case ≈ 2.7 A |
| Buck converter 12 V → 5 V, ≥ 5 A | 1 | LEDs, servo (96 LEDs at full white ≈ 5.8 A, so brightness is capped at 25%) |
| DC barrel jack, rocker switch, inline fuse (T4A slow-blow) | 1 each | |
| 100 kΩ + 22 kΩ resistors | 1 each | 12 V sense divider for the ESP32 |
| Sensor/LED board: 12 custom PCB tiles of 2×4 cells (90×180 mm, 1.0 mm thick, SMD) or perfboard | 1 set | A custom PCB is strongly recommended for 96 sensors + LEDs |
| JST-XH connectors, 22–26 AWG wire, Dupont jumpers, heat-shrink | kit | |
| USB cable (to host PC) | 1 | |

### Optional
- Push buttons (resign, draw offer, promotion choice) and a piezo buzzer.
- A small OLED display (SSD1306) for status.
- A Raspberry Pi 4/5 to run the controller and engine inside the board, making it standalone.

### Tools
- Soldering iron, solder and flux.
- Multimeter.
- A 3D printer.
- Hex keys and wire strippers.

## Notes / risks
- Lighting is assumed to be good and consistent, so lighting is not handled as a risk.
- The camera must stay fixed. If it is moved, a stale homography misreads every square. Mitigation:
  - On startup, check the empty-grid fit or the start position against the saved calibration.
  - Offer a `recalibrate` command.
- Contrast is the hardest classification case: a white piece on a light square, or a black piece
  on a dark square. Classification compares each square with its own empty-square reference
  colour, captured during calibration, rather than using a global threshold.
- Perspective makes tall pieces (king, queen) overlap the next square in the image. Mitigation:
  - Mount the camera roughly overhead.
  - Sample only the base region of each square.
- Hands over the board are handled by the stability gate.
- Hall sensors detect presence, not piece identity. Identity comes from the tracked game state, so
  if the board gets desynchronised (pieces knocked over) the user needs a "resync" flow that
  compares against `OCC`.
- Carriage timing depends on the firmware. The host relies only on `DONE`/`ERR` and never on timing
  assumptions.
- The firmware is out of scope, but the protocol spec must be complete enough to implement it
  without reading the host code.
- The electromagnet passes under the Hall sensors, which can trigger false `LIFT`/`PLACE`
  events. The host ignores sensor events while a `MOVE` is running and re-reads `OCC` after `DONE`.
- Magnet strength versus distance limits the build:
  - The layer stack must keep the gap to about 6 mm or less. Variant A reaches 5.6 mm; Variant B
    is about 9 mm.
  - Prototype one square (the drag test in board-design.md §9.1, step 8) before ordering the full
    PCB.


U planu je predviđena fizička tabla sa ESP32 i magnetnim XY mehanizmom, kao i odvojena kamera za prepoznavanje poteza. Ispod je spisak za traženje cena; uz srpske opise sam dodao engleske nazive, jer se tako često lakše nalaze konkretni modeli i ponude. Polazim od količina navedenih u `plan.md`.

## 1. Tabla, figure i površina

| Stvar i količina | Predlog za pretragu |
|---|---|
| PLA ili PETG filament, oko **1 kg**, u dve boje | `PLA filament 1 kg dve boje`; `PETG filament 1 kg 3D štampa` |
| Neodijumski disk-magneti **10 × 3 mm, N52 — 40 komada**; može i 12 × 3 mm. Svi se lepe **južnim polom nadole** | `neodijumski magnet disk 10x3 N52`; `neodymium disc magnet 10x3 N52` |
| Samolepljivi filcani jastučići, okrugli, **18 mm — 40 komada** (baza figure 19 mm, najviše 21 mm) | `samolepljivi filcani jastučići 18 mm`; `self adhesive felt pads 18mm round` |
| Gornja ploča od akrila (pleksiglas), **1,5 mm**, približno **660 × 500 mm — 1 komad** | `akrilna ploča 1.5 mm sečenje po meri`; `pleksiglas 1.5mm 660x500`; `acrylic sheet 1.5mm cut to size` |

## 2. XY mehanizam ispod table

| Stvar i količina | Predlog za pretragu |
|---|---|
| NEMA 17 koračni motor, npr. **17HS4401**, oko **40 N·cm — 2 komada** | `NEMA 17 17HS4401 koračni motor 40Ncm`; `NEMA 17 stepper motor 40Ncm` |
| TMC2209 drajver za koračni motor, UART verzija — **2 komada** | `TMC2209 UART stepper driver modul`; `TMC2209 stepper motor driver UART` |
| Aluminijumski V-slot profil **2020 — oko 4,5 m** | `aluminijumski V-slot profil 2020`; `2020 V-slot aluminium extrusion` |
| V-slot točkići ili mini gantry ploče — **oko 3 seta** | `V-slot točkići za 2020 profil set`; `V-slot mini gantry plate kit` |
| GT2 zupčasti kaiš, širine **6 mm — 6 m** | `GT2 zupčasti kaiš 6 mm 6 metara`; `GT2 timing belt 6mm` |
| GT2 remenica sa **20 zuba**, otvor **5 mm — 2 komada** | `GT2 remenica 20T otvor 5mm`; `GT2 20 tooth pulley 5mm bore` |
| GT2 zatezne remenice, nazubljene i glatke, otvori **3/5 mm — 8 komada ukupno** | `GT2 idler pulley toothed smooth 3mm 5mm`; `GT2 zatezna remenica 20T glatka nazubljena` |
| Krajnji prekidači (endstop), mikroprekidači — **2 komada** | `mikroprekidač krajnji prekidač 3D štampač endstop`; `3D printer mechanical endstop switch` |
| Ugaoni nosači, T-matice i šrafovi M3/M5 — **1 komplet** | `set ugaonih nosača T matica M3 M5 za aluminijumski profil`; `2020 extrusion corner brackets T nuts screw kit` |
| Elektrolitski kondenzator **100 µF / 25 V — 2 komada** (po jedan uz svaki TMC2209) | `elektrolitski kondenzator 100uF 25V` |

## 3. Elektromagnet i upravljanje njime

| Stvar i količina | Predlog za pretragu |
|---|---|
| Elektromagnet za držanje, **12 V**, približno **20 × 15 mm**, oznaka P20/15, sila držanja **2–3 kg — 1–2 komada** | `elektromagnet 12V P20/15 2kg`; `12V holding electromagnet P20/15 3kg` |
| Logički MOSFET modul koji može da se upravlja sa **3,3 V — 1 komad** | `logic level MOSFET module 3.3V ESP32`; `MOSFET modul IRLZ44N ESP32` |
| Zaštitne diode za zavojnicu, **1N5819 ili 1N4007 — 2 komada** | `1N5819 dioda`; `1N4007 dioda`; `flyback diode electromagnet` |
| Mikro servo motor **MG90S** sa metalnim zupčanicima — **1 komad** (podiže i spušta magnet) | `MG90S servo motor`; `MG90S metal gear micro servo` |
| Set malih pritisnih opruga — **1 komplet** | `set pritisnih opruga mali`; `small compression spring assortment` |
| PTFE (teflon) traka ili folija **0,5 mm — 1 komad** (klizna podloga na magnetu) | `PTFE teflon traka 0.5mm`; `PTFE sheet 0.5mm` |

## 4. Senzori za detekciju podizanja figure

| Stvar i količina | Predlog za pretragu |
|---|---|
| Digitalni unipolarni Hall senzor: **DRV5032** (SOT-23, varijanta A) ili **A3144/AH3144** (varijanta B) **— 100 komada** | `DRV5032 unipolar Hall switch`; `A3144 Hall senzor digitalni`; `AH3144 Hall effect sensor` |
| Alternativni analogni Hall senzor **SS49E** | `SS49E analogni Hall senzor` |
| Registar pomeranja **74HC165 — 12 komada** | `74HC165 parallel in shift register`; `74HC165 registar pomeranja` |
| Otpornici **10 kΩ — 100 komada** | `otpornik 10k ohm`; `10k resistor` |
| Kondenzatori **100 nF — 30 komada** | `keramički kondenzator 100nF`; `100nF ceramic capacitor` |

## 5. LED osvetljenje polja

| Stvar i količina | Predlog za pretragu |
|---|---|
| Adresabilne LED diode **WS2812B 5050** (varijanta A) ili pojedinačni moduli **WS2812B/SK6812** (varijanta B) **— 100 komada** | `WS2812B 5050 LED`; `WS2812B pojedinačni LED modul`; `SK6812 addressable LED module` |
| Pretvarač logičkog nivoa **74AHCT125 — 1 komad** | `74AHCT125 level shifter modul`; `74AHCT125 DIP chip` |
| Otpornik **330 Ω — 1 komad** | `otpornik 330 ohm 1/4W` |
| Kondenzator **1000 µF — 1 komad** | `elektrolitski kondenzator 1000uF`; proveri napon, npr. **10 V ili više** |

## 6. Kontroler, napajanje i povezivanje

| Stvar i količina | Predlog za pretragu |
|---|---|
| Razvojna ploča **ESP32-S3 DevKitC-1** sa nativnim USB-om ili **ESP32-DevKitC — 1 komad** | `ESP32-S3 DevKitC-1`; `ESP32 DevKitC development board` |
| DC napajanje **12 V, najmanje 5 A — 1 komad** | `12V 5A DC napajanje`; `12V 5A power supply adapter` |
| Silazni DC-DC pretvarač **12 V na 5 V, najmanje 5 A — 1 komad** | `buck converter 12V to 5V 5A`; `DC-DC step down 12V 5V 5A` |
| DC barrel priključak — **1 komad** | `DC barrel jack panel mount 5.5x2.1mm` |
| Preklopni prekidač — **1 komad** | `rocker switch prekidač panel mount` |
| Osigurač **T4A (spori)** i držač osigurača — **1 komplet** | `inline fuse holder DC osigurač držač`; `osigurač T4A 5x20` |
| Otpornici **100 kΩ i 22 kΩ — po 1 komad** (merenje napona od 12 V) | `otpornik 100k`; `otpornik 22k` |
| Prilagođena PCB ploča: **12 pločica 2 × 4 polja (90 × 180 mm, 1,0 mm, SMD)** ili perforirana pločica — **1 komplet** | `custom PCB 1.0mm SMD assembly`; `perforirana PCB pločica prototipska` |
| JST-XH konektori, žice **22–26 AWG**, Dupont kablovi i termoskupljajuće bužire — **1 komplet** | `JST-XH konektori set`; `22 AWG wire kit`; `Dupont jumper wires set`; `termoskupljajuće bužire set` |
| USB kabl za povezivanje sa računarom — **1 komad** | `USB kabl za ESP32-S3 DevKitC-1`; proveri tip priključka na izabranoj ploči |
