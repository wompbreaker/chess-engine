# Smart Board — Architecture and Detailed Design

Status: **design only, not implemented.** This belongs to phase 13 in [plan.md](plan.md).

This document describes a self-moving chess board that works without any mechanism above the
playing surface:

- An electromagnet on an XY carriage **under** the board slides the engine's pieces.
- Hall sensors detect when a piece is lifted.
- LEDs show the legal moves for the lifted piece.
- An ESP32 drives the hardware.
- A host PC runs the engine and all the chess logic.

The goal is to give enough detail to build the hardware and write the ESP32 firmware without
reading the host code. Part names are in English; Serbian names are added in parentheses where
they help when searching for parts.

Values marked **(proposal)** are starting points. Revise them once the PCB is designed or the
one-square prototype has been tested.

---

## Table of contents

1. [Overview and requirements](#1-overview-and-requirements)
2. [System architecture](#2-system-architecture)
3. [Mechanical design](#3-mechanical-design)
4. [Electrical design](#4-electrical-design)
5. [Sensor and LED matrix](#5-sensor-and-led-matrix)
6. [Firmware architecture](#6-firmware-architecture)
7. [Serial protocol](#7-serial-protocol)
8. [Host software design](#8-host-software-design)
9. [Calibration, testing and bring-up](#9-calibration-testing-and-bring-up)
10. [Failure modes and safety](#10-failure-modes-and-safety)
11. [Open questions and decisions](#11-open-questions-and-decisions)

---

## 1. Overview and requirements

### What it does

- The human plays a move by lifting and placing pieces normally:
  - When a piece is lifted, its legal target squares light up.
  - Illegal placements are flagged.
- The engine's move is executed by sliding pieces with the hidden magnet. This includes:
  - captures, with the captured piece moved to a graveyard on the board edge
  - castling
  - en passant
  - promotion, when a spare piece is available in the graveyard
- After every move the board checks its occupancy against the expected position. If they differ, it
  guides the human to restore it.

### What it does not do

- It cannot identify pieces. Sensors only detect whether a square is occupied, so the host tracks
  which piece is where from the game history.
- It never lifts a piece, and nothing is mounted above the board.
- It does not reset the board on its own after a game. This is possible later; see
  [section 11](#11-open-questions-and-decisions).

### Requirements

| ID | Requirement | Target |
|----|-------------|--------|
| R1 | Time from lifting a piece to the LEDs lighting up | < 50 ms |
| R2 | Engine non-capture move, start to finish | < 5 s typical |
| R3 | Engine capture (two slides) | < 12 s typical |
| R4 | Final piece position error | ≤ ±2 mm from square centre |
| R5 | Graveyard capacity | 16 slots per colour |
| R6 | Noise | Quiet indoor use (TMC2209 StealthChop) |
| R7 | Host/board coupling | USB serial only; the board firmware knows no chess rules |
| R8 | Fail-safe | The magnet turns off on any fault, disconnect or timeout |

---

## 2. System architecture

### Responsibilities

The **host is the brain** and the **board just executes commands**:

- The host owns the chess rules, the game state, path planning and all decisions.
- The ESP32 executes primitive commands: slide along these waypoints, set these LEDs, report
  sensor changes.

Because of this split:

- The firmware stays small and needs no updates when the chess logic changes.
- The full host logic can be tested in CI against a simulator.

```mermaid
flowchart LR
    subgraph HOST["Host PC"]
        ENG["Engine (UCI)<br/>Python now, C++ later"]
        CTRL["GameController<br/>rules, clocks, PGN"]
        SBB["SmartBoardBackend<br/>lift/place state machine<br/>path planner"]
        ENG <-->|"UCI stdin/stdout"| CTRL
        CTRL <--> SBB
    end

    subgraph BOARD["Smart board"]
        ESP["ESP32-S3<br/>firmware"]
        MOT["CoreXY carriage<br/>2x NEMA17 + TMC2209"]
        LIFT["Magnet lifter<br/>MG90S servo"]
        MAG["Electromagnet<br/>12 V, MOSFET"]
        SEN["96 Hall sensors<br/>12x 74HC165"]
        LED["96 WS2812B LEDs"]
        PWR["12 V PSU<br/>buck to 5 V"]
        ESP --> MOT
        ESP --> LIFT
        ESP --> MAG
        SEN -->|"SPI"| ESP
        ESP -->|"RMT data"| LED
        PWR --> MOT
        PWR --> MAG
        PWR --> LED
        PWR --> LIFT
    end

    SBB <-->|"USB CDC serial<br/>line-based ASCII"| ESP
```

### Subsystems

| Subsystem | Purpose | Key parts |
|-----------|---------|-----------|
| Motion | Moves the carriage under the board | CoreXY frame, 2× NEMA 17, 2× TMC2209, GT2 belts |
| Magnet | Grips a piece through the board | 12 V holding electromagnet (elektromagnet), MOSFET, flyback diode |
| Lifter | Raises the magnet for sliding and lowers it for travelling empty | MG90S servo, spring-loaded slide, PTFE glide pad |
| Sensing | Reports which cells are occupied | 96 Hall switches (Holov senzor), 12× 74HC165 shift registers |
| Lighting | Highlights cells | 96 WS2812B LEDs, 74AHCT125 level shifter |
| Controller | Runs the firmware and the USB link | ESP32-S3 DevKitC-1 |
| Power | 12 V and 5 V rails | 12 V ≥5 A PSU (napajanje), 12→5 V buck converter |

---

## 3. Mechanical design

### 3.1 Layout and dimensions

The board is a grid of **12 × 8 cells** of 45 mm:

- **8 × 8 playing squares** in the middle.
- **2 graveyard columns on each side**. Each colour can lose up to 15 pieces, and promoted pawns
  also go to the graveyard, so a single column of 8 is not enough.

| | Columns x | Contents |
|---|---|---|
| White graveyard | 0, 1 | Captured white pieces (16 slots) |
| Playing area | 2 … 9 | Files a … h |
| Black graveyard | 10, 11 | Captured black pieces (16 slots) |

Rows y = 0 … 7 are ranks 1 … 8. White sits at the y = 0 edge, which is the front of the board.

```
 y\x   0   1 | 2   3   4   5   6   7   8   9 | 10  11
  7   W   W  | a8  b8  c8  d8  e8  f8  g8  h8 | B   B
  ...        |              ...              |
  0   W   W  | a1  b1  c1  d1  e1  f1  g1  h1 | B   B
      white      playing area (8 x 8)           black
      graveyard                                 graveyard
```

The graveyard columns are visually separated by a painted or engraved divider line but sit on the
same 45 mm grid, so the carriage handles them exactly like squares.

| Dimension | Value |
|-----------|-------|
| Cell (square) size | 45 mm |
| Active area (12 × 8 cells) | 540 × 360 mm |
| Carriage travel needed | 540 × 360 mm (plus about 10 mm overtravel each side) |
| Frame outer (2020 extrusion) | about 660 × 500 mm **(proposal)** |
| Top sheet | Cut to the frame outer size, about 660 × 500 mm |
| Height | about 90–110 mm (frame + carriage + lifter + electronics) |

### 3.2 Coordinate system

All motion uses a **half-cell grid** with a pitch of 22.5 mm:

- `X = 0 … 24`, `Y = 0 … 16`, with the origin at the outer front-left corner of the white
  graveyard.
- A cell centre is at `(2x + 1, 2y + 1)`.
- The lines between cells are at even coordinates. Corners where those lines cross are
  `(even, even)`.
- Square ↔ cell: `cell = y * 12 + x`, and for a chess square `x = file + 2`, `y = rank`, where
  file and rank count from 0. Examples: a1 = cell 2, e4 = cell 42, h8 = cell 93.

The firmware converts half-cell units to millimetres using calibrated values for the origin and
pitch ([section 9.2](#92-calibration)). That makes up for belt stretch and imperfect assembly.

### 3.3 Layer stack and magnet gap

The pull through the board falls off steeply with distance, so the **gap from the piece magnet to
the electromagnet face** is the most important dimension in the design. The target is **≤ 6 mm**.

The board surface is a **laminated panel** made of three layers:

1. The top sheet.
2. A 3D-printed spacer grid that fills the space between the components.
3. The PCB tiles.

The three layers are glued together. Gluing them makes the panel much stiffer than any single
layer, which matters because it can only be supported around the frame perimeter. The carriage
has to reach every point underneath, so there can be no posts under the playing area.

```mermaid
flowchart TB
    P["Piece: magnet 10x3 mm N52, south pole down, flush with base"]
    F["Felt pad (filc) 1.0 mm or PTFE tape 0.2 mm"]
    T["Top sheet: 1.5 mm acrylic (pleksiglas), printed or vinyl squares"]
    C["Component layer 1.6 mm: SMD Hall sensors + WS2812B, printed spacer grid"]
    B["PCB tiles 1.0 mm FR4, SMD only, flat underside"]
    G["PTFE glide pad 0.5 mm, pressed up by spring"]
    E["Electromagnet face, north pole up"]
    P --> F --> T --> C --> B --> G --> E
```

| Layer | Variant A: custom SMD PCB (recommended) | Variant B: perfboard + modules |
|-------|----------------------------------------|--------------------------------|
| Felt pad | 1.0 | 1.0 |
| Top sheet | 1.5 | 2.0 |
| Component layer | 1.6 (WS2812B-5050, SOT-23 Hall) | 3.5 (WS2812B breakout modules, TO-92 Hall) |
| PCB | 1.0 | 1.6 |
| Clearance / glide pad | 0.5 (sprung pad in contact) | 1.0 (no contact on a rough solder side) |
| **Total gap** | **5.6 mm** ✓ | **9.1 mm** ✗ |

- **Variant A** meets the target with the P20/15 electromagnet. Replacing the felt with PTFE tape
  brings it down to about 4.8 mm.
- **Variant B** is cheaper in parts but needs a stronger electromagnet (P25/20 or P30/22) and
  12×4 mm piece magnets. Whether that works can only be confirmed with the drag test
  ([section 9.1](#91-bring-up-order), step 8).

A sprung glide pad keeps the gap constant even if the panel sags a little. When the lifter raises
the magnet, a light spring presses the PTFE pad against the underside of the panel, so the
magnet face follows the panel instead of keeping a fixed height. This only works if the underside
is flat, which is why Variant A uses SMD parts on the top side only.

### 3.4 Piece design (3D printed)

| Parameter | Value | Reason |
|-----------|-------|--------|
| Base diameter | **19 mm recommended, 21 mm maximum** | See the clearance rule below |
| Magnet | 10×3 mm N52 disc (neodijumski magnet), **south pole down**, glued flush in a pocket in the base | Unipolar Hall sensors respond to south; the electromagnet attracts with its north pole up |
| Weight | Steel washer or nut in the base, 15–25 g total | Stability and sliding consistency |
| Height | King ≤ about 50 mm | A narrow base needs a low centre of gravity |
| Felt pad | Ø 18 mm, 1 mm thick, self-adhesive | Covers the magnet, quiet, low friction |
| Spares | 1 extra queen per colour | Used for promotions when the graveyard has no queen |

**Clearance rule.** A sliding piece can pass between two other pieces along the line between their
squares, which is 22.5 mm from each of their centres. To pass without touching, the radius of the
moving piece plus the radius of the stationary piece must be less than 22.5 mm. With 19 mm bases
that leaves a 3.5 mm margin, which covers the few millimetres pieces are usually off-centre when
placed by hand. With 21 mm bases the margin is only 1.5 mm.

**Polarity check.** Glue every magnet the same way up. Before gluing, mark the south pole with a
compass or a Hall sensor and test it.

### 3.5 CoreXY carriage

```
   M_A (back-left)                       M_B (back-right)
     ┌──────────────── belt A ──────────────┐
     │   ┌──────────── belt B ──────────┐   │
     │   │                              │   │
     │   │      ┌────── X gantry ──────┐│   │
     │   │      │       [carriage]     ││   │
     │   │      └──────────────────────┘│   │
     │   │   Y rail (left)    Y rail (right)│
     └───┴──────── idlers (front) ──────┴───┘
```

- **Kinematics:** `A = X + Y` and `B = X − Y`, both in millimetres. Movement along one axis uses
  both motors with identical step counts. A 45° diagonal uses **only one motor**.
  - The path planner only produces axis-aligned and 45° segments.
  - Because of that, the firmware never needs general coordinated interpolation: it starts two
    identical motion profiles together, or runs one motor.
- **Resolution:** GT2 belt with 20-tooth pulleys gives 40 mm per revolution. 200 steps × 16
  microsteps = 3200 steps/rev, which is **80 steps/mm**.
- **Frame:** 2020 V-slot extrusion. The motors sit at the two back corners, the idlers at the two
  front corners, and the X gantry rides on V-wheels.
- **Homing:** endstops at X-min and Y-min, in the front-left corner. Sensorless homing with TMC2209
  StallGuard can replace them later.
- **Lifter:**
  - The electromagnet is mounted on a vertical printed slide on the carriage.
  - An MG90S servo with a cam pushes the slide up. When it is up, a light compression spring
    (opruga) presses the glide pad against the panel.
  - **Down position:** at least 8 mm below the panel. At that distance the unpowered iron core no
    longer pulls on piece magnets.
  - This matters because, without the lifter, the iron core would drag pieces even when the
    magnet is switched off.
- **Cable management:** a flexible cable chain or loose loops for the magnet and servo wires (4
  wires). Nothing else rides on the carriage.

### 3.6 Graveyard

- Slot order for each colour: the **inner column first** (x = 1 for White, x = 10 for Black), from
  rank 1 up to rank 8, then the outer column.
- A slot in the outer column is reached along the line between the two graveyard columns.
- Each slot has a sensor and an LED, so the board always knows which slots are free and can show
  the human where to put a captured piece.
- The host remembers what type of piece is in each slot. It uses this to fetch a captured queen
  back for a promotion.

---

## 4. Electrical design

### 4.1 Power tree

```mermaid
flowchart LR
    PSU["12 V DC PSU, at least 5 A"] --> FUSE["Fuse T4A + rocker switch"]
    FUSE --> V12["12 V rail"]
    V12 --> DRV["2x TMC2209 VM<br/>(100 uF each)"]
    V12 --> MAGC["Electromagnet via MOSFET"]
    V12 --> BUCK["Buck 12 to 5 V, at least 5 A"]
    V12 --> SENSE["Divider 100k/22k<br/>to ESP32 ADC"]
    BUCK --> V5["5 V rail (1000 uF)"]
    V5 --> LEDS["96x WS2812B"]
    V5 --> SERVO["MG90S servo"]
    V5 --> LS["74AHCT125"]
    USB["Host USB"] --> ESP["ESP32-S3 DevKitC-1"]
    ESP --> V33["3.3 V from the DevKit regulator"]
    V33 --> TILES["Tiles: 74HC165 + Hall sensors"]
    V33 --> VIO["TMC2209 VIO"]
```

- **The ESP32 is powered only from USB.** Do not connect the buck's 5 V to the DevKit's 5V pin;
  that avoids back-feeding the host's USB port. All grounds are joined at one point.
- If the 12 V supply is off, the ESP32 stays connected. It notices through the 12 V sense divider
  and reports `FAULT E_NO_POWER`.

### 4.2 Current budget

| Rail | Load | Typical | Worst case |
|------|------|---------|------------|
| 5 V | 96 LEDs at a global brightness cap of 64/255 | 0.3 A (about 20 lit) | 1.45 A (all white) |
| 5 V | MG90S servo | 0.1 A | 0.7 A (stall) |
| 5 V | 74AHCT125, misc | 0.01 A | 0.05 A |
| 5 V | *(Variant B only)* 96× A3144 at about 4.4 mA | 0.42 A | 0.42 A |
| **5 V total** | | **0.4–0.8 A** | **2.6 A** |
| 12 V | 2× steppers (0.8 A RMS coil current) | 0.6 A | 1.2 A |
| 12 V | Electromagnet P20/15 (check its datasheet) | 0 / 0.3 A | 0.3 A |
| 12 V | Buck input (5 V load / 0.9 efficiency) | 0.3 A | 1.2 A |
| **12 V total** | | **≈ 1 A** | **≈ 2.7 A** |

The 12 V 5 A supply has about 2× headroom. The fuse is **T4A** (slow-blow).

### 4.3 Wiring by subsystem

**Steppers.** Use two TMC2209 StepStick modules on a carrier board.

| Signal | Connection |
|--------|------------|
| VM | 12 V, with a 100 µF / 25 V electrolytic capacitor right at the module |
| VIO | 3.3 V |
| STEP / DIR | One pair per driver to the ESP32 |
| EN | Shared, active low |
| PDN_UART | Both drivers on one single-wire UART. ESP32 TX connects through a 1 kΩ resistor; RX connects directly. Addresses are set with MS1/MS2: driver A = 0, driver B = 1 |
| Microstepping | 16, set over UART. StealthChop on, run current 0.8 A, hold current 0.4 A |

**Electromagnet.**

- Use a logic-level N-MOSFET module rated for a 3.3 V gate (IRLZ44N class) on the low side.
- Gate: an ESP32 PWM pin through 100 Ω, with a 100 kΩ pull-down so the magnet stays **off** during
  boot.
- Flyback diode (1N5819) across the coil: cathode to +12 V.
- Two-wire run to the carriage.

**Polarity:** when energised, the top face must be **north**. If the drag test pushes the piece
away instead of pulling it, swap the coil leads *at the coil*. That keeps the diode orientation
correct.

**Servo.** 5 V from the buck, GND, and the signal straight from the ESP32 (3.3 V PWM works with
the MG90S).

**LED data.** ESP32 → 74AHCT125 (powered from 5 V, /OE tied to GND) → 330 Ω → tile 0 DIN. Put
1000 µF across 5 V at the point where power enters the LED chain.

**Shift registers.** All 12 tiles share CLK and SH/LD (latch), with 100 Ω series resistors at the
ESP32 end. Serial data runs from tile *k+1* QH to tile *k* SER (DS), and tile 0 QH goes to the
ESP32 MISO pin. CLK INH is tied to GND on each tile.

**12 V sense.** 100 kΩ from 12 V to the ADC pin and 22 kΩ from the ADC pin to GND. That gives
2.16 V at 12 V. Add a 100 nF capacitor at the ADC pin.

### 4.4 ESP32-S3 pin map (proposal)

Pins to avoid:

- Strapping pins: GPIO 0, 3, 45, 46.
- Native USB: GPIO 19, 20.
- Flash and PSRAM: GPIO 26–32, and GPIO 33–37 on octal-PSRAM modules.

| GPIO | Function | Notes |
|------|----------|-------|
| 4 | Stepper A STEP | |
| 5 | Stepper A DIR | |
| 6 | Stepper B STEP | |
| 7 | Stepper B DIR | |
| 15 | Stepper EN (both) | Active low; 10 kΩ pull-up so the motors stay disabled at boot |
| 17 | TMC UART TX | Through 1 kΩ to PDN_UART |
| 18 | TMC UART RX | |
| 8 | Endstop X-min | Input with pull-up; switch to GND (NC wiring preferred) |
| 9 | Endstop Y-min | Same as X-min |
| 10 | Magnet MOSFET gate | LEDC PWM, 100 kΩ pull-down |
| 11 | Lifter servo | LEDC 50 Hz |
| 12 | 74HC165 CLK | SPI2 SCK |
| 13 | 74HC165 data in | SPI2 MISO, from tile 0 QH |
| 14 | 74HC165 SH/LD | GPIO pulse low to latch |
| 16 | LED data | RMT → 74AHCT125 |
| 2 | 12 V sense | ADC1 channel 1 |
| 21, 41, 42 | Optional buttons (resign, draw, menu) | Input pull-up |
| 38 | Optional buzzer | |
| 39, 40 | Optional OLED I²C SDA / SCL | SSD1306 |

---

## 5. Sensor and LED matrix

### 5.1 Tiles

There are **12 identical tiles**. Each covers 2 × 4 cells (90 × 180 mm) and carries:

- 8 Hall sensors, one at each cell centre, right under the piece magnet.
- 8 WS2812B LEDs. Each is offset 15 mm from its cell centre toward the cell's front-left corner,
  so it is visible beside a 19–21 mm piece base and away from the routing lines.
- 1× 74HC165 and decoupling capacitors (100 nF per IC, plus 10 µF per tile on 5 V).
- Edge solder pads for tile-to-tile links. Ordinary connectors are too tall for the 1.6 mm
  component layer. The links are short flat wire bridges laid in channels in the spacer grid.

Sensor choice:

| Variant | Hall sensor | Supply | Output |
|---------|-------------|--------|--------|
| A (custom PCB) | DRV5032, unipolar south-sensitive or omnipolar, SOT-23 | 3.3 V | Push-pull, or open-drain with a 10 kΩ pull-up depending on the variant |
| B (perfboard) | A3144 / AH3144E, TO-92 | 5 V | Open collector with a 10 kΩ pull-up to **3.3 V** |

The sensor outputs are active low. The firmware inverts them, so **bit = 1 means occupied**.

The LEDs shine up through the top sheet. Leave a translucent window (svetlopropusni prozor) in
the printed or vinyl square pattern above each LED.

### 5.2 Chain order and cell mapping

The tiles form a 6 × 2 arrangement, with tile column `tc = x // 2` and tile row `tr = y // 4`.
They are chained in a **serpentine** starting at the front-left corner next to the main board:

```
 tile row 1 (y 4-7):  k=11  k=10  k=9  k=8  k=7  k=6      <- tiles rotated 180 deg
 tile row 0 (y 0-3):  k=0   k=1   k=2  k=3  k=4  k=5      ->
                      ^ ESP32 / main board
```

The tiles in row 1 are mounted **rotated 180°**. All tiles are identical, so each one's input edge
faces the previous tile.

On a tile, local input `Di` (and LED `Li`) sits at local position `lx = i // 4`, `ly = i % 4`.
Mapping from a cell to its chain position:

```python
def chain_position(x: int, y: int) -> tuple[int, int]:
    """Return (tile k, input bit i) for cell (x, y)."""
    tc, tr = x // 2, y // 4
    k = tc if tr == 0 else 11 - tc
    lx, ly = x % 2, y % 4
    if tr == 1:  # rotated tile
        lx, ly = 1 - lx, 3 - ly
    return k, lx * 4 + ly
```

- The LED chain uses the same order: LED index `8k + i` lights the same cell as tile `k`, input
  `i`. Route each tile's LED data in `L0 … L7` order.
- The firmware builds a 96-entry lookup table from this function at boot. The protocol only ever
  uses **cell numbers**.

### 5.3 Scan timing

- **Read:**
  1. Pulse SH/LD low for 1 µs to latch all 96 inputs.
  2. Read 12 bytes over SPI at 1 MHz, which takes about 100 µs. The first byte is tile 0, and the
     MSB of each byte is `D7`.
- **Rate:** 200 Hz, one scan every 5 ms, which uses about 2% of one core.
- **Debounce:** a cell's state changes only after **3 identical consecutive scans** (15 ms). This
  filters out a hand brushing a piece.
- **Latency:** lift → debounced (15 ms) → serial (< 1 ms) → host (< 5 ms) → LED frame (96 LEDs
  × 30 µs ≈ 3 ms). That is about **25 ms**, which meets R1.

### 5.4 LED colour meanings

| Colour | Meaning |
|--------|---------|
| Blue | Lifted or selected piece (origin square) |
| Green | Legal empty target |
| Red | Legal capture target, or the piece to be removed |
| Yellow | Engine's last move (from + to); promotion square waiting for a piece |
| Amber, blinking | Graveyard slot to put a captured piece in |
| Red, blinking | Error: a square that should be empty |
| Blue, blinking | Error: a square that should be occupied |
| White, dim | Startup / waiting for the host |

The host sends named colours. The firmware applies the global brightness cap.

---

## 6. Firmware architecture

The firmware itself lives outside this repo. This section is its specification.

### 6.1 Platform and tasks

- Arduino-ESP32 core on FreeRTOS, or ESP-IDF.
- Step generation with a hardware-timed library, e.g. **FastAccelStepper** (supports the ESP32-S3).

| Task | Core | Priority | Job |
|------|------|----------|-----|
| `serial` | 0 | Medium | Read USB-CDC lines; parse; push to the command queue; write replies and events from the output queue |
| `scan` | 0 | High | 200 Hz scan, debounce, emit `LIFT`/`PLACE` (unless muted), keep the occupancy bitmap |
| `led` | 0 | Low | Render the LED frame on change and at 4 Hz for blinking |
| `executor` | 1 | High | Run motion commands (`HOME`, `MOVE`, `GOTO`): plan segments, drive the steppers, magnet and lifter |
| `supervisor` | 0 | Highest | Watchdogs: magnet on-time, host heartbeat, 12 V sense, stall flags; forces the safe state |

Non-motion commands (`LED`, `SCAN`, `STATUS`, `CFG`) are answered straight from the `serial` task.
Only one motion command runs at a time; a second one gets `ERR E_BUSY`.

### 6.2 States

```mermaid
stateDiagram-v2
    [*] --> BOOT
    BOOT --> WAIT_HOST: init ok, magnet off, motors disabled
    WAIT_HOST --> UNHOMED: HELLO received
    UNHOMED --> HOMING: HOME
    HOMING --> IDLE: both endstops found
    HOMING --> FAULT: timeout / endstop never hit
    IDLE --> MOVING: MOVE or GOTO
    MOVING --> IDLE: DONE
    MOVING --> FAULT: stall / magnet timeout / no 12 V
    IDLE --> FAULT: no 12 V
    FAULT --> UNHOMED: RESET
    IDLE --> WAIT_HOST: heartbeat timeout
    MOVING --> WAIT_HOST: heartbeat timeout (abort, magnet off)
    UNHOMED --> WAIT_HOST: heartbeat timeout
```

**Safe state**, entered on any FAULT or heartbeat timeout:

1. Magnet off.
2. Lifter down.
3. Motion stopped.
4. Motors disabled.
5. LEDs dim white, blinking.

Leaving FAULT always requires re-homing, because position can't be trusted after a fault.

### 6.3 Executing `MOVE`

```mermaid
sequenceDiagram
    participant X as executor
    participant S as scan
    X->>S: mute events
    X->>X: lifter DOWN, travel to waypoint 0 (diagonal + straight)
    X->>X: lifter UP (wait 200 ms), magnet ON (settle 150 ms)
    loop each waypoint
        X->>X: slide segment at slide speed/accel
    end
    X->>X: magnet OFF (wait 100 ms), lifter DOWN (wait 200 ms)
    X->>S: force a fresh scan, rebase debounce state
    S-->>X: occupancy
    X->>S: unmute events
    X-->>X: send DONE id occupancy
```

- **Empty travel**, with the lifter down, can take any route. It is split into one 45° segment
  plus one axis-aligned segment.
- **Sliding segments** between waypoints must each be axis-aligned or 45° diagonal. Otherwise the
  whole command is rejected with `E_ARGS` before anything moves.
- **Default motion settings (proposal)**, tunable through `CFG`:

  | Setting | Value |
  |---------|-------|
  | Travel speed | 150 mm/s |
  | Travel acceleration | 1000 mm/s² |
  | Slide speed | 80 mm/s |
  | Slide acceleration | 400 mm/s² (too high and the piece lags or is dropped) |
  | Optional centring wiggle | ±2 mm at the destination, `wiggle=0` by default |

- **Magnet duty limit:** the supervisor forces the magnet off if it has been on continuously for
  more than **20 s**, and sends `FAULT E_MAG_TIMEOUT`.

### 6.4 Homing

1. Lifter down and magnet off. Enable the motors.
2. Move −X at 20 mm/s until the X-min switch triggers, then back off 3 mm and re-approach at
   5 mm/s.
3. Do the same along −Y.
4. Set the position to the calibrated home offset (`CFG home_x`, `home_y`), relative to grid
   origin (0, 0).
5. If a switch doesn't trigger within 600 mm of travel, report `E_HOMING_FAILED`.

### 6.5 Persistent configuration (NVS)

| Key | Meaning | Default |
|-----|---------|---------|
| `home_x`, `home_y` | Grid origin relative to the homed position (mm) | −10.0, −10.0 |
| `pitch_x`, `pitch_y` | mm per half-cell | 22.5, 22.5 |
| `steps_mm` | Steps per mm | 80 |
| `v_travel`, `a_travel` | Travel speed and acceleration | 150, 1000 |
| `v_slide`, `a_slide` | Slide speed and acceleration | 80, 400 |
| `servo_up`, `servo_down` | Servo pulse in µs | 1900, 1100 |
| `mag_pwm_hold` | Magnet PWM duty after 300 ms, to reduce heating (0–255) | 255 |
| `bright` | Global LED brightness cap | 64 |
| `heartbeat_ms` | Host timeout | 5000 |

---

## 7. Serial protocol

**Protocol version 1.**

### 7.1 Transport and framing

- USB-CDC. The baud rate is ignored by the native USB but set it to 115200 for USB-UART bridges.
- ASCII lines ending in `\n`; `\r` is ignored. A line is at most 256 bytes. Tokens are separated by
  single spaces and are case-sensitive.
- **Host → board:** `<id> <COMMAND> [args...]`, where `id` is an integer from 1 to 65535 chosen by
  the host and unique among commands still in flight.
- **Board → host:**
  - Replies start with `OK`, `ERR` or `DONE` followed by the command's `id`.
  - Unsolicited events (`READY`, `LIFT`, `PLACE`, `FAULT`, `LOG`) have no id.
- Every command gets exactly one `OK <id>` or `ERR <id>` within 100 ms. Motion commands then send
  exactly one `DONE <id>` or `ERR <id>` when they finish.

**Data types:**

| Type | Format |
|------|--------|
| `cell` | Decimal 0–95, `cell = y * 12 + x` ([section 3.2](#32-coordinate-system)) |
| `cells` | Comma-separated list (`18,42`) or `ALL` |
| `pt` | Half-cell point `X,Y`, integers with X 0–24 and Y 0–16 |
| `occ` | 24 hex digits (uppercase) holding a 96-bit bitmap. Bit *n* = cell *n*. The most significant digit comes first, so cell 95 is the leftmost bit |
| `colour` | `OFF GREEN RED BLUE YELLOW AMBER WHITE`, with an optional `:BLINK` suffix |

### 7.2 Commands (host → board)

| Command | Args | Reply | Description |
|---------|------|-------|-------------|
| `HELLO` | `<proto>` | `OK id <proto> <fw> <cells>` | Handshake; `ERR E_PROTO` if the version is unsupported |
| `PING` | — | `OK id` | Heartbeat. The host sends one at least every 1 s while connected |
| `STATUS` | — | `OK id state=<S> homed=<0/1> v12=<V> mag=<0/1> pos=<X>,<Y>` | Diagnostics |
| `SCAN` | — | `OK id <occ>` | Current debounced occupancy |
| `LED` | `<cells> <colour>` | `OK id` | Set the colour of those cells; other cells are unchanged |
| `LEDCLR` | — | `OK id` | All LEDs off |
| `HOME` | — | `OK id`, later `DONE id` | Home the axes |
| `MOVE` | `<pt> <pt> [<pt>...]` | `OK id`, later `DONE id <occ>` | Slide the piece from the first point along the waypoints to the last point |
| `GOTO` | `<pt>` | `OK id`, later `DONE id <occ>` | Move the carriage with the lifter down (testing and calibration) |
| `MAG` | `ON` or `OFF` | `OK id` | Manual magnet control. Only allowed in IDLE; the duty watchdog still applies |
| `LIFTER` | `UP` or `DOWN` | `OK id` | Manual lifter control; only in IDLE |
| `STOP` | — | `OK id` | Emergency stop: safe state, then FAULT `E_STOPPED` |
| `RESET` | — | `OK id` | FAULT → UNHOMED |
| `CFG` | `<key> <value>` | `OK id` | Set and persist a config value |
| `CFG?` | `[<key>]` | `OK id key=value ...` | Read config |

### 7.3 Events and replies (board → host)

| Message | Description |
|---------|-------------|
| `READY <proto> <fw>` | Sent once when the USB connection opens and after every reboot |
| `OK <id> [data]` | Command accepted (and finished, for non-motion commands) |
| `DONE <id> [data]` | Motion command finished |
| `ERR <id> <code> [text]` | Command rejected or failed |
| `LIFT <cell>` | A cell changed from occupied to empty (debounced, not sent during motion) |
| `PLACE <cell>` | A cell changed from empty to occupied |
| `FAULT <code> [text]` | Entered the FAULT state |
| `LOG <text>` | Free-form debug output; the host logs it and otherwise ignores it |

### 7.4 Error codes

| Code | Meaning |
|------|---------|
| `E_PARSE` | Line could not be parsed |
| `E_UNKNOWN` | Unknown command |
| `E_ARGS` | Wrong arguments, out of range, or a slide segment that is neither axis-aligned nor 45° |
| `E_PROTO` | Unsupported protocol version |
| `E_BUSY` | A motion command is already running |
| `E_STATE` | Command not allowed in the current state (e.g. `MOVE` while UNHOMED) |
| `E_HOMING_FAILED` | An endstop was not found |
| `E_STALL` | Stall detected (TMC2209 DIAG, optional) |
| `E_MAG_TIMEOUT` | Magnet on for longer than the duty limit |
| `E_NO_POWER` | 12 V missing |
| `E_STOPPED` | `STOP` received |
| `E_HEARTBEAT` | Host went silent (reported in the next `READY`/`STATUS`) |

### 7.5 Examples

Start position occupancy (ranks 1, 2, 7, 8 full; graveyards empty):

```
3FC3FC0000000000003FC3FC
```

The same position after a human plays e2-e4 (cell 18 → cell 42):

```
3FC3FC0000000400003BC3FC
```

### 7.6 Sequences

**Startup**

```mermaid
sequenceDiagram
    participant H as Host
    participant B as Board
    B->>H: READY 1 0.1.0
    H->>B: 1 HELLO 1
    B->>H: OK 1 1 0.1.0 96
    H->>B: 2 HOME
    B->>H: OK 2
    B->>H: DONE 2
    H->>B: 3 SCAN
    B->>H: OK 3 3FC3FC0000000000003FC3FC
    Note over H: matches the start position, game can begin
```

**Human move with capture (own piece lifted first)**

```mermaid
sequenceDiagram
    participant H as Host
    participant B as Board
    B->>H: LIFT 42
    H->>B: 10 LED 42 BLUE
    H->>B: 11 LED 54 GREEN
    H->>B: 12 LED 55 RED
    B->>H: LIFT 55
    Note over H: opponent piece on a legal capture square lifted
    B->>H: PLACE 55
    Note over H: move e4xf5 complete, ask for graveyard placement
    H->>B: 13 LEDCLR
    H->>B: 14 LED 10 AMBER:BLINK
    B->>H: PLACE 10
    H->>B: 15 LEDCLR
    Note over H: send the move to the engine
```

**Engine capture**

```mermaid
sequenceDiagram
    participant H as Host
    participant B as Board
    Note over H: engine plays Nf6xe4, white pawn on e4 to the white graveyard
    H->>B: 20 MOVE 13,7 12,6 4,6 4,2 3,1
    B->>H: OK 20
    B->>H: DONE 20 (occ)
    Note over H: occ matches the expected position
    H->>B: 21 MOVE 15,11 14,10 14,8 13,7
    B->>H: OK 21
    B->>H: DONE 21 (occ)
    H->>B: 22 LED 67,42 YELLOW
```

**Resync after a mismatch**

```mermaid
sequenceDiagram
    participant H as Host
    participant B as Board
    B->>H: DONE 30 (occ differs at cell 43)
    H->>B: 31 LED 43 RED:BLINK
    Note over H: screen: "Remove the piece on f4"
    B->>H: LIFT 43
    H->>B: 32 SCAN
    B->>H: OK 32 (occ matches)
    H->>B: 33 LEDCLR
```

(The waypoints in these diagrams are illustrative; the planner in [section 8.3](#83-path-planner)
produces the real ones.)

---

## 8. Host software design

The host code lives in the package `src/controller/smartboard/` (phase 13). Everything below the
transport is pure Python with no I/O, so it is fully testable.

### 8.1 Modules

| Module | Job |
|--------|-----|
| `geometry.py` | Cells, half-cell points, square ↔ cell, graveyard slot order, distance helpers |
| `protocol.py` | Message dataclasses, `parse_line()` / `format_command()`, `occ` encode/decode |
| `transport.py` | pyserial reader thread, line framing, matching replies to ids, timeouts, heartbeat thread |
| `simulator.py` | `SimulatedSmartBoard`: in-memory firmware that follows section 7. **It also checks collisions:** it rejects any `MOVE` whose path comes too close to another piece. That makes it the test oracle for the planner |
| `lift_state.py` | The lift/place state machine. It takes `LIFT`/`PLACE` events and the current `chess.Board`, and returns actions (LED commands, a completed move, prompts) |
| `path_planner.py` | A* over the half-cell grid |
| `choreography.py` | Turns a chess move into an ordered list of slides (graveyard, castling, en passant, promotion) |
| `backend.py` | `SmartBoardBackend(BoardBackend)` connects these modules to the `GameController` |

```mermaid
flowchart TB
    GC["GameController"] --> BE["backend.py"]
    BE --> LS["lift_state.py"]
    BE --> CH["choreography.py"]
    CH --> PP["path_planner.py"]
    BE --> TR["transport.py"]
    TR --> PR["protocol.py"]
    TR -.->|"tests"| SIM["simulator.py"]
    TR -->|"pyserial"| HW["ESP32"]
    LS --> GEO["geometry.py"]
    PP --> GEO
    SIM --> GEO
```

### 8.2 Lift/place state machine

**Inputs:**

- `LIFT` and `PLACE` events.
- The legal moves in the current position, from python-chess.
- The board state the host expects:
  - `expected_occ`: which of the 96 cells should be occupied
  - `graveyard`: which piece is in each graveyard slot

**Outputs:** LED commands, screen prompts, and the final `chess.Move`.

**Rules:**

- **Castling:** lift the king first, as FIDE rule 4.4 requires. If the rook is lifted first, it
  is treated as a rook move.
- **Promotion choice:** asked on screen (default queen), or with the optional buttons.
- **No piece identity:** the board can't tell pieces apart. If the human puts a different piece
  on the promotion square, the host can't detect it; the screen asks them to confirm.

```mermaid
stateDiagram-v2
    [*] --> SETUP
    SETUP --> IDLE: occ == start position
    IDLE --> HOLDING: LIFT own piece s (show its legal targets)
    IDLE --> CAPTURE_FIRST: LIFT opponent piece t that can be captured
    IDLE --> RESTORE: any other change
    HOLDING --> IDLE: PLACE s (cancel)
    HOLDING --> CASTLE_ROOK: PLACE castling target of king
    HOLDING --> EP_REMOVE: PLACE en passant target
    HOLDING --> PROMOTE: PLACE pawn on last rank
    HOLDING --> CAPTURE_BOTH: LIFT opponent piece t (legal capture)
    HOLDING --> MOVE_DONE: PLACE legal empty target
    HOLDING --> RESTORE: PLACE illegal square
    CAPTURE_FIRST --> CAPTURE_BOTH: LIFT own piece s that can capture t
    CAPTURE_FIRST --> IDLE: PLACE t (cancel)
    CAPTURE_BOTH --> TO_GRAVEYARD: PLACE t
    CASTLE_ROOK --> MOVE_DONE: rook lifted and placed on its castling square
    EP_REMOVE --> TO_GRAVEYARD: LIFT captured pawn
    PROMOTE --> TO_GRAVEYARD: pawn lifted and new piece placed on the square
    TO_GRAVEYARD --> MOVE_DONE: PLACE in a free graveyard slot of that colour
    MOVE_DONE --> WAIT_ENGINE: send move to engine
    WAIT_ENGINE --> IDLE: engine move executed and verified
    WAIT_ENGINE --> RESTORE: verification failed
    RESTORE --> IDLE: measured occ == expected occ
```

**RESTORE** is the general recovery state:

- Cells that are occupied but should be empty blink **red**. Cells that are empty but should be
  occupied blink **blue**.
- The screen lists the squares. Since the host knows each piece's identity, it can say "put the
  white knight back on g1".
- It returns to the previous stable state as soon as `SCAN` matches.

The same mechanism is used to set up the board at the start of a game (SETUP).

**While the engine moves:**

- Sensor events from the human are ignored. The board also mutes them during motion.
- The screen shows "engine is moving, don't touch".
- If the human touched something, verification after `DONE` catches it.

### 8.3 Path planner

**Grid.** Nodes are all half-cell points `(X, Y)` in `0 … 24 × 0 … 16`. Edges join the 8
neighbouring points, so every segment is axis-aligned or 45°, as the firmware requires.

**Obstacles.** These are the centres of all occupied cells (including graveyard pieces), except
the piece being moved. A segment is allowed only if every point on it is at least
**`c = 1.0` half-cell (22.5 mm)** from each obstacle centre. Because of the base size limit in
[section 3.4](#34-piece-design-3d-printed), that guarantees the bases don't touch.

The clearance rule means:

- **Centres** of empty cells can be crossed freely.
- **Lines** between cells can always be used, even between two occupied cells. A point on the
  line is exactly 1.0 from both neighbouring centres.
- A **diagonal into a corner** between occupied cells is also allowed: its closest approach to
  those centres is √2 ≈ 1.41.

**Cost.** Segment length (1 or √2), plus **0.5 for each change of direction**. The firmware slows
down at every turn, so straighter paths are faster. A* uses an octile-distance heuristic. The
result is merged into the fewest waypoints by joining consecutive collinear steps.

**Worked example: Ng1–f3 from the start position.**

- g1 = (17, 1), f3 = (15, 5). The f2 and g2 pawns block the direct path.
- Path: (17,1) → diagonal to corner (16,2) → straight up the f/g line through (16,3), which sits
  exactly between f2 and g2 at distance 1.0 → (16,4) → diagonal to (15,5).
- Waypoints sent: `MOVE 17,1 16,2 16,4 15,5`. That is 3 segments and 2 turns, about 4.8 half-cells
  ≈ 110 mm of sliding.

**Choreography.** How each type of chess move becomes a series of slides:

| Chess move | Slides, in order |
|------------|------------------|
| Quiet move | piece s → t |
| Capture | captured piece t → next free graveyard slot of its colour; then s → t |
| En passant | captured pawn → graveyard; then pawn s → t |
| Castling | king e → g/c; then rook h → f / a → d. The planner routes the rook around the king along the line between the 1st and 2nd ranks (or the 7th and 8th) |
| Promotion | (capture first, if any); pawn s → t; pawn t → graveyard; then a graveyard piece of the right type and colour → t, if there is one. Otherwise t blinks yellow and the screen asks the human to place the piece |
| Graveyard full | (rare) The host blinks a slot and asks the human to clear it before continuing |

After each slide, the host checks the `occ` in `DONE`:

1. On a mismatch, it retries the same slide once, starting from the cell where the piece is
   actually found if that's unambiguous.
2. If it still doesn't match, it goes to RESTORE.

---

## 9. Calibration, testing and bring-up

### 9.1 Bring-up order

Do each step and check its result before moving on.

| Step | What | Pass criterion |
|------|------|----------------|
| 1 | Power: PSU, fuse, buck set to 5.0 V with no load | 12 V and 5.0 V ± 0.1 V; nothing gets warm |
| 2 | ESP32 on USB with the firmware: `HELLO`, `STATUS` | `v12` reads about 12 V |
| 3 | One tile: sensors | Every one of its 8 cells reports `LIFT`/`PLACE` with a piece |
| 4 | One tile: LEDs | `LED ALL GREEN` lights all 8 in the right cells |
| 5 | Full chain of 12 tiles | Put a piece on each cell in order. Each cell number reported matches the table in section 5.2 |
| 6 | Motion with no magnet and no belts tensioned: each motor turns | Direction and microstepping are correct |
| 7 | CoreXY with belts: `HOME`, then `GOTO` to the four corners | Repeatable to within 0.5 mm over 10 cycles |
| 8 | **Single-cell drag test:** a piece on the actual stack, lifter up, magnet on, slide 2 cells and back, 50 times | No piece left behind. Final position within ±2 mm. With the lifter down the piece does **not** move as the carriage passes under it. The magnet stays below about 60 °C |
| 9 | Calibrate origin and pitch ([section 9.2](#92-calibration)) | Pieces land on the a1, h1, a8, h8 and graveyard-corner centres within ±2 mm |
| 10 | Clearance test: slide a piece along the line between two rows of occupied squares | No contact |
| 11 | Full game against the host | No RESTORE events caused by the board itself |

**Do step 8 before ordering the full set of PCB tiles or the top sheet.** It decides between
Variant A and B and whether you need a stronger magnet.

### 9.2 Calibration

1. `HOME`.
2. `GOTO 5,1` (the centre of a1). With the lifter `UP`, place a piece on a1 and jog with
   `CFG home_x` / `home_y` until the piece sits centred above the magnet.
3. `GOTO 19,15` (the centre of h8) and set `pitch_x` / `pitch_y` so it is centred too:
   `pitch = measured a1→h8 distance / 14` along each axis.
4. Check the graveyard corners: `GOTO 1,1` and `GOTO 23,15`.
5. The values are saved in NVS. The host stores nothing about the hardware calibration.

### 9.3 Test strategy (host software)

| Level | Covered by | Runs in CI |
|-------|-----------|------------|
| Protocol | Parse/format round-trips, every error code, `occ` encode/decode | Yes |
| Geometry | Square ↔ cell, the chain mapping from section 5.2 is one-to-one over all 96 cells | Yes |
| Path planner | Every move from perft positions reaches its target, never violates clearance, and uses only axis-aligned or 45° segments | Yes |
| State machine | Each transition in the section 8.2 diagram, including both capture orders, castling, en passant, promotion, cancel and illegal placement | Yes |
| End-to-end | `GameController` + `SmartBoardBackend` + `SimulatedSmartBoard`: full scripted games, with injected faults (dropped piece, `E_STALL`, disconnect) | Yes |
| Hardware | Same end-to-end tests against a real board, marker `@pytest.mark.hardware` | No, skipped unless `--run-hardware` |

---

## 10. Failure modes and safety

### 10.1 Failure modes

| Failure | Detection | Handling |
|---------|-----------|----------|
| Piece left behind during a slide (too fast, too much friction) | `occ` in `DONE` doesn't match at the source or destination | One retry from the actual cell; then RESTORE. Lower `a_slide` |
| Piece lands off-centre | Not detected by the sensors; visible to the user | Optional centring wiggle; recalibrate pitch |
| Missed steps (belt slip, obstruction) | Pieces stop arriving where expected; optional StallGuard `E_STALL` | Re-home after any mismatch and after each game |
| Collision with a hand-placed, off-centre piece | `occ` mismatch, or a piece pushed onto another cell | RESTORE; the 3.5 mm clearance margin keeps this rare |
| Magnet overheating | Duty watchdog (20 s); optional NTC thermistor on the magnet | Magnet off, `FAULT E_MAG_TIMEOUT`; lower `mag_pwm_hold` |
| Power loss mid-move | `v12` drops → `E_NO_POWER`; the carriage position is lost | Safe state; when power returns, `RESET` + `HOME` and RESTORE to the last verified position |
| Host crash / USB unplugged | Heartbeat timeout (5 s) | Board goes to the safe state. On reconnect the host replays `HELLO`, `SCAN` and RESTORE from its saved game (PGN) |
| False `LIFT`/`PLACE` from the electromagnet passing underneath | — | Events are muted during motion and the board rescans after `DONE` |
| A piece knocked over or swapped by the human | Knocked over: `occ` mismatch. Swapped: **not detectable** | RESTORE; the screen shows the expected piece for every square |
| Two pieces lifted at once (outside the defined sequences) | State machine has no matching transition | RESTORE |
| Wrong magnet polarity in one piece | Fails the drag test (piece is pushed away) | Fix during assembly ([section 3.4](#34-piece-design-3d-printed)) |
| One tile's sensor stuck | Cell always occupied or always empty during setup | SETUP can't finish; `STATUS` / `LOG` give the cell number |

### 10.2 Safety

- **Electrical:**
  - Fuse the 12 V input (T4A).
  - Use wire rated for at least 3 A on the 12 V run to the drivers and at least 2 A on the 5 V
    LED feed.
  - No mains voltage inside the board; use an external PSU brick.
- **Mechanical:** close the bottom of the enclosure (zatvoreno dno) so belts and pulleys can't
  catch fingers or hair. The carriage only moves when the host commands it, and `STOP` is
  available from the host UI.
- **Heat:** small holding electromagnets get hot under continuous duty. The duty watchdog and PWM
  hold reduce this. Keep plastic mounts away from the magnet body, or print them in PETG/ABS
  rather than PLA.
- **Magnets:**
  - Neodymium magnets are a serious swallowing hazard for small children. If two are swallowed
    they can pinch the intestine. Glue and cover them fully inside the pieces, and keep the set
    away from small children.
  - Keep the board away from pacemakers and from magnetic storage or cards.
- **LEDs:** the brightness cap also prevents glare when you look straight down at the board.

---

## 11. Open questions and decisions

| Topic | Options | Current choice |
|-------|---------|----------------|
| Square size | 45 mm (bases ≤ 21 mm, slender pieces) vs 50 mm (bases ≤ 23.5 mm, board about 720 × 540 mm) | 45 mm |
| Electronics build | **A:** custom SMD PCB tiles: 5.6 mm gap, flat underside, fab and assembly cost, little soldering. **B:** perfboard + modules: cheaper parts, much more hand soldering, 9 mm gap, needs a stronger magnet | A, to be confirmed after the drag test |
| Tile size | 90 × 180 mm (12 tiles, one 74HC165 each) vs 90 × 90 mm (24 tiles; often cheaper at hobby PCB fabs that price boards ≤ 100 × 100 mm, but two tiles share one 165) | 90 × 180, check prices |
| Homing | Microswitch endstops vs TMC2209 sensorless | Endstops (simpler to debug) |
| Lifter | Servo lifter vs fixed magnet | Servo, which stops the iron core dragging pieces. Step 8 of the bring-up can show whether a fixed magnet would do |
| Piece sliding pad | Felt (quiet) vs PTFE tape (thinner, lower friction) | Felt; PTFE if the gap is too large |
| Automatic board reset after a game | The host already tracks every piece's identity, so it could plan a full reset using the graveyard | Future feature, not in phase 13 |
| Overhead camera for piece identity | Would detect swapped pieces | Out of scope; conflicts with "nothing above the board" |
