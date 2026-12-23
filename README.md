<p align="center"><img src="docs/icon.png" width="96" alt="EasyRGB"></p>

<h1 align="center">EasyRGB</h1>

<p align="center"><b>All your PC's RGB in one light app. Install, pick your colors, done.</b></p>

<p align="center">
  Free, open-source <b>RGB controller for Windows</b> built on <a href="https://openrgb.org">OpenRGB</a>.<br>
  Motherboard, RAM, keyboard and other RGB gear in one place: a lightweight alternative to<br>
  ASRock Polychrome, ASUS Aura Sync / Armoury Crate, MSI Mystic Light and Gigabyte RGB Fusion.
</p>

<p align="center">
  <a href="../../releases/latest/download/EasyRGB-Setup.exe"><img alt="Download EasyRGB-Setup.exe" src="https://img.shields.io/badge/Download-EasyRGB--Setup.exe-a78bfa?style=for-the-badge&logo=windows&logoColor=white"></a>
</p>

<p align="center">
  <a href="../../releases/latest"><img alt="Version" src="https://img.shields.io/github/v/release/lucianookdp/EasyRGB?style=flat-square&label=version&color=a78bfa"></a>
  <img alt="Windows" src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4?style=flat-square">
  <img alt="OpenRGB" src="https://img.shields.io/badge/OpenRGB-1.1-22c55e?style=flat-square">
  <img alt="MCP" src="https://img.shields.io/badge/MCP-server-22c55e?style=flat-square">
  <a href="https://glama.ai/mcp/servers/lucianookdp/EasyRGB"><img alt="lucianookdp/EasyRGB MCP server" src="https://glama.ai/mcp/servers/lucianookdp/EasyRGB/badges/score.svg"></a>
  <a href="LICENSE"><img alt="License: GPL-3.0-or-later" src="https://img.shields.io/badge/license-GPL--3.0--or--later-71717a?style=flat-square"></a>
</p>

<p align="center"><sub>The app follows your Windows language. &nbsp;·&nbsp; <a href="README.pt-BR.md">Português</a></sub></p>

<p align="center">
  <img src="docs/screenshot.png" alt="EasyRGB: a preview of your lights, the palette, the effects and the presets" width="920">
</p>

<p align="center">
  <img src="docs/demo.gif" alt="Clicking presets and effects in EasyRGB changes the lights right away" width="720">
</p>

<p align="center">
  <img src="docs/devices.png" alt="Devices tab: every part of the PC with its colors, zones and own effect" width="49%">
  <img src="docs/automation.png" alt="Automation tab: colors for each game, night mode and schedules" width="49%">
</p>

## Install

1. **[Download EasyRGB-Setup.exe](../../releases/latest/download/EasyRGB-Setup.exe)** and run it.
2. Accept the Windows administrator prompt once (it installs OpenRGB and the RGB driver).
3. EasyRGB opens in its own window and shows the RGB parts it found. Pick your colors.

No Python, no extra downloads: OpenRGB and its driver come inside the installer. It installs for your user only,
adds Start menu and desktop shortcuts, restores your colors when the PC starts, and **updates itself** with one click.
Only OpenRGB runs as administrator, from a protected folder. EasyRGB itself never does.
Remove it from *Settings → Apps → EasyRGB*.

> [!TIP]
> The installer isn't code-signed yet, so Windows SmartScreen may say *"Windows protected your PC"*.
> Click **More info → Run anyway**. Every file is built in the open by [GitHub Actions](../../actions) from this source.

Prefer no installer? Download **EasyRGB-windows.zip** from [Releases](../../releases/latest), extract it and open
`EasyRGB.exe`.

## What you get

