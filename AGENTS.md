# EasyRGB: instructions for AI agents

For any agent that runs commands on the user's PC (Claude Code, Codex, Gemini CLI, Cursor, Copilot...).
The idea behind EasyRGB: **anything that can be automated, the agent does**: identify the hardware, configure it and
create the looks.

**Language:** always talk to the person in **their** language: the language of their message, or the Windows display
language if unclear. This file is in English so it works for everyone; never answer in English just because of it.
Translate preset and device names when it helps (e.g. "Placa-mãe" / "Motherboard").

EasyRGB is a palette-based RGB controller on top of OpenRGB 1.1 (SDK server on port 6742, PawnIO driver).
Only OpenRGB runs as administrator, from `C:\Program Files\EasyRGB` (its settings are in `config` there, and only an
administrator can change them). EasyRGB runs as a normal program and opens it through the Windows task
`EasyRGB OpenRGB`, without a prompt. Never run EasyRGB itself as administrator.
App in `app/rgb_controller.py` (local server + CLI), with games, schedules and night mode in `app/automation.py`, updates in
`app/updater.py` and saved files in `app/storage.py`. UI in `app/index.html` (http://127.0.0.1:6750), opened by
`EasyRGB.bat`. The UI follows the Windows language or the one picked in the Settings tab (`?lang=<code>` forces one).
All commands below run inside the `app/` folder. CLI command names are Portuguese (`detectar`, `configurar`, `ia`...).
If the folder has **`EasyRGB.exe`** (the downloaded release, no Python), use `EasyRGB.exe <command>` from the root
instead of `python rgb_controller.py <command>` (same commands; no `bibliotecas` step needed).

## Connect to EasyRGB (do this first, every time)

In the app, **Get colors from… → An AI on this PC** copies a request that sends you here. EasyRGB is already installed then: connect,
apply the look (section 2) and skip the quick setup. Use the first way that works for you:

1. **You have the `easyrgb_*` tools (MCP)**: call `easyrgb_get_status`. If it answers, you are connected; use
   `easyrgb_apply_look`, `easyrgb_set_device` (one device only), `easyrgb_save_preset`, `easyrgb_set_brightness` and
   `easyrgb_switch_lights`. No terminal needed.
2. **You can run commands on this PC**: run `listar`. If it prints the devices, you are connected; apply looks with `ia`.
   - Installed app, in PowerShell: `& "<folder>\EasyRGB.exe" listar | Out-String`. **Keep the `| Out-String`**:
     EasyRGB.exe is a windowed program, and without it PowerShell doesn't wait and shows no output.
   - Source folder: `python rgb_controller.py listar` inside `app/`.
   - It fails: open EasyRGB (`EasyRGB.exe` or `EasyRGB.bat`), wait a few seconds and try again. Still failing: see
     Troubleshooting. In a sandbox, ask for access to the local network (ports 6742 and 6750) and to the real files.
3. **Neither** (a chat in the browser): you can't change the lights. Say so, and give 2 to 5 hex colors on one line for
   the person to paste into the palette field in the app.

The look was applied only if the reply says so: `ia` prints one `OK` line per device (`ERRO` means that device failed).
Never tell the person the lights changed without that confirmation.

**Make it permanent:** if you used way 2 and your app supports MCP, offer to run `conectar-ia <app>` (`claude-desktop`,
`claude-code`, `cursor`, `copilot`, `windsurf`, `gemini`, `codex`, `lmstudio`). It adds EasyRGB to that app's MCP
settings, so next time the person only has to ask. It works after that app restarts. `conectar-ia` alone lists the apps
found and prints the settings for any other one (stdio server: `EasyRGB.exe --mcp` or `python app/mcp_server.py`).

## 0. Quick setup (the prompt from `START-HERE.txt` and the README)

EasyRGB is an **almost-ready template**: the person downloads the folder, opens you in it and pastes the prompt, often
before opening the app. They may not be technical. **Set up everything yourself, quickly, saying little.**
Only stop for steps marked *ask*. They pick the effect later, in the app.

1. **Install what is missing** (just warn that Windows will ask for administrator permission once):
   - No Python 3.11 or newer: *ask*, then install it (`winget install -e --id Python.Python.3.13`).
   - `detectar` says OpenRGB/driver are missing: run
     `powershell -NoProfile -ExecutionPolicy Bypass -File "1-Configurar (admin).ps1"` in the root. It waits until done
     and installs official OpenRGB, the libraries (`app/lib/pyXY`, reinstalled automatically if the Python version
     changes) and the PawnIO driver. If ASRock Polychrome starts with Windows, it asks the person before turning that
     off (reversible). Safe to run again: it only does what is missing.
   - Start OpenRGB: `python rgb_controller.py conectar` (inside `app/`).
2. **Detect and save the PC profile without asking**: run `detectar`, then `configurar` (section 1) with:
   - friendly `nicknames` in the person's language, with the brand when it helps (e.g. "Motherboard",
     "Memory", "Logitech G PRO keyboard");
   - `links`: `{"DRAM": "mirror"}` when there are 2 or more RAM sticks;
   - `vendors` only to change the default (the Logitech G HUB bridge turns on by itself; peripherals without RGB need nothing);
   - `notes`: 1 to 3 sentences about what you found.
   - A vendor app fighting over the same hardware (e.g. Armoury Crate on an ASUS board): *ask* before disabling its
     startup (reversibly; never uninstall anything). Logitech G HUB is not a conflict.
