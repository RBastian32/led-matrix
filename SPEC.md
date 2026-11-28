# SPEC: RP2350 HUB75 Stats Display ("matrixd")

> Audience: an autonomous coder agent + reviewer agent loop. Read this whole file before writing code.
> Sections marked **HUMAN-VERIFY** require the owner to look at the physical panel — agents cannot see it. Stop and ask at those checkpoints instead of guessing.
> Values marked **[MEASURE]** or **[OWNER]** are unknown at spec time and must live in a config file, never hard-coded.
>
> **Revision 2026-11-25:** the panel is an Adafruit #420 (32×16, 6 mm pitch, 1:8 scan), not the 64×32 panel this spec first assumed. Sizes, scan, protocol and enclosure numbers below are updated. The screen layouts (§4.6 fallback, §5.6) were designed for 64×32 and are marked **[REDESIGN 32×16]**: each one is redesigned with the owner in its own milestone. Do not invent layouts ahead of that.
>
> **Revision 2026-11-26:** from the owner's enclosure test fits: the electronics stay on a removable breadboard (BOJACK 400-tie), so the perfboard carrier (§3.5, M2.5) is deferred and optional; bezel lip 1 mm; insert holes 4.2 mm; 50 mm behind the panel. Where §6 still describes the perfboard carrier, the breadboard replaces it. The working enclosure prototype is outside this repo; M7 starts from it.

---

## 1. Goal

