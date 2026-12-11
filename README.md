# led-matrix

An RP2350 driving a 32×16 HUB75 LED panel as a stats display, fed over USB by a
Python host daemon. `SPEC.md` is the full specification.

- `firmware/`: Pico SDK firmware (C) and its host-gcc tests
- `host/`: the `matrixd` host daemon (Python)
- `enclosure/`: the parametric OpenSCAD enclosure; `enclosure/prototype/` holds the
  printed prototype's OpenSCAD sources and STL exports

## Parts list

| Part | Notes |
|---|---|
| RP2350B board | Custom school board (`firmware/boards/school_rp2350b.h`) |
| Adafruit #420 RGB LED panel | 32×16, 6 mm pitch, HUB75, 1:8 scan |
| HUB75 16-pin IDC ribbon | Comes with the panel |
| 5 V power supply, 2 A or more | Powers the panel only; the board runs from USB |
| Panel-mount DC barrel jack, 5.5×2.1 mm | Power input on the enclosure |
| 1000 µF, 10 V or higher electrolytic capacitor | Across 5 V and GND at the panel |
| BOJACK 400-tie breadboard | Holds the electronics inside the enclosure |
| M3 heat-set inserts and M3 screws | Every screw joint in the printed enclosure |
| 74HCT245 level shifter (optional) | Only if the panel glitches on 3.3 V logic |

## Running it

From `led-matrix/host`:

- `uv run python -m matrixd run`: shows the screens on the panel until
  Ctrl+C. It finds the board by USB, waits for it if it is not plugged in, and
  reconnects after an unplug. `--config PATH` uses your own copy of
  `config.example.toml`, which is the default.

In the config, `[rotation] screens` sets the order and `[rotation.durations]`
the seconds each screen stays up (`vitals_page` is per page). The screens built
so far are `clock`, `vitals` and `local_ai`; other names are skipped, and
`local_ai` is skipped while Ollama has no model loaded. `brightness` is sent on
every connect (the firmware caps it at 40 %), and `fps` sets the frame rate.

Set both `[agent_loop]` paths to show Ralph and Alice in the rotation.
`repo_path` points to the checkout containing the Beads database and
`ralph_log_dir` points to the directory containing Ralph's `current.jsonl`.
Relative paths are resolved from the config file's directory. The host reads
Beads with `bd` on its PATH about every five seconds. The screen is hidden
while Beads data is stale. It shows the active bead and review round, open
requests for attention, and usage-limit pauses with the local reset time
when available. A merge, return, or escalation triggers a short alert.
One reminder repeats every ten minutes while a bead awaits attention.

## Seeing it without the board, and sending to it

From `led-matrix/host`:

- `uv run python -m matrixd sim`: a window with the same screen rotation.
  `--showcase` shows every font, widget and icon instead. `--scale` (default
  12), `--fps` (default 10), `--config` and `--seconds` (default: until you
  close it) change it. A `--scale` that makes
  an image of more than about 89 million pixels (above 418 for a 32x16 panel)
  is a usage error.
- `uv run python -m matrixd sim --out DIR`: writes the frames as numbered PNG
  files instead (default: one full cycle). The rotation first waits about a
  second for readings, so the first frames have data. Each file is marked as written by
  the simulator. Marked frames in `DIR` are replaced, and those left by an
  earlier run that the new one does not write are deleted. If a file with a
  frame name (`frame_00000.png`) has no mark, or is a symbolic or hard link,
  nothing is written or deleted. Other files are left alone.
- `uv run python -m matrixd send-test text "MESSAGE"`: shows the message on the
  panel, centred if it fits, otherwise scrolling. It runs for 10 s unless
  `--seconds` says otherwise.
- `uv run python -m matrixd sim --agent-loop` cycles through every loop screen
  and alert using sample data. To preview one, pass a name such as
  `--agent-loop paused` or `--agent-loop merged`. Add `--out DIR --scale 1`
  to export frames at panel resolution.