3. **Ask only one thing: the style.** Offer 4 to 6 short options from `app/palettes.json` (e.g. GTA VI, Cyberpunk 2077,
   Vaporwave, Sakura), plus "a game I like" and "my own colors".
4. **Apply with `ia`**: the chosen palette on every device, `"effect": "static"`, RAM sticks mirrored.
   Don't ask about effects, game mode or night mode: those live in the app.
5. If any device has `persist: "none"` (loses its color when the PC turns off), run `iniciar-com-windows sim`:
   it is part of the setup the person asked for.
6. **Open the app** (`Start-Process EasyRGB.bat` in the root) and reply in 3 or 4 lines: what you found, the look you
   applied, that effects (one for everything or one per part), game mode and night mode are in the app, and that they can ask
   you for new looks anytime.

### What each device keeps by itself (`persist` in `detectar`)

- `auto`: the chip keeps its color when the PC turns off (e.g. ASRock boards).
- `manual`: keeps only one fixed color, with `save: true` / the "Save to board" button in the Devices tab (e.g. some keyboards).
- `none`: loses its color when the PC turns off (e.g. ENE RAM). For these, turn on "restore colors on PC start".
- `vendor`: painted on top of the maker's app (e.g. G HUB); that app goes back to its own profile if EasyRGB closes.

"Restore on PC start" is light: at startup it brings the colors back and **closes everything by itself** (OpenRGB
included). It only stays in the background (~30 MB EasyRGB + ~60 MB OpenRGB) when there is game mode, schedules, an
animated effect or a vendor bridge. It runs through Windows' `pyw.exe`, so Python updates don't break it.

## 1. Configure the PC (first conversation, or when the user asks)

1. **Detect the hardware**: `python rgb_controller.py detectar`. Outputs JSON with motherboard, BIOS, CPU, RAM, GPU,
   USB peripherals, the devices OpenRGB sees (zones, LEDs and native effects of each), vendor RGB apps installed or
   running, `vendor_bridges` and `next_steps` with what is missing.
2. **Fix what is missing**, explaining in plain words:
   - `openrgb_installed` / `pawnio_driver` false: run the installer (section 0) or ask them to open `EasyRGB.bat`.
   - `openrgb_running` false: run `python rgb_controller.py conectar`.
   - `rgb_software_conflicts` with `running: true`: only a problem if that app controls the same devices as OpenRGB
     (e.g. Armoury Crate on an ASUS board). Explain and **ask before** disabling its startup. Disable it reversibly
     (scheduled task or service set to manual). Never uninstall anything.
   - A board or RAM with RGB that doesn't show in `openrgb_devices`: check https://openrgb.org/devices.html, whether
     OpenRGB runs as admin and whether RGB is disabled in the BIOS. Tell the user what you found.
