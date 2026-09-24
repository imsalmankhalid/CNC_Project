# MbW Lathe HAT — PCB Verification & Test Checklist

**Purpose:** Manually verify the assembled HAT PCB (connectivity, shorts, voltages, signals)
**BEFORE** plugging it onto the Raspberry Pi.
**Board:** `hat.kicad_pcb` (netlist `hat.net`, rev 2026-08-27)
**Companion docs:** `CONNECTOR_WIRING_REFERENCE.md`, `POWER_CIRCUIT_REVIEW_UPDATED.md`

> ⚠️ **READ THIS FIRST**
> - This checklist is written against the **actual netlist** (`hat.net`), which is the source of truth.
>   It differs in a few places from the idealized `CONNECTOR_WIRING_REFERENCE.md` (see §9 "Known
>   discrepancies"). Trust this document for what is physically on the board.
> - **Never apply 12V or connect the RPi until Phase 1 (visual) and Phase 2 (short checks) pass.**
>   A short on the +5V or +3V3 rail will smoke the board or damage the RPi.
> - Work on an **anti-static mat**, discharge yourself, and use a multimeter set correctly for each test.

---

## 1. Tools & Equipment Needed

| Item | Used for |
|------|----------|
| Digital multimeter (DMM) | Continuity, resistance, DC voltage |
| 12V DC power supply (1–2 A), **center-positive** barrel plug 5.5×2.1 mm | Power-on tests (Phase 3) |
| Raspberry Pi (5 or 4) + USB-C PSU | Signal tests (Phase 4) |
| Small screwdriver / tweezers | Visual inspection, probing |
| Magnifier (optional) | Solder joint inspection |
| This checklist (printed) | Sign-off |

**Multimeter settings to have ready:**
- **Continuity / diode mode** (beep + forward diode drop) — Phase 2
- **Resistance (Ω / kΩ)** — Phase 2 (series resistors)
- **DC Voltage (20 V range)** — Phase 3

---

## 2. What Is Actually On The Board (Component Reference)

From `hat.csv` (BOM) and `hat.net` (netlist):

**Silkscreen labels below are taken directly from `hat.kicad_pcb` (F.SilkS `gr_text` layer), verified
against their X/Y position next to each connector footprint — not from the idealized wiring reference.**

| Ref | Value / Part | Silkscreen text next to connector | Pin order (left→right) & function |
|-----|--------------|-----------------------------------|-------------------------------------|
| **J1** | 40-pin GPIO socket (2×20) | *(none — standard header)* | Plugs onto RPi header |
| **J2** | 3-pin screw terminal | `X axis Motor` / `S D E` | **1=S**(TEP), **2=D**(IR), **3=E**(NABLE) |
| **J3** | 3-pin screw terminal | `Z axis Motor` / `S D E` | **1=S**(TEP), **2=D**(IR), **3=E**(NABLE) |
| **J4** | 4-pin screw terminal | `3V3` `GND` `A` `B` + `X axis ENC` | **1=3V3, 2=GND, 3=A, 4=B** |
| **J5** | 4-pin screw terminal | `3V3` `GND` `A` `B` + `Z axis ENC` | **1=3V3, 2=GND, 3=A, 4=B** |
| **J6** | 3-pin screw terminal | `5V` `Wiper` `GND` + `Pot.` | **1=5V, 2=Wiper, 3=GND** |
| **J7** | 4-pin screw terminal | `Limit Switches` / `Z+ Z- X- X+` | **1=Z+, 2=Z-, 3=X-, 4=X+** (each with series 10 kΩ, label `10K ALL`) |
| **J8** | 2-pin screw terminal | `S G` | **1=S**(witch), **2=G**(round) — half-nut |
| **J9** | Barrel jack (with switch) | `+` / `12v Input` | Center pin = **+12V**, sleeve = GND |
| **J10** | 10-pin header | `ADS1115` | ADC breakout socket (5 of 10 pins used) |
| **J12** | 3-pin screw terminal | `C3 Spd` / `5v G S` | **1=5V, 2=G**(round), **3=S**(ignal) — ⚠️ *unconnected on this board, see §9* |
| **U3** | 74HC245 (DIP-20) | Z-axis 3.3V→5V level shifter |
| **U4** | 74HC245 (DIP-20) | X-axis 3.3V→5V level shifter |
| **U6** | L7805 (TO-220) | 12V → 5V linear regulator |
| **Q1** | IRF4905 (TO-220) | Ideal-diode OR — Pi 5V path |
| **Q2** | IRF4905 (TO-220) | Ideal-diode OR — L7805 path |
| **C3** | 100 µF 50 V (electrolytic) | 12V input filter |
| **C4** | 10 µF 25 V (electrolytic) | 5V output filter |
| **D1** | LED | **12V power indicator** |
| **D2** | LED | **Z-ENABLE indicator** |
| **D3** | LED | **X-ENABLE indicator** |
| **R5–R8** | 10 kΩ | Limit-switch series resistors |
| **R9** | 10 kΩ | D1 (power LED) current limit |
| **R10, R11** | 100 kΩ | Q2 / Q1 gate-drain self-bias |
| **R12, R13** | 470 Ω | D2 / D3 (enable LED) current limit |

---

## 3. Net Reference — Expected Connections (from `hat.net`)

Use these tables to verify continuity. "Should connect to" = same net = continuity (beep) or the
stated resistance.

### 3.1 Power rails

| Net | Pads / pins on this net |
|-----|-------------------------|
| **+3V3** | J1-1, J1-17, J4-1, J5-1 |
| **+5V** (system rail) | Q1-3 (Src), Q2-3 (Src), U3-1, U3-20, U4-1, U4-20, J6-1, J10-1 |
| **GND** | J1-6, J1-9, J1-14, J1-20, J1-25, J1-30, J1-34, J1-39, J4-2, J5-2, J6-3, J8-2, J9-2, J10-2, U3-10, U3-19, U4-10, U4-19, U6-2, C3-2, C4-2, R9-1, R12-1, R13-1 |
| **12V IN** (Net-D1-A) | J9-1, C3-1, U6-1, D1-2 (anode) |
| **L7805 OUT** (Net-Q2-D) | U6-3, Q2-2 (Drain), C4-1, R10-2 |
| **Pi 5V** (Net-J1-Pin2) | J1-2, J1-4, Q1-2 (Drain), R11-2 |

### 3.2 X-axis motor (J2, silkscreen `S D E`) — via U4 (74HC245)

| J2 pin | Silkscreen | Signal | Path | RPi GPIO |
|--------|-----------|--------|------|----------|
| J2-1 | **S** | X_STEP | U4-18 (B0) ← U4-2 (A0) | GPIO24 (J1-18) |
| J2-2 | **D** | X_DIR | U4-17 (B1) ← U4-3 (A1) | GPIO23 (J1-16) |
| J2-3 | **E** | X_ENABLE | U4-16 (B2) ← U4-4 (A2) + D3 LED | GPIO25 (J1-22) |

### 3.3 Z-axis motor (J3, silkscreen `S D E`) — via U3 (74HC245)

| J3 pin | Silkscreen | Signal | Path | RPi GPIO |
|--------|-----------|--------|------|----------|
| J3-1 | **S** | Z_STEP | U3-18 (B0) ← U3-2 (A0) | GPIO17 (J1-11) |
| J3-2 | **D** | Z_DIR | U3-17 (B1) ← U3-3 (A1) | GPIO27 (J1-13) |
| J3-3 | **E** | Z_ENABLE | U3-16 (B2) ← U3-4 (A2) + D2 LED | GPIO22 (J1-15) |

### 3.4 Encoders (silkscreen `3V3 GND A B` at both J4 and J5)

| Connector | Pin | Silkscreen | Signal | RPi GPIO |
|-----------|-----|-----------|--------|----------|
| J4 (`X axis ENC`) | 1 | **3V3** | +3V3 | — |
| J4 (`X axis ENC`) | 2 | **GND** | GND | — |
| J4 (`X axis ENC`) | 3 | **A** | X_ENC_A | GPIO5 (J1-29) |
| J4 (`X axis ENC`) | 4 | **B** | X_ENC_B | GPIO6 (J1-31) |
| J5 (`Z axis ENC`) | 1 | **3V3** | +3V3 | — |
| J5 (`Z axis ENC`) | 2 | **GND** | GND | — |
| J5 (`Z axis ENC`) | 3 | **A** | Z_ENC_A | GPIO13 (J1-33) |
| J5 (`Z axis ENC`) | 4 | **B** | Z_ENC_B | GPIO19 (J1-35) |

### 3.5 Potentiometer, half-nut, limits, ADC

| Connector | Pin | Silkscreen | Signal | Connects to |
|-----------|-----|-----------|--------|-------------|
| J6 (`Pot.`) | 1 | **5V** | +5V | +5V rail |
| J6 (`Pot.`) | 2 | **Wiper** | /POT | J10-5 (ADS1115 AIN) |
| J6 (`Pot.`) | 3 | **GND** | GND | GND |
| J8 (half-nut) | 1 | **S** | HALF_NUT | GPIO4 (J1-7) |
| J8 (half-nut) | 2 | **G** | GND | GND |
| J7-1 (`Limit Switches`) | 1 | **Z+** | LIM via R8 (10 kΩ) | GPIO16 (J1-36) |
| J7-2 | 2 | **Z-** | LIM via R7 (10 kΩ) | GPIO7 (J1-26) |
| J7-3 | 3 | **X-** | LIM via R5 (10 kΩ) | GPIO11 (J1-23) |
| J7-4 | 4 | **X+** | LIM via R6 (10 kΩ) | GPIO8 (J1-24) |
| J10 (`ADS1115`) | 1 | VDD | +5V | +5V rail |
| J10 (`ADS1115`) | 2 | GND | GND | GND |
| J10 (`ADS1115`) | 3 | SCL | I2C1 SCL | GPIO3 (J1-5) |
| J10 (`ADS1115`) | 4 | SDA | I2C1 SDA | GPIO2 (J1-3) |
| J10 (`ADS1115`) | 5 | AIN | /POT | J6-2 |
| J10 (`ADS1115`) | 6…10 | NC | — | unconnected |

> ⚠️ **J7 pin order per silkscreen is `Z+ Z- X- X+`** (left→right), **not** the `Z+ Z- X+ X-` or
> alphabetical order you might assume. Confirm with the resistance test in §5.6 before wiring switches.

### 3.6 Full J1 (40-pin RPi header) map

| J1 pin | Net | J1 pin | Net |
|--------|-----|--------|-----|
| 1 | +3V3 | 21 | GPIO9 |
| 2 | 5V (Pi) | 22 | GPIO25 (X_EN) |
| 3 | GPIO2 (SDA1) | 23 | GPIO11 (LIM, R5) |
| 4 | 5V (Pi) | 24 | GPIO8 (LIM, R6) |
| 5 | GPIO3 (SCL1) | 25 | GND |
| 6 | GND | 26 | GPIO7 (LIM, R7) |
| 7 | GPIO4 (half-nut) | 27 | ID_SDA (NC) |
| 8 | GPIO14 | 28 | ID_SCL (NC) |
| 9 | GND | 29 | GPIO5 (X_ENC_A) |
| 10 | GPIO15 | 30 | GND |
| 11 | GPIO17 (Z_STEP) | 31 | GPIO6 (X_ENC_B) |
| 12 | GPIO18 | 32 | GPIO12 |
| 13 | GPIO27 (Z_DIR) | 33 | GPIO13 (Z_ENC_A) |
| 14 | GND | 34 | GND |
| 15 | GPIO22 (Z_EN) | 35 | GPIO19 (Z_ENC_B) |
| 16 | GPIO23 (X_DIR) | 36 | GPIO16 (LIM, R8) |
| 17 | +3V3 | 37 | GPIO26 |
| 18 | GPIO24 (X_STEP) | 38 | GPIO20 |
| 19 | GPIO10 | 39 | GND |
| 20 | GND | 40 | GPIO21 |

---

## 4. PHASE 1 — Visual Inspection (NO POWER)

Go through every item. **Stop and fix before proceeding if any FAIL.**

### 4.1 Solder & assembly
- [ ] All through-hole components soldered; joints shiny, concave, no balls
- [ ] **No solder bridges** between adjacent pins (check U3, U4 DIP-20 pins, J1 40-pin, J10)
- [ ] No cold / cracked / "icy" joints
- [ ] Component leads trimmed; no stray wire fragments on the board (esp. under TO-220s)
- [ ] No flux residue causing bridges on critical nets

### 4.2 Component orientation (critical)
- [ ] **U6 (L7805):** pin 1 = IN (12V), pin 2 = GND, pin 3 = OUT (5V). Tab orientation matches silkscreen
- [ ] **Q1, Q2 (IRF4905):** Gate / Drain / Source match silkscreen (see §3.1). Reversed MOSFET = dead/shorted rail
- [ ] **U3, U4 (74HC245):** pin 1 (dot/notch) correct; pin 1 = A→B direction, pin 10 = GND, pin 20 = VCC
- [ ] **C3, C4 (electrolytic):** **polarity correct** — stripe/minus side to GND (C3-2, C4-2). Reversed = explosion risk
- [ ] **D1, D2, D3 (LEDs):** anode (longer lead) / cathode (flat side) match silkscreen
- [ ] **J9 barrel jack:** center = +12V, sleeve = GND

### 4.3 Mechanical
- [ ] J1 socket pins straight, not bent (will mate with RPi header)
- [ ] Screw terminals (J2–J8, J12) secure, no cross-threaded screws
- [ ] Silkscreen text still legible next to each connector (`S D E`, `3V3 GND A B`, `5V Wiper GND`,
      `Z+ Z- X- X+`, `S G`, `5v G S`) — not obscured by the terminal block housing
- [ ] Board not warped; mounting holes clear

**Phase 1 result:** ☐ PASS  ☐ FAIL (list: ____________)

---

## 5. PHASE 2 — Continuity & Short Checks (NO POWER, NO RPi)

**This is the most important phase.** Set DMM to **continuity/diode** mode.
Probe with the board **unpowered**. A "beep" = connected.

### 5.1 CRITICAL short checks — these MUST read OPEN (∞ / no beep)

> If any of these beep, there is a **dead short**. Do NOT power the board. Find and remove the bridge.

| # | Between | Expected | Why it matters |
|---|---------|----------|----------------|
| S1 | **+5V rail** (e.g. U3-20) ↔ **GND** (e.g. J1-6) | OPEN | Short = smoke on power-up |
| S2 | **+3V3** (J1-1) ↔ **GND** (J1-6) | OPEN | Short = RPi 3V3 rail damaged |
| S3 | **12V IN** (J9-1) ↔ **GND** (J9-2) | OPEN (or high Ω via L7805) | Short = PSU trips / regulator destroyed |
| S4 | **12V IN** (J9-1) ↔ **+5V rail** (U3-20) | OPEN | Should be isolated by Q2 |
| S5 | **Pi 5V** (J1-2) ↔ **+5V rail** (U3-20) | OPEN | Should be isolated by Q1 (no power) |
| S6 | **Pi 5V** (J1-2) ↔ **GND** (J1-6) | OPEN | Short = RPi 5V damaged |
| S7 | **L7805 OUT** (U6-3) ↔ **GND** (U6-2) | OPEN | Regulator output short |

### 5.2 GND net continuity — these MUST all beep to each other

Pick **J1-6** as the reference GND probe. Each of the following should **beep** to J1-6:

- [ ] J1-9, J1-14, J1-20, J1-25, J1-30, J1-34, J1-39 (all RPi GND pins)
- [ ] J4-2, J5-2 (encoder GND)
- [ ] J6-3 (pot GND)
- [ ] J8-2 (half-nut GND)
- [ ] J9-2 (barrel sleeve)
- [ ] J10-2 (ADC GND)
- [ ] U3-10, U3-19, U4-10, U4-19 (74HC245 GND + CE)
- [ ] U6-2 (L7805 GND)
- [ ] C3-2, C4-2 (cap negative)
- [ ] R9-1, R12-1, R13-1 (LED resistor GND ends)

### 5.3 +3V3 net continuity — should all beep to each other
- [ ] J1-1 ↔ J1-17 ↔ J4-1 ↔ J5-1

### 5.4 +5V rail continuity — should all beep to each other
- [ ] Q1-3 ↔ Q2-3 ↔ U3-1 ↔ U3-20 ↔ U4-1 ↔ U4-20 ↔ J6-1 ↔ J10-1

### 5.5 Signal continuity (beep = connected)

**X-axis motor (J2, silkscreen S/D/E):**
- [ ] J2-1 (**S**) ↔ U4-18
- [ ] J2-2 (**D**) ↔ U4-17
- [ ] J2-3 (**E**) ↔ U4-16

**Z-axis motor (J3, silkscreen S/D/E):**
- [ ] J3-1 (**S**) ↔ U3-18
- [ ] J3-2 (**D**) ↔ U3-17
- [ ] J3-3 (**E**) ↔ U3-16

**Encoders:**
- [ ] J4-3 ↔ J1-29 (X_ENC_A / GPIO5)
- [ ] J4-4 ↔ J1-31 (X_ENC_B / GPIO6)
- [ ] J5-3 ↔ J1-33 (Z_ENC_A / GPIO13)
- [ ] J5-4 ↔ J1-35 (Z_ENC_B / GPIO19)

**ADC / I2C / pot / half-nut:**
- [ ] J10-3 ↔ J1-5 (SCL / GPIO3)
- [ ] J10-4 ↔ J1-3 (SDA / GPIO2)
- [ ] J10-5 ↔ J6-2 (pot wiper)
- [ ] J8-1 ↔ J1-7 (half-nut / GPIO4)

### 5.6 Limit-switch series resistors (should read ≈10 kΩ, NOT a short, NOT open)

Set DMM to **resistance (20 kΩ range)**. Each should read **~10 kΩ**:

| Between | Silkscreen | Expected |
|---------|-----------|----------|
| J7-1 ↔ J1-36 | **Z+** | ≈10 kΩ (R8) |
| J7-2 ↔ J1-26 | **Z-** | ≈10 kΩ (R7) |
| J7-3 ↔ J1-23 | **X-** | ≈10 kΩ (R5) |
| J7-4 ↔ J1-24 | **X+** | ≈10 kΩ (R6) |

> ⚠️ If any reads **0 Ω (short)** → bridge to a neighbor. If **OL (open)** → broken trace / bad joint.

### 5.7 LED / bias resistor spot checks (resistance mode)
- [ ] R9 (D1): ≈10 kΩ
- [ ] R12 (D2): ≈470 Ω
- [ ] R13 (D3): ≈470 Ω
- [ ] R10, R11 (MOSFET gate bias): ≈100 kΩ

**Phase 2 result:** ☐ PASS  ☐ FAIL (list: ____________)

---

## 6. PHASE 3 — Power-On Voltage Checks (12V, NO RPi)

> Only after Phase 1 + 2 **PASS**. Connect the **12V supply** to J9 (center-positive).
> **Do NOT connect the RPi yet.** Watch for smoke / heat. Have the supply current-limited if possible.

Set DMM to **DC Voltage, 20 V range**. Black probe to GND (J9-2).

| # | Probe (red) | Expected | Notes |
|---|-------------|----------|-------|
| V1 | J9-1 (center) | **+12.0 V** (11.5–12.5) | Input present |
| V2 | U6-3 (L7805 OUT) | **+5.0 V** (4.8–5.2) | Regulator working |
| V3 | U3-20 / U4-20 (+5V rail) | **+5.0 V** (4.8–5.2) | Q2 passing 5V to rail |
| V4 | J6-1, J10-1 | **+5.0 V** | Rail distributed |
| V5 | U6-1 (IN) | ≈+12 V | Regulator input |
| V6 | J1-1 / J1-17 (+3V3) | **0 V** (no RPi) | Expected — 3V3 comes from RPi |

**Visual / thermal:**
- [ ] **D1 (power LED) lights** (dim — it's limited by 10 kΩ)
- [ ] D2, D3 **off** (no enable signal, no RPi)
- [ ] U6 (L7805) gets **warm, not hot** (dissipating (12−5)×I). If it gets too hot to touch within 30 s, **power off** — check load/short
- [ ] Q1, Q2 stay cool
- [ ] No smoke, no burning smell

**Phase 3 result:** ☐ PASS  ☐ FAIL (list: ____________)

> 🔌 **Optional — verify OR-ing (Pi 5V path):** With 12V still connected, you can later confirm the
> rail holds ~5 V when the RPi is also present (Phase 4). The ideal-diode OR means the higher source
> wins; both may be connected safely.

---

## 7. PHASE 4 — RPi Connection & Signal Checks

> Only after Phase 3 **PASS**. Power **off**, mount the HAT on the RPi, power the RPi via USB-C.
> (12V on J9 may stay connected — the OR circuit handles both.)

### 7.1 Power rails with RPi present
- [ ] +5V rail (U3-20) ≈ 5.0 V
- [ ] +3V3 (J1-1) ≈ 3.3 V (now supplied by RPi)
- [ ] D1 still lit (12V present) — if 12V removed, D1 off but rail still ~4.9 V via Q1

### 7.2 I2C / ADC
- [ ] `sudo i2cdetect -y 1` → **ADS1115 at 0x48** (J10 breakout seated)
- [ ] If 0x48 missing: reseat J10 breakout, check J10-3/4 (SCL/SDA) and J10-1/2 (VDD/GND)

### 7.3 Potentiometer
- [ ] Turn J6 pot fully one way → ADC reads ~0; other way → ~max (via ADS1115 AIN, J10-5)
- [ ] Smooth, monotonic sweep (no jumps)

### 7.4 Encoders
- [ ] Rotate X encoder → GPIO5/GPIO6 quadrature counts change (correct A/B phase)
- [ ] Rotate Z encoder → GPIO13/GPIO19 counts change
- [ ] Direction of count matches rotation direction (swap A/B in config if reversed)

### 7.5 Limit switches & half-nut
- [ ] Each limit (J7 silkscreen **Z+ Z- X- X+**): **open** → GPIO reads HIGH (internal pull-up); **closed to GND** → reads LOW
- [ ] Half-nut (J8 silkscreen **S**): toggles GPIO4 as expected (check active level in `config.py`)

### 7.6 Motor enable indicators (no 70V motor power yet)
- [ ] With software enabling X motor → **D3 lights** (X_ENABLE = 5V on J2-3)
- [ ] With software enabling Z motor → **D2 lights** (Z_ENABLE = 5V on J3-3)
- [ ] Measure J2-3 / J3-3 = **~5 V** when enabled (confirms 74HC245 level shift 3.3→5 V)

### 7.7 Motor step/dir (⚠️ only with 70V motor power, motors WILL move)
- [ ] Verify J2/J3 wiring to ClearPath drivers (STEP, DIR, ENABLE)
- [ ] Apply 70V motor power, run a small step test, confirm direction (swap DIR if wrong)

**Phase 4 result:** ☐ PASS  ☐ FAIL (list: ____________)

---

## 8. Final Sign-Off

| Phase | Description | Result | Initials / Date |
|-------|-------------|--------|-----------------|
| 1 | Visual inspection | ☐ | |
| 2 | Continuity & short checks | ☐ | |
| 3 | Power-on voltages (12V, no RPi) | ☐ | |
| 4 | RPi connection & signals | ☐ | |

**Board approved for use:** ☐ YES  ☐ NO
**Notes / deviations:** ______________________________________________

---

## 9. Known Discrepancies (actual board vs. idealized reference)

Be aware of these when comparing to `CONNECTOR_WIRING_REFERENCE.md`:

1. **J2 / J3 are 3-pin, not 6-pin.** Silkscreen only shows **S / D / E** (STEP, DIR, ENABLE) per motor.
   There is **no GND, +5V, or HLFB** on the motor connectors. The ClearPath driver's logic GND/+5V
   and HLFB must be wired **externally** (driver GND to a common ground, driver +5V from a 5V source).
2. **J12 (silkscreen `C3 Spd` / `5v G S`) is unconnected.** The pin labels (5V, G, S) are printed on
   the silkscreen but the pads have **no net** in `hat.net` — the spindle index sensor input is
   **not wired to anything** on this revision. Do not expect a signal here even though it's labeled.
3. **J8 is 2-pin (silkscreen `S G`, half-nut only).** The 3 push-buttons (BTN1/2/3) from the reference
   are **not on a connector** — GPIO26/20/21 are passed through J1 but not broken out to a terminal.
4. **J7 is 4-pin, silkscreen order `Z+ Z- X- X+`** (left→right), not the 8-pin layout in the reference
   and not simple alphabetical order. Verified pin-by-pin: Z+→GPIO16, Z-→GPIO7, X-→GPIO11, X+→GPIO8.
5. **Limit switches use series 10 kΩ resistors (R5–R8), not pull-ups to 3.3V.** The pull-up is the
   RPi GPIO **internal** pull-up. Ensure the software enables internal pull-ups for these pins.
6. **ADC is an external ADS1115 breakout** in the J10 10-pin header (silkscreen `ADS1115`, not
   soldered on-board). The pot is read via the ADS1115 (J10-5), not a direct RPi analog pin.
7. **No HAT EEPROM** on the board (J1-27/28 ID_SDA/ID_SCL are unconnected). The RPi will not
   identify this as a registered HAT (may print a warning) but GPIO still works normally.

---

## 10. Troubleshooting Quick Table

| Symptom | Likely cause | Check |
|---------|--------------|-------|
| Smoke / instant trip on 12V | Dead short on +5V or 12V | Re-run §5.1 (S1–S7); look for bridges |
| No 5V at U6-3 | 12V not present, or L7805 bad/reversed | V1, U6 orientation, C3 polarity |
| 5V present at U6-3 but not on rail | Q2 bad/reversed, or R10 open | V3, Q2 orientation, R10 ≈100 kΩ |
| D1 not lit | 12V absent, or R9/D1 bad | V1, R9 ≈10 kΩ, D1 orientation |
| +3V3 = 0 with RPi seated | RPi not powered / J1-1,17 bad | RPi USB-C, J1-1 continuity |
| ADS1115 not at 0x48 | J10 breakout not seated / SCL-SDA swap | §7.2, J10-3↔J1-5, J10-4↔J1-3 |
| Pot stuck at 0 or max | J6-2 (wiper) open or J10-5 bad | §5.5 pot check, J6 wiring |
| Encoder no counts | J4/J5 A/B open, or wrong GPIO | §5.5 encoder checks |
| Limit always triggered | NC switch used, or no internal pull-up | Switch type, config pull-up setting |
| Motor enable LED (D2/D3) off when enabled | 74HC245 not enabled / CE not GND | U3/U4 pin 19 = GND, pin 1 = +5V |
| Motor signal 3.3V not 5V at J2/J3 | 74HC245 direction pin wrong | U3/U4 pin 1 must be +5V (A→B) |

---

*Generated from `hat.net` (netlist rev 2026-08-27) and `hat.csv` (BOM). If the schematic changes,
regenerate this checklist from the new netlist.*