| | |
|---|---|
| **Computer & peripherals** | **Computer** (motherboard, RAM, strips, coolers) and one card per **peripheral** (e.g. *Keyboard – Logitech G PRO*). Every part can have its own effect, and each peripheral its own brightness and speed. |
| **Effects** | **Color wave** in your colors, Breathe, Color cycle, Rainbow, Flow and Music. Music follows the bass of what the PC plays, with four styles, and never uses the microphone. Keyboards also get **Key ripple**, **Starlight** and **Screen color**, using each key's real position. Plus each chip's built-in effects. |
| **Live preview** | Your PC changes while you pick a color; then **Apply** or **Discard**. Ctrl+Z undoes the last change. |
| **Per-zone & per-key colors** | Give any zone or key group (WASD, arrows, F-keys...) its own color. RAM sticks separate, mirrored or continuous. On ARGB outputs, type how many lights your strip has. |
| **Works with brand apps** | Keep Logitech G HUB open: EasyRGB paints the keyboard directly over USB and takes the lights back when G HUB resets them. **Beta:** Razer Synapse, Corsair iCUE and SteelSeries GG. |
| **Game mode** | **Add game** lists the programs that are open and the games installed from Steam, Epic, GOG, Ubisoft, Xbox, EA, Riot and Battle.net. Each game gets a preset or the colors of its Steam cover, plus its own effect. Close the game and your look comes back. |
| **Get colors from...** | An image you pick, drag or paste, your current wallpaper (Wallpaper Engine or Windows) or any spot on the screen. Images give 3 to 6 vivid colors, solid or natural, previewed before you apply. |
| **Lights off when the PC sleeps** | The lights go dark when you lock the screen, the PC suspends or the monitor turns off, and your look comes back afterwards. On by default under Automation; it works while EasyRGB is open. |
| **Control from your phone** | Scan a QR code and your Android phone or iPhone gets the lights, palette, presets, effects, brightness and speed, plus colors from a photo. No app to install. Off by default, home network only. |
| **Schedules & shortcuts** | Night mode dims at night and restores in the morning. Global shortcuts you choose yourself. |
| **Presets & sharing** | 13 built-in presets (GTA VI, Cyberpunk 2077, Valorant, Vaporwave...) plus your own, which also keep the effect, speed and brightness. Share looks with `EASYRGB1-...` codes and the [community gallery](GALLERY.md). |
| **Palette & keyboard map** | Color combinations, shuffle and drag to reorder. The keyboard card draws each key in its color, and a click on a key gives it its own color. |
| **Recent looks** | Go back to any of your last looks: **Recent**, next to the presets, or the tray icon. |
| **Backup & undo** | Export your settings to a file and import them on another PC. **Undo everything** (with two confirmations) puts the PC back the way it was. |
| **Light, leave it running** | About 50 MB in the background and near 0% CPU with static colors. It sits in the tray next to the clock, so you don't need to quit it: closing the window keeps it running, and choose Quit EasyRGB in the tray menu only if you want to stop it. Animated effects, game mode and schedules work only while it runs. Heavy parts (music, image colors) run only while you use them. |
| **Your language** | English, Portuguese, Spanish, French and Simplified Chinese built in: the app follows Windows, or pick one in the **Settings** tab. Any other language can be translated for you by an AI (*Settings → Translate with AI*). Installer in 30 languages. |

### Control from your phone

<p align="center"><img src="docs/phone.png" width="280" alt="The EasyRGB page on an iPhone: palette, presets and an undo button"></p>

Click the phone icon at the top of the app, turn it on and point your camera at the QR code. Then use your browser's **Add to Home screen**. On iPhone the icon opens full screen. On Android it opens in Chrome with the address bar, because Chrome only installs pages served over HTTPS.

It works only while the phone is on the same Wi-Fi as the PC, and Windows must treat that network as private. The connection inside your network isn't encrypted. The QR code carries a secret key, so don't share a screenshot of it. **Disconnect phones** creates a new key. A phone can change lights and presets and nothing else.

## Extras with AI (optional)

You never need AI to use EasyRGB, but it makes some things faster.

**Change your lights by chatting.** In EasyRGB open *Settings → Connect an AI* and click **Connect** next to
your AI. One click works for **Claude Desktop, Claude Code, Cursor, GitHub Copilot (VS Code), Windsurf, Gemini CLI,
Codex and LM Studio**. Then just ask: *"make everything purple"*, *"keyboard wave in GTA VI colors"*,
*"dim to 30%"*, *"lights off"*. Using another app with MCP? *Other AI* shows the settings to copy
(command `EasyRGB.exe`, argument `--mcp`).

**Ask an AI for colors.** Click **Get colors from... → An AI on this PC**. It copies a ready-made request that tells the AI
where EasyRGB is and how to connect. Paste it into an AI that runs on your PC, describe a mood, and it applies the look.
A chat in the browser can't reach your lights: pick **A chat in the browser** and it gives you colors to paste into the
palette instead.

<details>
<summary><b>MCP server: the tools and the settings for any client</b></summary>

EasyRGB comes with a local MCP server (stdio). It needs no account and no API key, and it talks only to the EasyRGB app on
your PC.

| Tool | What it does |
|---|---|
| `easyrgb_get_status` | Reads the look, the devices with their zones and the presets |
| `easyrgb_apply_look` | Applies colors or a preset, with effect, speed, direction and brightness |
| `easyrgb_set_device` | Changes one device or one zone (only the keyboard, only the RAM) |
| `easyrgb_set_brightness` | Dims or brightens every light |
| `easyrgb_switch_lights` | Turns the lights off, or back on with the same look |
| `easyrgb_save_preset` | Saves the current look, or a palette, as a preset |