3. **Save the PC profile** with what you found. The app uses the nicknames:
   ```bash
   python rgb_controller.py configurar - <<'EOF'
   {"agent": "Agent name",
    "summary": "ASRock X570 Phantom Gaming 4, 2 ENE RGB RAM sticks, RGB keyboard",
    "motherboard": "ASRock X570 Phantom Gaming 4",
    "nicknames": {"0": "Motherboard", "3": "Keyboard"},
    "links": {"DRAM": "mirror"},
    "notes": ["The Logitech keyboard is painted directly over USB, G HUB can stay open."]}
   EOF
   ```
   - `nicknames`: device id (from `detectar`) -> friendly name.
   - `links`: default grouping per type (`DRAM`, `GPU`...): `separate`, `mirror` (same colors) or `span` (one continuous gradient).
   - `vendors` (optional): peripherals painted **on top of the maker's app**, without disabling it. See
     `vendor_bridges` in `detectar`: every PC is different, so only configure what exists on it.
     E.g. `"vendors": {"logitech": {"devices": [{"type": "mouse", "zones": 2, "name": "G502"}]}}`.
     `type`: `mouse`, `keyboard`, `headset`, `mousemat`, `speaker` or `all` (all of the brand's lights in one color,
     the default). `zones` = how many light areas the device has. `{"enabled": false}` turns the bridge off.
     For Logitech, ask them to turn on the G HUB option that lets games and apps control the lighting.
     Logitech keyboards that OpenRGB sees are painted directly over USB, not through G HUB (it can stay open).
     Bridges: **Logitech G HUB** (tested), **Razer Synapse**, **Corsair iCUE** and **SteelSeries GG** (beta:
     built from the official SDK docs, not yet tested on real hardware). Keys: `logitech`, `razer`, `corsair`, `steelseries`.
4. **Apply a first look** (in quick setup, the palette the person picked).

## 2. Create looks: the user describes a mood and you apply it

Build a profile and apply it right away, without asking:

```bash
python rgb_controller.py ia - <<'EOF'
{"name": "Short name", "description": "One sentence about the look",
 "colors": ["#FF2E88", "#9B3DFF", "#00D9C8"],
 "mode": "gradiente",
 "brightness": 100,
 "effect": "static", "speed": 3,
 "peripheral_effects": {"teclado": "onda"},
 "zones": [{"device": "teclado", "color": "#FFFFFF"},
           {"device": "placa", "zone": "IO Cover", "color": "#FF0000"}],
 "hw": [{"device": "ram", "mode": "Chase", "speed": 60}],
 "links": {"ram": "span"},
 "exclude": [],
 "save": false}
EOF
```

In PowerShell, save the JSON to a file and run `python rgb_controller.py ia look.json`
(installed app: `& "<folder>\EasyRGB.exe" ia look.json | Out-String`).

- `mode`: `gradiente` (gradient), `alternado` (alternating) or `zona` (one palette color per zone).
- `effect`: app-driven animated effect for the computer: `static`, `fluir` (flow), `respirar` (breathe),
  `ciclo` (color cycle), `arcoiris` (rainbow), `musica` (reacts to PC audio), `onda` (color wave with the palette),
  `estrelas` (starlight), `tela` (copies screen colors) or `teclas` (each key press sends out a ring of color).
  `onda` and `arcoiris` take a `"direction"`: `direita`, `esquerda`, `baixo`, `cima`, `centro` or `dentro`.
  On keyboards these follow the real key positions. `speed` goes from 1 to 10. Runs only while EasyRGB is open.
- `peripheral_effects` (optional): one part's own effect (`placa`, `ram`, `teclado`...), separate from the computer's. E.g.
  `"effect": "static", "peripheral_effects": {"teclado": "onda"}` keeps board and RAM still and only the keyboard waves.
  `estrelas`, `tela` and `teclas` are made for keyboards; use them here rather than in the computer's `effect`.
- `hw`: the **chip's native effect** on a device (exact names come from `detectar` or `listar`, e.g. `Breathing`,
  `Chase`, `Rainbow`). `speed` from 0 to 100. Runs by itself, even with the app closed. Effects with `colors: "led"`
  or `"mode"` use the palette; `"none"` use the chip's own colors. Not offered for devices painted through G HUB.
- `device` accepts `placa` (motherboard), `ram`, `teclado` (keyboard), `mouse`, `gpu`, the id (`0`..) or part of the name.
  `zone` is optional.