A 32×16 RGB LED matrix (Adafruit #420, 6 mm pitch) driven by an RP2350 board that rotates through useful "screens": PC/GPU vitals, local-LLM status, live NFL scores, a clock, weather, countdowns, and more. Housed in a 3D-printed enclosure.

### Architecture decision: "dumb display, smart host"

```
┌──────────────── Host PC (Windows gaming rig or Mac) ────────────────┐
│  matrixd (Python)                                                    │
│   providers/  → poll data (psutil, NVML, Ollama, ESPN, Open-Meteo)   │
│   screens/    → render 32×16 images with Pillow                      │
│   scheduler   → decide which screen shows, handle takeovers          │
│   transport   → send RGB565 frames over USB CDC serial               │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ USB-C (data + board power)
┌───────────────────────────────▼──────────────────────────────────────┐
│  RP2350 firmware (C, Pico SDK 2.x)                                   │
│   core1: PIO HUB75 refresh loop (BCM, gamma, double buffer)          │
│   core0: USB CDC receive, packet parse, buffer swap, fallback screen │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ HUB75 ribbon (16-pin IDC)
                         32×16 RGB panel  ◄── separate 5 V supply
```

Why: all screen logic lives in Python, where it is easy to iterate, unit-test, and simulate without hardware. The firmware stays small, and once it's stable, adding a screen never requires reflashing.

### Non-goals (v1)
- No WiFi on the board. All internet data is fetched by the host.
- No keypad, speaker, or LCD in this build (they stay on the old breadboard project). The owner has an Adafruit #1313 3" 8 Ω 1 W speaker (77.8 × 77.8 × 25.49 mm, tabs listed 60 mm apart); whether it joins a later version is undecided. Do not design for it in v1.
- No on-device screen rendering beyond the fallback screen (§4.6).

---

## 2. Repository layout

```
led-matrix/
├── SPEC.md                  ← this file
├── firmware/
│   ├── CMakeLists.txt
│   ├── pico_sdk_import.cmake
│   ├── src/
│   │   ├── config.h         ← ALL pins, panel size, scan, brightness cap
│   │   ├── main.c
│   │   ├── hub75.pio
│   │   ├── hub75.c/.h       ← refresh engine (core1)
│   │   ├── protocol.c/.h    ← packet parser (pure C, host-testable)
│   │   ├── crc16.c/.h
│   │   ├── fallback.c/.h    ← clock / "waiting for host" screen
│   │   └── font5x7.c/.h     ← hand-defined glyphs, no third-party font files
│   └── test/                ← protocol + crc unit tests compiled for host (gcc)
├── host/
│   ├── pyproject.toml       ← Python ≥3.11; deps: pyserial, pillow, psutil, httpx, tomli-w; optional: nvidia-ml-py
│   ├── config.example.toml
│   ├── matrixd/
│   │   ├── __main__.py      ← CLI: run | sim | send-test | list-ports
│   │   ├── transport.py     ← serial framing, autodetect, reconnect
│   │   ├── protocol.py      ← packet encode/decode (mirror of firmware)
│   │   ├── scheduler.py
│   │   ├── render/          ← canvas helpers, pixel fonts, sparkline, bars, colors
│   │   ├── providers/       ← one module per data source
│   │   └── screens/         ← one module per screen
│   ├── matrixctl.py         ← tiny CLI to send commands to a running matrixd (say/timer/pin)
│   └── tests/
│       ├── golden/          ← expected PNG renders per screen
│       └── fixtures/        ← recorded JSON from ESPN/Ollama/etc.
└── enclosure/
    ├── enclosure.scad       ← parametric OpenSCAD, all params at top
    ├── README.md            ← print settings, hardware list, assembly
    └── exports/             ← STLs (generated, git-ignored or committed at release)
```

---

## 3. Hardware

### 3.1 Bill of materials
| Item | Notes |
|---|---|
| RP2350 dev board | **[OWNER]** exact model (Pico 2 / Pimoroni / WeAct / other). Needs ≥14 free GPIO incl. a consecutive run of 6 for the data lines. |
| Adafruit #420 16×32 HUB75 RGB panel (https://www.adafruit.com/product/420) | Landscape: 32 columns × 16 rows, 6 mm pitch, 1:8 scan (address lines A–C). Adafruit lists 192 × 96 × 12 mm overall. Mounting-hole pattern and fit dimensions are **[MEASURE]** (unverified). |
| 5 V power supply, ≥2 A (4 A gives headroom) | Panel only. A 32×16 panel draws about a quarter of a 64×32 panel; check the #420 product page for its full-white current. |
| Panel-mount DC barrel jack 5.5×2.1 mm | Enclosure input |
| HUB75 16-pin IDC ribbon | Comes with the panel |
| Perfboard (carrier board) | **Owner already has these.** Size and hole pattern **[MEASURE]**. See §3.5. |
| 2×8 (16-pin) shrouded box header, 2.54 mm | For the HUB75 ribbon on the carrier. Keyed, so the ribbon can't go in backwards. |
| 2× female header strips, 2.54 mm | Socket for the RP2350 board, so it stays removable |
| 2-pin screw terminal | 5 V in from the barrel jack |
| 1000 µF ≥10 V electrolytic cap | Across 5 V/GND at the panel power input. Smooths current spikes. |
| Optional: 74HCT245 level shifter | Only if the panel glitches with 3.3 V logic (§3.4) |
| Heat-set inserts + matching screws | **Owner already has these**, plus a soldering iron to install them. Size and length **[OWNER]**; assume M3 until told otherwise. Use them for every screw joint, and never screw directly into plastic. |

### 3.2 Power
- **Panel** is powered by the external 5 V supply through its own red/black power lead.
- **RP2350 board** is powered by USB from the host only. Do **not** also feed 5 V into VSYS/VBUS. This avoids back-feeding the host's USB port.
- **Common ground is mandatory**: connect a board GND to the HUB75 connector GND.
- Firmware enforces a **brightness cap** (default 40 %, `config.h: MAX_BRIGHTNESS`) so the panel stays within supply limits.

### 3.3 Default pin map (matches the Pico SDK `pio/hub75` example)
The PIO programs require these groupings: **6 RGB data pins consecutive**, **row address pins consecutive**, **LAT and OE adjacent** (LAT, then OE).

| Signal | GPIO | | Signal | GPIO |
|---|---|---|---|---|
| R1 | GP0 | | A | GP6 |
| G1 | GP1 | | B | GP7 |
| B1 | GP2 | | C | GP8 |
| R2 | GP3 | | (D, unused at 1:8 scan) | GP9, reserved |
| G2 | GP4 | | (E, unused at 1:8 scan) | GP10, reserved |
| B2 | GP5 | | CLK | GP11 |
| | | | LAT / STB | GP12 |
| | | | OE | GP13 |

If the panel is already wired differently on the breadboard, agents must **not** silently change the pin map. Ask the owner (**HUMAN-VERIFY**) and record the real wiring in `config.h`. If the existing wiring breaks the grouping rules above, say so and give a rewiring list.

### 3.4 Signal integrity
- Most panels accept 3.3 V logic. If you see random sparkles or shifted columns, first slow the PIO clock divider (`config.h: HUB75_CLK_DIV`). Only add a 74HCT245 if that doesn't fix it.
- Keep the ribbon short (≤20 cm).

### 3.5 Perfboard carrier (DEFERRED, optional)
**Deferred 2026-11-26:** the owner keeps the electronics on a breadboard in the enclosure. Do not write the layout unless the owner asks. Known risk: breadboard jumpers can work loose inside a case; revisit this section if the panel glitches.

Breadboard jumpers come loose inside an enclosure, so once M2 works the electronics move to a soldered perfboard:
- The RP2350 board plugs into **female headers**. Never solder the board directly to the carrier.
- A **shrouded 2×8 HUB75 header** is wired to the GPIOs from `config.h`. Keep the data/CLK traces short, and route a GND wire alongside the signal wires.
- **Screw terminal for 5 V in:**
  - 5 V and GND go from it to the panel's power lead.
  - The 1000 µF cap sits across that input.
  - GND is also tied to the board's GND.
  - 5 V does **not** connect to the board's VSYS/VBUS (§3.2).
- Leave a footprint for the 74HCT245 (unpopulated) in case it's needed later.
- Agents deliver **`docs/perfboard_layout.md`** containing:
  - A hole-by-hole layout grid (ASCII, rows and columns labeled like a breadboard).
  - A point-to-point wiring table: from, to, wire color.
  - Which copper strips/pads to bridge or cut.
  - A continuity-check list the owner runs with a multimeter before applying power.
- **Perfboard type: individual pads** (confirmed). There are no strips, so every connection is either:
  - a jumper wire, or
  - a solder bridge between adjacent pads, used only for GND/5 V runs and marked in the layout.
- **Size:** the owner has several sizes. The layout must state the **minimum hole grid it needs** (e.g. "needs ≥ 24×18 holes"), so the owner can pick the smallest board that fits. Target fitting in ≤ 30×20 holes (≈ 76×51 mm).
- **Cap:** the owner may already have a 1000 µF cap.
  - The layout notes that its voltage rating must be ≥10 V; 16 V or more is preferred.
  - It marks the stripe (−) side going to GND. A reversed electrolytic can fail violently.
  - If no cap is on hand, the build still works without one, but the risk of flicker on bright full-white frames goes up.
- **HUMAN-VERIFY:** the owner reports the chosen board's hole count and outer dimensions, which fill in `perf_w/perf_h/perf_holes` in the enclosure.

---

## 4. Firmware requirements (C, Pico SDK 2.x, target RP2350)

### 4.1 Build
- CMake + Pico SDK ≥2.0. `PICO_BOARD` is configurable (default `pico2`). `PICO_PLATFORM=rp2350`.
- Must build with zero warnings at `-Wall -Wextra`.
- Output: `matrix_fw.uf2`. The README explains BOOTSEL drag-and-drop flashing.

### 4.2 Display engine (core1)
- PIO-driven HUB75 using binary code modulation (BCM), based on the Pico SDK `pio/hub75` example (BSD-3, keep the license header).
- Panel size and scan come from `config.h` (`PANEL_W=32`, `PANEL_H=16`, `SCAN_ROWS=8`).
- Internal framebuffer: 32×16 RGB888, **double-buffered**. Swap only between full refresh passes, so frames never tear.
- Gamma correction via a 256-entry LUT (γ≈2.2) applied on buffer swap, not per refresh.
- Global brightness 0–100 % (scaled by `MAX_BRIGHTNESS`) via OE timing / BCM weighting.
- Refresh rate ≥ 200 Hz at 8-bit color depth, so there's no flicker on camera at normal shutter speeds. Log the measured rate over USB on boot.
- `config.h` options for common panel quirks: `SWAP_RG`, `SWAP_GB`, `FLIP_X`, `FLIP_Y`.

### 4.3 USB transport (core0)
- TinyUSB CDC (stdio over USB is OK for a debug channel, but the protocol must be robust against stray debug text: the host ignores anything that isn't a valid packet).

### 4.4 Protocol (little-endian)

```
┌──────┬──────┬──────┬──────────┬──────────────┬─────────┐
│ 0xA5 │ 0x5A │ type │ len (u16)│ payload[len] │ crc16   │
└──────┴──────┴──────┴──────────┴──────────────┴─────────┘
crc16 = CRC-16/CCITT-FALSE over type, len, and payload
```

| Type | Dir | Payload | Behavior |
|---|---|---|---|
| `0x01 HELLO` | host→dev | none | Device replies `0x81 INFO` |
| `0x81 INFO` | dev→host | `u8 proto_ver, u16 w, u16 h, u8 fw_major, u8 fw_minor, u16 refresh_hz` | |
| `0x02 FRAME` | host→dev | 32×16×2 = 1024 bytes, RGB565, row-major, top-left origin | Write to back buffer, then swap |
| `0x03 BRIGHTNESS` | host→dev | `u8 0–100` | |
| `0x04 TIME_SYNC` | host→dev | `u32 unix_seconds, i16 utc_offset_minutes` | Used by the fallback clock |
| `0x05 PING` | host→dev | none | Device replies `0x85 PONG` |
| `0x8E NAK` | dev→host | `u8 reason` (1=bad crc, 2=bad len, 3=unknown type) | |

- The parser is a resync-capable state machine: after any error it hunts for the next `0xA5 0x5A`.
- Inter-byte timeout: if the parser is inside a packet and no byte arrives for 100 ms (`PROTO_INTERBYTE_TIMEOUT_MS`), it drops the partial packet and hunts for the next `0xA5 0x5A`.
- Session boundary: only a DTR edge or a USB reset or unplug resets the parser, the RX FIFO and the queued replies; a line state change with the same DTR (RTS only) keeps them. Known limitation: a reply from the old session can reach a new connection if it reopens between a read and the reply write; the host discards everything it receives before INFO.
- `protocol.c` has no SDK dependencies, so `firmware/test/` can compile it with host gcc and unit-test it (valid packets, corrupted CRC, split reads, garbage between packets, max-length payloads).
- Must sustain ≥30 FPS (≈31 KB/s) without dropped frames.

### 4.5 Watchdog
- Enable the hardware watchdog. A hung core0 reboots the board within 2 s.

### 4.6 Fallback screen **[REDESIGN 32×16]**
> The text below was written for 64×32: `HH:MM` at 5×7 ×2 is 58 px wide and does not fit 32 px. The behaviour (when it shows, what it shows) stands; the layout is redesigned with the owner.

- If no `FRAME` arrives for 5 s, show the fallback screen:
  - If time has been synced: `HH:MM` clock (5×7 font, scaled ×2) plus a dim "NO HOST" line.
  - Otherwise: a slow-breathing "WAITING FOR HOST" message and the chip temperature (on-die temp sensor).
- On boot, show a 1-second color-bar self-test (R, G, B, W, gradient), then the fallback screen.

---

## 5. Host daemon requirements (Python ≥3.11)

### 5.1 CLI
```
python -m matrixd run   [--config path]          # normal mode
python -m matrixd sim   [--scale 12] [--out dir] # no hardware: render to window or PNG sequence
python -m matrixd send-test <pattern>            # bars | gradient | grid | text "HELLO"
python -m matrixd list-ports
python matrixctl.py say "build passed" | timer 25m | pin nfl_live | unpin | brightness 30
```
- `matrixctl` talks to the running daemon over a localhost-only socket (127.0.0.1, port in config). No auth needed; never bind 0.0.0.0.

### 5.2 Transport
- Autodetect the serial port by USB VID `0x2E8A` (Raspberry Pi). Fall back to `config.serial_port`.
- Reconnect automatically when the cable is unplugged and plugged back in. The daemon must never crash because of transport errors.
- On connect: `HELLO` → check `INFO` (panel size must match config) → `TIME_SYNC` → start streaming.
- Re-send `TIME_SYNC` every 10 min.
- Frame rate: 10 FPS by default, 30 FPS during animations. Skip sending when a frame is identical to the previous one, but send at least 1 frame/s as a keepalive.

### 5.3 Rendering toolkit (`render/`)
- Canvas = Pillow `Image("RGB", (PANEL_W, PANEL_H))` from config, i.e. (32, 16). One helper converts it to RGB565 bytes.
- Pixel fonts are hand-defined in Python (no third-party font files): `tiny 3×5`, `small 4×6`, `normal 5×7`, `big 7×13` digits (for the clock).
- Widgets: `text(x, y, s, font, color, align)`, `hbar(x, y, w, h, frac, color_ramp)`, `sparkline(x, y, w, h, series)`, `scroll_text(...)` (stateful marquee), `icon(name)` with 8×8 icons drawn as Python literals (sun, cloud, rain, snow, football, gpu, cpu, brain, clock, bell).
- Color helpers: `ensure_visible(hex)` boosts dark team colors to a minimum luminance on black. Without it, the Titans' and Bears' navy blues are invisible on the panel.
- Antialiasing is **off**. Every pixel is deliberate.

### 5.4 Providers (`providers/`)
Each provider has `poll_interval`, `fetch() -> dict`, caching, timeouts (≤5 s), and exponential backoff. A failing provider marks its data stale; it never raises into the scheduler. Every provider has a recorded JSON fixture so tests run offline.

| Provider | Source | Interval | Notes |
|---|---|---|---|
| `system` | `psutil` | 1 s | CPU %, per-core max, RAM used/total, net up/down, disk |
| `gpu` | `nvidia-ml-py` (NVML) | 1 s | util %, VRAM used/total, temp °C, power W. Optional: absent on Mac. Screens show "n/a" instead of crashing. |
| `ollama` | `GET http://localhost:11434/api/ps` | 3 s | Loaded models, size, VRAM. Base URL is configurable (could be the gaming rig's LAN IP). Optional. |
| `espn_nfl` | `GET https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard` | 30 s while any game is `in`, 15 min otherwise | Unofficial, no key. Parse defensively: every field access needs a default. |
| `weather` | Open-Meteo `api.open-meteo.com/v1/forecast` (no key) | 15 min | lat/lon from config |
| `countdowns` | config file | — | list of `{label, datetime}` |
| `agent_loop` | Read-only `bd list` in `repo_path` and Ralph's `current.jsonl` in `ralph_log_dir` | 5 s | Background poll of loop and round labels, excluding epics and state-change events. A failed or timed-out Beads read marks the provider stale. |
| `clock` | local time | — | |

ESPN fields used (all optional; guard each one):
`events[].competitions[0].competitors[]` → `homeAway`, `score`, `team.abbreviation`, `team.color`, `team.alternateColor`, `records[0].summary`;
`events[].status` → `type.state` (`pre`/`in`/`post`), `period`, `displayClock`, `type.shortDetail`;
`events[].competitions[0].situation` (live only) → `possession` (team id), `downDistanceText`, `isRedZone`;
`events[].date` (kickoff, ISO-8601 UTC).

### 5.5 Scheduler
- Default rotation and durations come from config. Example: `clock 10s → vitals 10s → local_ai 8s → weather 8s → countdowns 8s` plus NFL screens when relevant.
- Each screen exposes `is_relevant(ctx) -> bool` and `priority(ctx) -> int`. Irrelevant screens are skipped; for example, `local_ai` is skipped when no model is loaded.
- **Takeovers** (highest priority wins):
  1. `matrixctl say` message: scrolls once, then the rotation resumes.
  2. **Favorite team score change**: celebration animation, inferred from score delta 6/7/8, 3, 2: a team-color flashing border + "TD!" (or the eagle), a kick through the goalposts + "GOOD!", or an end-zone tackle + "SAFETY +2". Then the live screen. An opponent score shows its abbreviation and new score on a red pulse, or after a sad eagle.
  3. **Agent loop alert**. Runs after any NFL scoring animation. The do-not-disturb sign covers both kinds of animation.
  4. **Live NFL game**. The configured favorite's live game gets the `nfl_live 20s → clock 5s → vitals 5s` rotation, with the agent loop screen when configured. When the favorite has no live game, the closest live score gets the live turn. Scores by either team in that game get a short team-colour flash labeled "TD!", "FG" or "SAFETY" and take precedence over loop alerts.
  5. `matrixctl pin <screen>`.
- With a live game on the scoreboard and `nfl_slate` enabled, league scores appear between turns as long as the favorite's live takeover is inactive.
- **Night mode**: between `quiet_hours.start`/`end`, brightness drops to `quiet_hours.brightness`, rotation is clock only, and NFL takeovers still work but without flashing.
- Transitions: 6-frame horizontal wipe. Can be disabled in config.

### 5.6 Screens (x→, y↓) **[REDESIGN 32×16]**
> Every layout below was drawn for 64×32 (4× the pixels of the real panel). The list of screens and what data each shows still stands; the pixel layouts are redesigned with the owner in M4–M6, and some screens may be cut or split into pages.


1. **`clock`**: big 7×13 `HH:MM` centered (y 2–14), weekday + date in small font (y 18), and a 1-px seconds progress bar at y 31. Colon blinks at 1 Hz.
2. **`vitals`**: four rows (CPU, GPU, RAM, GPU°C), each `LABEL [bar] value` in tiny font. Bars use a green→yellow→red ramp. Alt page (every other cycle): 60-second CPU and GPU sparklines.
3. **`local_ai`**: brain icon + model name (marquee if long), VRAM bar, GPU util %. A "thinking" shimmer animation runs while GPU util >50 % and a model is loaded. Stretch goal: tokens/sec, if a later provider can measure it.
4. **`nfl_live`** shows scores in team colours, the quarter and game clock, down and distance, field position and the last play when available. A possession dot marks the team with the ball, and the border pulses red in the red zone. At the start of each live turn, pick the favorite's game if live. Otherwise, pick the smallest score margin, breaking ties by later period and then less time left. Stale scoreboard data is skipped for live turns.
5. **`nfl_slate`**: one game per page, with the away team above the home team in their team colours. The right side shows the quarter, overtime, halftime or final status, or the local kickoff time before the game. When games are live, only those games are shown. Otherwise, dated games are limited to ±36 h. Stale scoreboard data is skipped.
6. **`nfl_next`**: favorite team's next game: opponent abbreviation in their color, `in 2d 4h` countdown, kickoff local time, both records.
7. **`weather`**: condition icon, current temperature large, high/low small, and a 12-hour precipitation-chance mini bar chart along the bottom 8 rows.
8. **`countdowns`**: up to 3 entries, `LABEL  4d 6h`. An entry turns orange when <48 h away and red when <12 h. Good for exams and deadlines.
9. **`agent_loop`**: Ralph types when coding or on a returned bead. Alice, wearing glasses, reads when reviewing. The short bead ID and round appear between them. At idle both sleep with Zs. If nothing is being worked on and a bead needs attention (`loop:escalated` or `loop:accept`), its ID appears with `!`. Ralph sleeps beside `PAUSED` when the Claude or Codex session log reports a usage limit, with the local reset time if available. The pause clears at reset or when a newer session makes progress. The screen is in the rotation whenever configured and fresh.

   Four-second alerts interrupt the rotation. A merge plays a party and then a needs-you notice. A returned bead shows Ralph's reaction. Escalated beads flash a notice with their ID. One needs-you notice repeats every ten minutes while any bead still needs attention. Existing states at startup only enter the reminder schedule.
10. **`focus`**: Pomodoro started by `matrixctl timer 25m`. Shows a large countdown with a shrinking ring/border and flashes when done.
11. **`ticker`**: `matrixctl say "..."` messages and notable events ("GPU 85°C!") as a smooth 1-px/frame marquee at 30 FPS.

### 5.7 Config (`config.example.toml`)
```toml
serial_port = "auto"
fps = 10
brightness = 40
control_port = 7337

[favorites]
nfl_team = "OWNER_FILL_ME"   # ESPN abbreviation, e.g. "CHI"

[location]                   # for weather
lat = 0.0
lon = 0.0
units = "imperial"

[quiet_hours]
start = "23:00"
end = "07:30"
brightness = 8

[ollama]
base_url = "http://localhost:11434"

[agent_loop]
repo_path = ""
ralph_log_dir = ""

[[countdowns]]
label = "EXAM"
at = "2026-12-10T08:00:00-06:00"

[rotation]
screens = ["clock", "vitals", "local_ai", "weather", "countdowns", "nfl_next", "agent_loop"]
```

---

## 6. Enclosure (OpenSCAD, parametric)

### 6.1 Design
- **Front bezel** holds the panel face-forward. A lip of 1 mm overlaps the panel edge (a 3 mm lip covered the outer LEDs). Panel fit clearance is 0.3 mm per side.
- **Optional pixel grid / diffuser** (`diffuser_grid = true`): an egg-crate grid matching `pitch`, depth 6 mm, wall 0.6 mm. It sits in front of the LEDs so each pixel looks crisp and square. An optional slot holds a 2–3 mm smoked acrylic sheet in front of the grid.
- **Rear shell**: depth = panel thickness **[MEASURE]** + 50 mm (the electronics stack is about 40 mm), enough room for the panel's rear posts, power lead, ribbon, and board.
- The panel mounts to the shell with its own rear M3 posts/magnet holes, using bosses at the panel's hole pattern **[MEASURE]**.
- **Breadboard mount** (replaces the carrier tray): rails with retaining heads on the back cover for the removable breadboard. Tested fit: 81.82 mm rail gap for the measured 81.22 mm breadboard, 1.8 mm overlap per side.
- **Carrier tray** (only if §3.5 is revived): standoffs on the inside back wall for the **perfboard carrier** (§3.5), not the bare board. Perfboard size and mounting holes are parameters **[MEASURE]**. If the perfboard has no holes, the owner drills them, or the tray uses printed edge clips instead. The standoffs are tall enough (≥5 mm) to clear solder joints underneath. Position the carrier so the RP2350 board, plugged into its socket, lines up its USB-C with a rear cutout (USB-C cutout 12×7 mm with chamfer, so a fat cable plug fits).
- Rear cutouts: USB-C, DC barrel jack (hole Ø **[MEASURE]** for the jack bought, default 8 mm), and vent slots (top and bottom, for convection).
- **Stand**: an integrated rear foot giving a 12° tilt back (`tilt_deg`), plus two keyhole slots for wall mounting.
- **Split for printing**: if any part's footprint exceeds `bed_size - 10` (bed = 256 mm), split it into left/right halves with a tongue-and-groove seam, 2 alignment pin holes (Ø3 mm, for filament or dowels), and 2 M3 bolt tabs with heat-set inserts. The #420 panel (192 mm wide) probably fits unsplit; the bounding-box check decides, from the real outer dimensions.

### 6.2 Parameters (top of `enclosure.scad`)
```
pitch = 6;              // Adafruit #420; panel_w = 32*pitch, panel_h = 16*pitch unless overridden
panel_w = 32*pitch; panel_h = 16*pitch; panel_t = 12;   // Adafruit-listed 12 mm; [MEASURE] to confirm
panel_hole_pattern = [...];                               // [MEASURE]
wall = 2.4; lip = 1; clearance = 0.3;
diffuser_grid = true; grid_depth = 6; grid_wall = 0.6; acrylic_slot = 0; // 0 = none
board_w = 51; board_h = 21;                    // RP2350 board, for positioning the USB-C cutout
perf_w = 70; perf_h = 50; perf_t = 1.6;        // [MEASURE] perfboard carrier
perf_holes = [[2,2],[68,2],[2,48],[68,48]];    // [MEASURE] or [] to use edge clips
standoff_h = 6;
board_on_perf = [10,15];                       // where the board's socket sits on the carrier
socket_h = 8.5;                                // female header height (board sits this high above the perfboard)
usb_cutout = [12,7]; jack_d = 8;
tilt_deg = 12; bed_size = 256;
// Heat-set inserts: owner's hardware. [OWNER] confirm from the insert packaging/datasheet.
insert_d = 4.2;         // hole diameter, chosen by the owner from the printed coupon
insert_depth = 5.5;     // insert length + 0.5 mm
insert_boss_d = 8;      // boss OD, so there's ≥2 mm of plastic around the insert
screw_d = 3.2;          // clearance hole for the screw
screw_len = 10;         // [OWNER] available screw length; joints are designed to fit it
part = "all";           // "bezel_left","bezel_right","shell_left","shell_right","grid_*","preview"
```

### 6.3 Printability rules
- No supports needed: overhangs ≤45°, holes horizontal-safe (teardrop or flat-top), parts oriented flat-face-down.
- Each `part` value renders exactly one printable object, so `openscad -D 'part="shell_left"' -o shell_left.stl` works for every part. Add a `make_stls.sh` that exports all parts.
- Material: PETG preferred (the panel gets warm), PLA acceptable. 0.2 mm layers, 4 walls, 15 % gyroid. Black or dark grey for the bezel and grid, so light doesn't bleed between pixels.
- **Heat-set inserts everywhere screws go:** the seam between the two halves, the back cover, the board standoffs (M2/M2.5 inserts if the board's holes need them; otherwise use printed snap pins), and the panel-mount bosses if the panel's own posts aren't used.
  - Bosses are vertical in print orientation, so the iron presses straight down.
  - Insert holes are straight (no taper) with a 0.5 mm entry chamfer.
- No joint may need a screw longer than `screw_len`; use counterbores to make up the difference.
- `enclosure/README.md` lists:
  - The hardware: insert count and size, screw count and lengths.
  - An insert-install step: about 220 °C for PETG, 200 °C for PLA. Press until flush, then hold something flat on top while it cools.

---

## 7. Milestones and acceptance criteria

Work strictly in order. Each milestone ends with tests passing **and** reviewer sign-off. **HUMAN-VERIFY** items need the owner's confirmation before moving on.

| # | Milestone | Done when |
|---|---|---|
| M0 | Scaffold | Repo layout from §2 exists, firmware builds an empty UF2, `pip install -e host` works, CI script `./check.sh` runs firmware host-tests + pytest + ruff + `openscad` syntax check |
| M1 | Panel lights up | Boot self-test shows bars/gradient. **HUMAN-VERIFY:** colors in the right order (fix with SWAP flags), no missing/duplicated rows (scan setting), orientation correct, no visible flicker |
| M2 | USB frames | `matrixd send-test bars/grid/text` works; protocol unit tests (§4.4) pass; 30 FPS sustained for 60 s with 0 NAKs; fallback screen appears 5 s after the daemon stops; unplug/replug recovers in <3 s |
| M2.5 | Perfboard carrier (deferred, optional) | `docs/perfboard_layout.md` written (§3.5). **HUMAN-VERIFY:** owner builds the carrier, passes the continuity checks, then reruns the M1 self-test and M2 30 FPS test on the carrier |
| M3 | Render kit + sim | Fonts, widgets, `sim` mode (window or PNG). Golden-image tests for every widget |
| M4 | Clock + vitals + local_ai | Screens render in sim and on the panel; missing NVML/Ollama degrade to "n/a" |
| M5 | NFL | ESPN provider with fixtures for pre/in/post/red zone/overtime/no-games; `nfl_live`, `nfl_slate`, `nfl_next`; score-change takeover tested with a replayed fixture sequence. **HUMAN-VERIFY:** team colors readable |
| M6 | Remaining screens + scheduler | weather, countdowns, agent_loop, focus, ticker, quiet hours, `matrixctl` |
| M7 | Enclosure | All parts export via `make_stls.sh`; every STL fits in 246×246 mm (scripted bounding-box check); render preview PNGs. **HUMAN-VERIFY:** measured values filled in, test-print one corner of the bezel for fit before printing everything |
| M8 | Polish | README with wiring diagram (ASCII or SVG), flashing steps, autostart instructions for Windows (Task Scheduler) and macOS (launchd) |

---

## 8. Testing rules
- Every screen has golden PNG tests at 1× (32×16). Golden images are regenerated only with `pytest --update-golden`, and the reviewer must look at the diff PNG for every regenerated golden.
- Providers are tested only against fixtures. Tests never hit the network.
- Firmware logic that can be host-compiled (protocol, crc, gamma LUT, font) has gcc unit tests.
- Simulate time with an injectable clock. No `time.sleep` in tests.

## 9. Reviewer checklist
- [ ] No hard-coded pins, sizes, team, location, or URLs outside `config.h` / config TOML
- [ ] Every external data field access has a default; providers can't crash the daemon
- [ ] Protocol constants identical in `protocol.c` and `protocol.py` (a test asserts this by parsing the header or a shared JSON)
- [ ] Brightness cap enforced in firmware, not just in the host
- [ ] Control socket bound to 127.0.0.1 only
- [ ] No third-party fonts/icons/assets without license; Pico SDK example license header retained
- [ ] Text fits in 32 px: tests assert no glyph is clipped for the longest realistic strings (e.g. `JAX 38`, `OT 10:00`, `4th & Goal`)
- [ ] Golden-image diffs reviewed visually
- [ ] HUMAN-VERIFY checkpoints were actually confirmed, not assumed

## 10. Open items for the owner (fill before / during M1)
1. Exact RP2350 board model and whether the panel is already wired (and to which GPIOs).
2. Panel: Adafruit #420, 6 mm pitch ✅. Still needed: thickness and rear mounting-hole pattern, measured with calipers.
3. Favorite NFL team (ESPN abbreviation).
4. Which machine the USB cable plugs into (the Windows rig gives GPU + Ollama stats; a Mac gives CPU/RAM only).
5. Heat-set insert size (M2/M2.5/M3) and length, plus the screw sizes and lengths on hand.
6. Perfboard: individual pads ✅. Still needed: which size gets used (after the layout states its minimum), and whether it has mounting holes. Also check that the 1000 µF cap is rated ≥10 V.
7. Location for weather; countdown dates; agent-loop status file path.
