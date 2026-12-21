> **Voxora 3.0 Aurora · Alpha 3** lives in [desktop/](desktop/README.md) on this branch. On Windows x64, the new [AI voices tab](desktop/README.md#use-your-24-ai-voices) uses all 16 voices from an existing 2.4 installation. It adds private pitch measurement and headphone preview. See [test results](desktop/PROGRESS.md) for current limits. The installer and guide below are for stable **2.4.0**.

<p align="center">
  <img src="docs/hero.png" alt="Voxora · Real-time voice changer for Windows" width="100%">
</p>

<p align="center">
  <strong><a href="https://github.com/AmurPK2/Voxora/releases/download/v2.4.0/Voxora-Setup-2.4.0.exe">Download Voxora for Windows (.exe)</a></strong>
  &nbsp; · &nbsp; <a href="#first-call">First call</a>
  &nbsp; · &nbsp; <a href="docs/audio.md">Audio &amp; latency</a>
  &nbsp; · &nbsp; <a href="#optional-ai-voices">AI voices</a>
  &nbsp; · &nbsp; <a href="https://github.com/AmurPK2/Voxora/issues">Report an issue</a>
</p>

# Voxora

Change your voice in games, calls and meetings. Hear the result in your headphones and send it to any Windows app that accepts a microphone. Voice processing runs locally without an account or an API key.

**[Get Voxora 2.4.0 for Windows x64](https://github.com/AmurPK2/Voxora/releases/download/v2.4.0/Voxora-Setup-2.4.0.exe)** · One installer, about 14 MB. Choose your voices once. No separate Python setup, command line or manual model downloads.

![Voxora with Skye selected, live routing and voice tuning controls](docs/voxora.png)

| Feature | What you can do |
| --- | --- |
| **Effects** | Start with nine built-in effects. Adjust pitch, tone, level and effect strength. |
| **My voice** | Read a short passage once to tune every installed preset. Review, reset or undo your tuning. |
| **Soundboard** | Play eight built-in sounds or assign local WAV, MP3 and FLAC clips. Press 1–8 on the Soundboard tab. |
| **AI voices** | Add 16 optional voices across two banks. Compare delivery styles in Voice lab. The screenshot shows these packs installed. |
| **Live routing** | Send to an existing virtual microphone and control headphone volume separately. See which input Discord has open. |

## Install

1. Run **[Voxora-Setup-2.4.0.exe](https://github.com/AmurPK2/Voxora/releases/download/v2.4.0/Voxora-Setup-2.4.0.exe)** on Windows x64. Allow 1 GB of free space and an internet connection during setup.
2. Choose **Install all 25** for the full app or **9 effects only** for a lighter install.
3. Choose **Open Voxora**. Next time, use the desktop or Start menu shortcut. Local voice processing works offline.

| Choose | What setup installs | One-time download after launch |
| --- | --- | ---: |
| Install all 25 | 9 effects, 16 AI voices, soundboard and Voice lab | ~350 MB |
| 9 effects only | 9 effects and the soundboard | ~140 MB |

Setup includes a private copy of Python. It checks the files downloaded from PyPI, Project Beatrice and Hugging Face before installing them. Retry reuses completed components. The installer is unsigned. See [release notes and checksum](https://github.com/AmurPK2/Voxora/releases/latest).

**For calls** you need a virtual microphone. Setup detects supported devices. If none are found, choose **Set up VB-CABLE** after installation. Windows asks for permission to open the separate driver installer. Finish that setup and restart Windows. [VB-CABLE](https://www.vb-cable.com/) by VB-Audio is donationware. Contributions are welcome. Review [VB-Audio’s terms](https://vb-audio.com/Services/licensing.htm) for professional use. Headphone monitoring works without a virtual mic.

<details>
<summary>Existing installs, adding voices and removing Voxora</summary>

Already running the complete 2.3.0 app? Your current shortcut and local presets still work. The new setup uses a separate per-user folder at `%LOCALAPPDATA%\Programs\Voxora` and leaves previous source folders in place. Keep using your current copy if you do not want a second installation.

To add AI later, close Voxora and run the installer again. Choose **Add AI voices** and review the terms. To remove this per-user copy, close the app, back up any tuning or converted samples you want to keep, then remove the installed Voxora folder and its shortcuts. A separately installed virtual cable is managed by its publisher.

</details>

## First call

1. Select your **physical microphone** and **headphones**. In **Effects**, pick a preset. Use **Preview** with a speech clip to listen privately.
2. Select **Virtual mic**. Supported routes include VB-CABLE, SteelSeries Sonar Microphone and HitPaw Virtual Audio. Use only one sender on that route.
3. Keep Discord or your game on **Default** input. Enable **System-wide**, then press **Start**. Voxora changes the Windows input while the session is active.
4. Check for **Discord · Virtual mic in use** during a desktop call. If the wrong input stays open, reconnect or choose the matching virtual recording device. [See the routing guide](docs/audio.md).
5. **Stop** or **Esc** restores the previous Windows microphone. Mute your call first if you want to avoid sharing your regular voice.

For private listening, turn off **System-wide** and leave **Hear myself** on. **Monitor** controls only the headphones. **Volume** changes both outputs.

## Optional AI voices

**Install all 25** fetches the required versions directly from their publishers. Some voices are for personal, non-commercial use only. Review [the credits](Stemmer.txt) and each publisher’s terms before installing or sharing converted speech.

Run **My voice** to check the additional presets against your own reading. Try **Natural** for a baseline, **Revoice** for register-dependent resonance or **Expressive** for more pitch movement. Converted speech can retain recognizable aspects of your delivery.

## Privacy

- **My voice** processes a reading in memory and saves numeric settings and an undo snapshot locally. **Voice lab** saves converted comparisons only when you choose to record them.
- Device choices, soundboard file paths and personal tuning live in `valg.json`. The temporary microphone recovery file lets Voxora restore the old input after a restart.
- Discord detection checks local Windows capture sessions during system-wide use. Your calling app controls transmission to other people.
- Keep recordings, settings, models and machine-specific logs out of issue reports.

## Build from source

For contributors only. Source builds require standard CPython 3.14 x64 and Git.

```powershell
git clone https://github.com/AmurPK2/Voxora.git
cd Voxora
.\scripts\setup.ps1
.\Voxora.exe
```

The build uses the Windows .NET Framework 4.x compiler and a project-local Zig compiler. If Python discovery fails, pass `-Python "C:\path\to\python.exe"` to setup. Use `.\scripts\build.ps1` for subsequent offline builds with Voxora closed. See the [DSP notes](dsp/README.md) and [offline test commands](docs/audio.md#offline-checks).

To package the single Windows installer, use `.\.venv\Scripts\python.exe scripts\package.py` after building. The package builder downloads and verifies the embeddable Python archive. For offline import into a source build, see [the setup guide](docs/setup.md).

Built by [@AmurPK2](https://github.com/AmurPK2). See [third-party notices](docs/credits.md) for dependency and voice credits.