- `links`: groups devices of the same type: `separate`, `mirror` or `span`.
- `exclude`: devices left out.
- `save: true` writes to the board/RAM memory (survives reboots). Only when the user wants to lock it in.
- The page updates by itself when the look is applied.
- Prefer vivid, saturated colors: grays and dark tones look bad on LEDs.
- Colors from a picture: the person can drag it onto the palette card (or **Get colors from… → An image**). The app keeps the vivid colors
  only; nothing is saved to disk.
- Ready-made presets (games and classics) are in `app/palettes.json`; use them as a starting point.

## 3. Automation: games, schedules and start with Windows

When the user asks for something like "when I open Valorant, make it red" or "dim the lights at night":

1. `python rgb_controller.py jogos` lists the installed games read from each store (Steam, Epic, GOG, Ubisoft, EA,
   Xbox, Riot, Battle.net) with `name`, the main `process` (.exe), `source` and a suggested `preset` (empty when
   unknown: pick or create one that matches the game). Use `name` in the rule so the app shows it nicely.
2. `python rgb_controller.py automacao` shows the current rules. To save, **read the current ones and send the full list**
   (the command replaces everything):
   ```bash
   python rgb_controller.py automacao - <<'EOF'
   {"enabled": true,
    "games": [{"process": "VALORANT-Win64-Shipping.exe", "preset": "Valorant"},
              {"process": "cs2.exe", "preset": "Counter-Strike 2", "effect": "estrelas"}],
    "schedule": [{"time": "23:00", "action": "brightness", "value": 20},
                 {"time": "08:00", "action": "restore"},
                 {"time": "19:00", "action": "preset", "value": "Vaporwave"}]}
   EOF
   ```
   - `games`: while the executable is open, its preset is used; when it closes, the user's look comes back.
     The preset must exist in `app/palettes.json` or the user's presets (create it first if new).
     `effect` (optional) runs only while the game is open: `static`, `onda`, `respirar`, `ciclo`, `arcoiris`, `fluir` and
     `musica` take over the whole PC; `teclas`, `estrelas` and `tela` only the keyboard. Left out, the preset's effect is
     used if it has one, otherwise the user's stays.
   - `schedule[].action`: `preset` (value = name), `brightness` (value = %), `off` or `restore` (saved look).
   - `sleep_off` (default `true`): lights off while the screen is locked, the PC is suspended or the monitor is off,
     then the same look comes back. Lights the person turned off stay off. Send `false` to disable it.
   - Works while EasyRGB is open. With `sleep_off` on, a startup restore leaves EasyRGB running next to the clock;
     with it off and a still look, EasyRGB closes by itself after restoring the colors.
3. `python rgb_controller.py iniciar-com-windows sim` creates a logon task that restores colors after a reboot and
   closes by itself when nothing needs to keep running (asks for admin once). Outside quick setup, **ask first**: it is
   a system change. `nao` removes it.

## Presets, keyboard, shortcuts and tray