```json
{
  "mcpServers": {
    "easyrgb": {
      "command": "C:\\Users\\YOU\\AppData\\Local\\Programs\\EasyRGB\\EasyRGB.exe",
      "args": ["--mcp"]
    }
  }
}
```

*Settings → Connect an AI → Other AI* shows this with the right folder already filled in.
</details>

<details>
<summary><b>Let an AI agent set up everything from source</b></summary>

EasyRGB is also an **almost-ready template**: an AI agent reads [`AGENTS.md`](AGENTS.md), installs everything,
detects your hardware and configures it for *your* PC, asking only which colors you like.

1. Download this repo (**Code → Download ZIP**) and extract it, e.g. to `C:\EasyRGB`.
2. Open an AI agent that can run commands (Claude Code, Codex, Gemini CLI, Cursor...) **in that folder** and paste:

```text
Set up EasyRGB on my PC following the AGENTS.md file in this folder. Do everything yourself, quickly (I'll accept the Windows administrator prompt). Only ask me which color style I like. When done, open the app and tell me in a few lines what you set up. I'll pick the effect later in the app. Answer in my language (if unsure, use my Windows language).
```

The prompt is also in [`START-HERE.txt`](START-HERE.txt) (English and Portuguese).
</details>

<details>
<summary><b>Run from source, commands and tests</b></summary>

**Requirements:** Windows 10/11, [OpenRGB-supported](https://openrgb.org/devices.html) hardware and
[Python 3.11 or newer](https://www.python.org/downloads/). Run `EasyRGB.bat`: the first time it installs official OpenRGB 1.1,
the Python libraries (per Python version) and the PawnIO driver. If ASRock Polychrome starts with Windows, it asks
before turning that off (nothing is deleted). Undo with `Voltar para ASRock (admin).ps1`.

```bash
cd app
python rgb_controller.py detectar            # PC report (JSON) for the AI
python rgb_controller.py configurar pc.json  # save the PC profile
python rgb_controller.py ia look.json        # apply an AI-made look
python rgb_controller.py listar              # devices, zones and chip effects
python rgb_controller.py automacao rules.json
python rgb_controller.py iniciar-com-windows sim
python rgb_controller.py backup / restaurar  # save or restore every setting
python rgb_controller.py autoteste           # checks libraries, audio, screen capture and resources
python mcp_server.py                         # MCP server over stdio
cd ..
python -m unittest discover -s tests -v      # no hardware needed
python tools/build_exe.py                    # builds EasyRGB.exe, zip and EasyRGB-Setup.exe (CI does this on every push)
```

The same commands work as `EasyRGB.exe <command>` in the installed app.
</details>

## Help test your hardware

EasyRGB is fully tested on ASRock motherboards, Kingston FURY RAM and Logitech G keyboards. Razer, Corsair and
SteelSeries work through their own apps (beta), and OpenRGB supports hundreds of other devices: ASUS Aura, MSI
Mystic Light, Gigabyte RGB Fusion, HyperX, NZXT, Cooler Master, Thermaltake, Lian Li, Roccat, Redragon and more.

If you own any of these, a 2-minute test helps everyone:
1. Install EasyRGB and pick a color and an effect for each device.
2. Open a [hardware test report](../../issues/new?template=hardware-test.yml) and tell us what worked.

Something broke? In EasyRGB, open the **Settings** tab and click **Report**. It copies a summary of your PC and devices (no username, no folders) and opens the form above. Paste it there. EasyRGB sends nothing by itself.

Want to help in other ways? See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Copyright (C) 2026 lucianookdp

EasyRGB is free software under the [GNU General Public License](LICENSE), version 3 or (at your option) any later
version. You can use, study, change and share it. If you distribute a changed version, it must stay under the GPL and
come with its source code. There is no warranty.

**Please keep the credit.** If you share EasyRGB or something based on it, the license asks you to keep the `NOTICE` file
and the copyright lines, and to show this in your README or in the app, whichever you prefer:
*Based on EasyRGB by [lucianookdp](https://github.com/lucianookdp/EasyRGB)*. The exact terms are in [`NOTICE`](NOTICE).

Versions up to 1.2.5 were released under the MIT license and keep it. OpenRGB, the PawnIO driver and the Python
libraries in the download keep their own licenses, listed in `THIRD-PARTY-NOTICES.txt` in the EasyRGB folder.

---

<p align="center">If EasyRGB is useful to you, a star on GitHub helps other people find it.</p>

<p align="center"><sub>Built on <a href="https://openrgb.org">OpenRGB</a>, <a href="https://github.com/namazso/PawnIO.Setup">PawnIO</a> and <a href="https://github.com/jath03/openrgb-python">openrgb-python</a>. Use at your own risk. GPL-3.0-or-later.</sub></p>