- `uv run python -m matrixd send-test showcase`: streams the showcase to the
  panel, one full cycle by default.
- `uv run python -m matrixd sim --celebration td` and
  `uv run python -m matrixd send-test td`: preview a score celebration in the
  simulator or on the panel, at 30 FPS, without a live game. The kinds are `td`,
  `fg`, `safety` and `opponent`. The window repeats it until closed; `--out` and
  `send-test` play it once unless `--seconds` says otherwise. `td` is a "TD!"
  flash in the favorite's colour, or the flying eagle and its marquee with
  `[favorites] celebration = "eagle"`. `fg` kicks a football through the
  goalposts, then shows "GOOD!". `safety` tackles a ball carrier in the end
  zone, then shows "SAFETY +2". `opponent` pulses red under the opponent's
  abbreviation and new score, or with `"eagle"` droops a dim eagle and then
  shows them; the preview's opponent is "OPP" with 7. A live
  celebration does not pulse or flash between the `[quiet_hours]` `start` and
  `end` times; a preview always does.

## Snake

From `led-matrix/host`, in a terminal on a Mac (or Linux):

- `uv run python -m matrixd snake`: plays Snake on the panel. The arrows steer
  and the first one starts the snake. Space pauses, Enter starts a new game after
  game over, and `q` or Ctrl+C quits. The edges are walls, and the snake gets
  faster as it eats. It stands still while the board is not connected.
- `uv run python -m matrixd snake --sim`: the same game in a simulator window,
  without the board. The keys still go to the terminal, so keep it in front.
  `--scale` (default 12) sets the window size.

The board is the `[panel]` size of the config, one pixel per cell, and `--config`
works as for `run`. The high score is saved in
`~/.matrixd/snake_highscore.json` and shown at game over.

If `matrixd run` is already running, `snake` asks it for the serial port over
`127.0.0.1` at `control_port`, and `run` takes the panel back when the game
ends, however it ends. Both must use the same `control_port`. Start `run`
before the game, not during it, and play one game at a time.

### Starting it with a keyboard shortcut

`led-matrix/snake.command` opens a Terminal window with the game, with the
default config. To bind it to a key:

1. In the Shortcuts app, make a new shortcut and name it `Snake`.
2. Add the action **Run Shell Script** with this line, using the full path of
   your checkout:
   `open "$HOME/projects/sandbox/led-matrix/snake.command"`
3. Open the shortcut's details (the ⓘ button), choose **Add Keyboard Shortcut**
   and press the keys you want.
4. If Shortcuts refuses to run the script, turn on **Allow Running Scripts** in
   Shortcuts → Settings → Advanced.

You can also double-click `snake.command` in Finder.

## Do not disturb

While `matrixd run` is running, a sign can take the whole panel:

- **ON AIR** (red) shows on its own while a Mac's microphone or camera is in
  use, within a few seconds. matrixd only asks macOS whether a device is
  running: it records nothing and needs no permission. A device that has both a
  microphone and speakers, such as some USB headsets, may also show it while it
  only plays sound. Windows and Linux have no automatic detection.
- **BUSY** (amber) is toggled by `uv run python -m matrixd busy`, from
  `led-matrix/host`. It stays until you toggle it again or `run` stops.

ON AIR wins over BUSY. No scores take over or celebrate while a sign is up, and
what happened in the meantime is not celebrated afterwards. Snake still gets the
panel. Loop alerts wait for the sign and any NFL scoring animation to clear.
`busy` finds `run` at `control_port`, so both must use the same one.
Restart a `run` that was started before an update.

### Toggling BUSY with a keyboard shortcut

`led-matrix/busy.command` toggles BUSY with the default config. Make a shortcut
as for `Snake` above, name it `Busy`, and give **Run Shell Script** the script
itself, without `open`, so that no Terminal window appears:

`"$HOME/projects/sandbox/led-matrix/busy.command"`

Run every check with `./led-matrix/check.sh` from the sandbox root.