- Built-in presets live in `app/palettes.json` (don't edit). The user's own live in `app/my_presets.json`
  (create them in the app or by writing `{"Name": ["#RRGGBB", ...]}` to that file). A plain list changes only the colors;
  the ones saved in the app keep the whole look: `{"Name": {"palette": [...], "brightness": 60, "ui": {"effect": "respirar",
  "speed": 7}, ...}}`, with the `layout` its device numbers refer to. If a data file has an error, the
  app warns on screen and, on the next save, renames it to `my_presets.estragado-1.json` instead of deleting it: fix
  the JSON there and copy what was lost back.
- Zones: in the Devices tab the user can rename a zone or hide it from the list (saved in `app/settings.json`). `zone`
  accepts the given name and the original one. A hidden zone still gets the look.
- Keyboard: per-key colors with `"L<index>"` keys in `overrides` (indexes and names in `led_names` from `detectar`).
- `automacao` accepts `"hotkeys": true` and `"hotkey_map"`: action -> combo, e.g.
  `{"next": "Ctrl+Alt+Right", "prev": "Ctrl+Alt+Left", "brighter": "Ctrl+Alt+Up", "dimmer": "Ctrl+Alt+Down",
  "next_effect": "Ctrl+Alt+E", "toggle": "Ctrl+Alt+L"}` (`""` turns one off; a modifier is required except F13-F24). EasyRGB runs without a window, with a tray
  icon; errors go to `app/easyrgb.log`.

## Control from your phone

The person turns it on in the app (phone icon at the top). It shows a QR code and lists connected phones. It runs on port 6751, only while the option is on, and only on private networks: on a network Windows calls Public the port stays closed (Windows firewall rule `EasyRGB (celular)`, created by the installer or by the app, which asks for administrator). Code: `app/phone.py` and `app/phone.html`. The key is in `app/phone.json` (never share it). The phone server has its own short list of routes: never forward a request from it to the app's API. If a phone can't connect: the PC and phone are on the same Wi-Fi, the network is set to Private in Windows, and `firewall` in the app's window shows no warning.

## More of what the app does

- Presets saved in the app or with `easyrgb_save_preset` keep the whole look: effect, speed, brightness and zone colors.
- LED strips: `POST /api/strip` `{"device": 0, "zone": 5, "leds": 24}` says how many lights the strip on an ARGB output has, like
  typing it in the Devices tab. Ask the person for the number: OpenRGB can't detect it.
- Music: `music` style in `ui` is one of `fluxo`, `troca`, `piscar`, `onda`. It reads the PC's audio output (bass only), never the microphone.
- Game cover: a game rule with `"preset": "@capa"` and a `"steam"` app id lights the PC with the colors of Steam's local cover. Nothing is downloaded.
- Recent looks: the last 20 looks are in `app/history.json`. The app reads them, so don't write to that file.
- Image and wallpaper colors: `POST /api/image` (3 to 6 colors, solid or natural) and `POST /api/wallpaper` (source `auto`, `engine` or `windows`). Both belong to the app window and aren't exposed to the phone.
- Support report: `GET /api/report` returns a local summary with the username and folders removed (no internet check). The app copies it and opens the hardware-test issue form; the person pastes it. Nothing is sent by the app.

## Other commands

- `python rgb_controller.py listar`: devices, zones and chip effects.
- `python rgb_controller.py aplicar <preset or colors> [--brilho 80] [--modo zona] [--gravar]`
- `python rgb_controller.py compartilhar` / `importar EASYRGB1-...`: share codes to swap looks between people.
- `python rgb_controller.py bibliotecas`: installs the libraries for the current Python.
- `python rgb_controller.py autoteste`: checks every library, audio, screen capture and resource loads.
- `python rgb_controller.py conectar-ia [app]`: connects EasyRGB to an AI app (MCP); without `app`, lists the apps found.
- `python rgb_controller.py desligar`: lights off.
- `python rgb_controller.py diagnostico` / `backup` / `restaurar`: see Troubleshooting below.

## Add a language (any language, done by you)

EasyRGB ships in English and Portuguese (inside `index.html`) and Spanish, French and Simplified Chinese (`app/lang/`).
It follows the Windows language unless the person picks one in the Settings tab. Any other language falls back to English
until someone adds a translation file. After changing UI texts, update the files in `app/lang/` too (tests check it).

When the person asks for their language (**Settings → Translate with AI** in the app copies this request):

1. `python rgb_controller.py idioma <code>` (or `EasyRGB.exe idioma <code>`), with the 2-3 letter code
   (`es`, `ru`, `de`, `fr`, `ja`...). It creates `app/lang/<code>.json`:
   - `strings`: every UI text. The **keys** are the original texts (Portuguese); **don't change keys**.
   - `english`: the same keys with the English meaning: translate from these.
2. Fill `name` (the language's own name, e.g. "Español") and every value in `strings`. Keep `{placeholders}`
   like `{n}` and `{x}` exactly, keep texts as short as the English, and keep product names (EasyRGB, OpenRGB,
   G HUB) as they are.
3. `python rgb_controller.py idioma <code> --verificar` must show `"missing": 0` and no `broken_placeholders`.
4. Tell the person to reopen EasyRGB (or press Ctrl+F5). The app picks the file up automatically;
   `?lang=<code>` forces it for a quick check. Running `idioma <code>` again later adds any new texts and keeps
   the translated ones.

The installer itself already comes in 30 languages (Inno Setup's official translations).

## Troubleshooting (for agents only: not shown in the app)

When the person says something is wrong ("the keyboard doesn't change", "it didn't start with Windows",
"a light is missing"), start here instead of guessing:

1. `python rgb_controller.py diagnostico` (or `EasyRGB.exe diagnostico`) prints a summary and writes the full
   report to `app/diagnostico.json` (with the last 60 log lines). No passwords or tokens are in it.
2. Read it in this order:
   - `openrgb_running` / `openrgb_installed` / `pawnio_service`: false means OpenRGB or the PawnIO driver is
     missing; run `1-Configurar (admin).ps1` again (or reinstall the app).
   - `openrgb_task`: false means Windows asks for permission every time OpenRGB opens; the same script fixes it. On a
     standard (non-administrator) Windows account it is always false.
   - An addressable LED strip that is missing or half lit: OpenRGB starts each ARGB output with 0 lights. The person types
     how many lights the strip has in the **Devices** tab, under that output. OpenRGB keeps the number.
   - `autostart_ok`: false means the "Restore on PC start" task is broken; `iniciar-com-windows sim` recreates it.
   - `devices`: a device that should be there and isn't usually means another RGB program holds it; check `conflicts`.
   - `bridges` / `bridge_state`: brand apps found (G HUB, Synapse, SteelSeries GG, iCUE). `fails` > 0 means the
     brand app refused; ask the person to open it and enable its SDK / third-party control option.
   - `hotkeys.errors`: shortcuts another program already uses; pick others in `hotkey_map`.
   - `selftest_libs`: an `ERRO` here means the Python libraries are missing; run `bibliotecas`.
   - `log_tail`: the real errors, newest last.
3. Fix, then run `diagnostico` again to confirm. Delete `app/diagnostico.json` when done.

Before any risky change, save the person's settings and give them back if needed:

- `python rgb_controller.py backup [file.json]`: everything the person configured (PC profile, look, presets,
  automations, last AI look) in one file. Without a name it goes to `app/backup-<date>.json`.
- `python rgb_controller.py restaurar file.json`: puts a backup back (the current state is saved first to
  `app/antes-de-restaurar.json`). The person can do the same from the app (Settings tab → Export / Import).

**Undo everything** (Settings tab → Undo, two confirmations in the app) re-enables ASRock Polychrome, removes the
Windows tasks, OpenRGB and the firewall rule, gives the keyboard back to the brand app and removes EasyRGB from every
connected AI app. Never trigger
`/api/undo` yourself unless the person clearly asked to remove EasyRGB.

## Tests

- `python -m unittest discover -s tests -v`: color logic, simulated hardware, automation, API, UI and Python x
  JavaScript parity (that one needs Node.js). Run after any change.
- `EASYRGB_HW=1 python -m unittest tests.test_hardware -v`: test on the real hardware (lights blink and come back).

## Notes for agents

- `detectar` takes a few seconds (it queries Windows through PowerShell).

## Code conventions

- UI uses SVG icons (Lucide style), never emojis. Sober look: dark zinc background, white primary button. The color on
  screen comes from the person's lights: the preview, the palette, the presets and the underline of the open tab.
- Four tabs: Colors, Devices, Automation and Settings (`openTab()`), with the dock (power, brightness, Apply) always in
  view. Something new goes in the tab it belongs to, not in a menu. The page has to fit 375 px without side scrolling.
- Devices, Automation and Settings share one card: `.panel` inside `.cards`, with a `.phd` head (icon, title, one line and
  a control) and `.row` lines below. Windows are a `.wiz` listed in `WIN`, opened by any `[data-open]` element.
- Every UI string has an English translation in the `EN` table of `index.html` (tests check it).
- The color logic exists in two places and must match: `plan_colors` in Python and `plan()` in `index.html`. The same
  goes for the effects: `effect_colors` and `stripColors()`, which draws the preview of the lights.
- `.gitignore` leaves out each PC's state (`last_state.json`, `claude_color.json`, `pc.json`, `automations.json`,
  `my_presets.json`, `settings.json`, logs and `app/lib/`).
- Don't add star asks or popups to the app. The README has one closing line, and that is enough.
