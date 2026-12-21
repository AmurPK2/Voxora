<p align="center">
  <img src="docs/hero.png" alt="Voxora · Real-time voice changer for Windows" width="100%">
</p>

<p align="center">
  <strong><a href="https://github.com/AmurPK2/Voxora/releases/latest">Download for Windows</a></strong>
  &nbsp; · &nbsp; <a href="#first-call">First call</a>
  &nbsp; · &nbsp; <a href="docs/audio.md">Audio &amp; latency</a>
  &nbsp; · &nbsp; <a href="#optional-ai-voices">AI voices</a>
  &nbsp; · &nbsp; <a href="https://github.com/AmurPK2/Voxora/issues">Report an issue</a>
</p>

# Voxora

Change your voice in games, calls and meetings. Hear the result in your headphones and send it to any Windows app that accepts a microphone. Voice processing runs locally without an account or an API key.

**2.3.0 Aurora** brings a shorter send buffer, automatic recovery after a stall and a new *Revoice* setting for local AI voices.

![Voxora with Skye selected, live routing and voice tuning controls](docs/voxora.png)

| Feature | What you can do |
| --- | --- |
| **Effects** | Start with nine built-in effects. Adjust pitch, tone, level and effect strength. |
| **My voice** | Read a short passage once to tune every installed preset. Review, reset or undo your tuning. |
| **Soundboard** | Play eight built-in sounds or assign local WAV, MP3 and FLAC clips. Press 1–8 on the Soundboard tab. |
| **AI voices** | Add 16 optional voices across two banks. Compare delivery styles in Voice lab. The screenshot shows these packs installed. |
| **Live routing** | Send to an existing virtual microphone and control headphone volume separately. See which input Discord has open. |

## Install

Use Windows x64 and standard **[Python 3.14 x64](https://www.python.org/downloads/windows/)**. Setup downloads pinned dependencies into the extracted app folder. Use a writable folder and keep its contents together.

1. Download **Voxora-2.3.0-Windows-x64.zip** from [Releases](https://github.com/AmurPK2/Voxora/releases/latest) and extract it.
2. Open PowerShell in the extracted folder. Run `.\scripts\setup.ps1 -UsePrebuilt` once.
3. Open **Voxora.exe**. The microphone starts off.

The Windows ZIP includes the native effect engine and launcher. The source archive builds them locally. Both require Python. For system-wide audio, install a compatible virtual audio device separately. Headphone monitoring works without one.

<details>
<summary>Install the Windows ZIP with Python commands</summary>

If local policy prevents PowerShell scripts from running, use the Python launcher from the extracted release folder.

~~~powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\Voxora.exe
~~~

</details>

## First call

1. Select your **physical microphone** and **headphones**. In **Effects**, pick a preset. Use **Preview** with a speech clip to listen privately.
2. Select **Virtual mic**. Supported routes include VB-CABLE, SteelSeries Sonar Microphone and HitPaw Virtual Audio. Use only one sender on that route.
3. Keep Discord or your game on **Default** input. Enable **System-wide**, then press **Start**. Voxora changes the Windows input while the session is active.
4. Check for **Discord · Virtual mic in use** during a desktop call. If the wrong input stays open, reconnect or choose the matching virtual recording device. [See the routing guide](docs/audio.md).
5. **Stop** or **Esc** restores the previous Windows microphone. Mute your call first if you want to avoid sharing your regular voice.

For private listening, turn off **System-wide** and leave **Hear myself** on. **Monitor** controls only the headphones. **Volume** changes both outputs.

## Optional AI voices

The voice packs and Beatrice plugin are distributed separately by their authors. The complete set enables the AI tabs and Voice lab. Some voices have personal or non-commercial terms. Review [the credits](Stemmer.txt) and the original terms for your intended use.

Run the first command to see the exact source links and versions. Place the specified Windows plugin and eight voice packs in a dedicated folder, close Voxora and run the remaining commands with your folder path.

```powershell
.\.venv\Scripts\python.exe scripts\voices.py --sources
.\.venv\Scripts\python.exe scripts\voices.py --import-from "D:\VoxoraPacks"
.\.venv\Scripts\python.exe scripts\voices.py --check
```

Reopen Voxora and run **My voice** to check the additional presets against your own reading. Try **Natural** for a baseline, **Revoice** for register-dependent resonance or **Expressive** for more pitch movement. Converted speech can retain recognizable aspects of your delivery.

## Privacy

- **My voice** processes a reading in memory and saves numeric settings and an undo snapshot locally. **Voice lab** saves converted comparisons only when you choose to record them.
- Device choices, soundboard file paths and personal tuning live in `valg.json`. The temporary microphone recovery file lets Voxora restore the old input after a restart.
- Discord detection checks local Windows capture sessions during system-wide use. Your calling app controls transmission to other people.
- Keep recordings, settings, models and machine-specific logs out of issue reports.

## Build from source

```powershell
git clone https://github.com/AmurPK2/Voxora.git
cd Voxora
.\scripts\setup.ps1
.\Voxora.exe
```

The build uses the Windows .NET Framework 4.x compiler and a project-local Zig compiler. If Python discovery fails, pass `-Python "C:\path\to\python.exe"` to setup. Use `.\scripts\build.ps1` for subsequent offline builds with Voxora closed. See the [DSP notes](dsp/README.md) and [offline test commands](docs/audio.md#offline-checks).

Built by [@AmurPK2](https://github.com/AmurPK2). See [third-party notices](docs/credits.md) for dependency and voice credits.
