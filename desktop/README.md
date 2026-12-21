# Voxora 3.0 Aurora • Windows alpha 3

This branch continues Voxora 2.4.0 at `0cfcd58`. The reference build remains at the repository root. The Rust engine, Tauri 2 shell, Svelte 5 frontend and headless runner live here. Keep 2.4 installed if you use its optional voice packs. Close its audio session before sending from 3.0.

## Try it without a microphone

In the extracted Windows x64 package, keep `WebView2Loader.dll` next to `Voxora.exe`. Open **Voxora.exe**. The WebView2 runtime must be installed. All on-device DSP is local. No account, Python, web server or model download is needed.

1. Leave **Input** on **Test signal** and **Send to** empty. Select headphones, make sure **Hear myself** is on at a low volume, then press **Preview**. Start with **Clear speech** and compare **Deep** and **Bypass**. Clear speech preserves your pitch and sounds close to your own voice. **Effects** and **AI voices** have separate tabs.
2. Open **Soundboard** at the top. Use keys 1–8 inside that window. Each pad has a volume and a local WAV, MP3 or FLAC picker. Only the first 20 seconds of files up to 24 MiB are decoded. A new clip replaces the previous one. Custom clips last until exit.
3. **Stop all** ends capture, send and monitor. Ctrl+Shift+X works with Voxora focused. If you want to speak, explicitly choose your mic and try **Preview** again. Never monitor a microphone through nearby speakers.
4. Optional, with audio stopped, use **Setup guide → Import 2.4 settings** and select the old `valg.json`. This imports the last compatible effect, its intensity, monitor gain capped at 50% and the send buffer into the current session. Mic, cable, system preferences, AI, profile, pitch and EQ stay untouched. Favorites persist separately in the 3.0 WebView.

## Use your 2.4 AI voices

On **Windows x64**, open **AI voices**. If your packs are missing, stop audio and choose **Locate 2.4**. Select the existing Voxora folder containing both `plugins` and `model`. The app checks the original Beatrice 2.0.0-rc.3 plugin and eight banks against the [2.4 manifest](../scripts/voices.py). It remembers only the folder location in its local app data. A missing or modified bank disables the affected voices. Restoring the original files and selecting the folder again rechecks them.

| Tab | Actual model speakers |
| --- | --- |
| Studio | Lina, Maëlle, Skye, Zoé, Ida, Mira, Ella, Nora |
| Anime | Hitsugi, Kurage, Ohoshi, Tsukuyomi, Yomi, Mahiro, Shigure, Yui |

1. Select a voice, your microphone and physical headphones. Turn on **Hear myself** at a low volume. Press **Preview**.
2. Choose **Measure pitch → Record 5 s** and speak normally for five seconds. The estimate uses your mic before conversion. **Play back** lets you hear the converted voice. If the measured value differs from your setting, choose **Use … Hz** to apply it. Reloading the voice clears the take. The pitch setting stays active across voices for this session.
3. Listen again and adjust **Clarity**. This affects converted audio only. If detection is unreliable, try a longer continuous phrase within the five seconds or adjust **Your natural pitch** manually. Stop preview before sending.

Only private AI microphone preview measures pitch. No measurement runs while sending, playing a test signal or using DSP. The processor runs locally on the CPU. Each new voice is verified and warmed up in the background. One conversion feeds both outputs. After unmuting, Voxora withholds the first 150 ms of converted speech from the send output to clear buffered speech. If loading or processing fails, the app stops the route. Avoid selecting a separate physical mic in your call app.

No model, plugin, recording or private folder path is distributed with the alpha. The portable app can read a local, unbundled `voice-root.txt` beside the executable containing an absolute 2.4 path. The CLI also accepts `VOXORA_24_ROOT`. **Credits & terms** and [Stemmer.txt](../Stemmer.txt) describe personal-use and attribution requirements. Keep the original model cards and notices. Linux and macOS retain the DSP path.

## Hear your own voice

With audio stopped, choose your physical mic under **Input** and your headset under **Headphones**. Check **Hear myself**, then press **Preview** for local listening without sending. Under **Audio routing**, open **Voice test → Record 5 s**. Speak, wait for **Take ready**, then choose **Play back**. The headphones play your processed take once and return to live monitoring. The take excludes soundboard audio and stays in memory. **Clear**, mute, stop, turning monitoring off or changing headphones discards it.

During **Start send** you can select headphones or toggle **Hear myself** without restarting the mic. **Playback goes to the headphone output only. The call still receives the live signal while you record and listen.** Use Preview for a private test. Choose the physical headset if a separate software mixer duplicates the voice in your call.

## Send to another app

Stop preview and choose an existing virtual playback device. Keep **Headphones** off unless you want to hear yourself. Select the matching recording device in the receiving app, then press **Start send**. Voxora never changes the system defaults. Verify the test signal before switching to a physical mic. A pinned physical mic in another app bypasses Voxora, including its mute.

| Route | Voxora **Send to** | Recipient app input |
| --- | --- | --- |
| HitPaw | Line (HitPaw Virtual Audio) | Microphone (HitPaw Virtual Audio) |
| SteelSeries | SteelSeries Sonar - Microphone | SteelSeries Sonar - Microphone |
| VB-CABLE | CABLE Input | CABLE Output |
| Linux helper | Voxora Send | Voxora Mic |
| macOS candidate | BlackHole 2ch | BlackHole 2ch |

- **Discord** — User Settings → Voice & Video → Input Device. Use the mic test and then ask a consenting listener to check. If words disappear, compare noise suppression, echo cancellation, gain control and push-to-talk one at a time.
- **OBS** — Sources → Add → Audio Input Capture. Choose the matching recording endpoint and disable duplicate mic inputs. Check the recording locally.
- **Games** — Choose that recording endpoint under voice chat input. If the game only uses the system default, configure it yourself before launch. Verify after reopening.
- **Browsers** — Select that endpoint in the call's audio settings or the browser's microphone settings. Grant the intended site permission and rejoin. Verify with another endpoint.

**Mute send** cuts speech to the call and cancels soundboard clips. The private voice monitor continues. **Stop all** ends both. The physical mic can still be picked up independently in a hardware mixer, Sonar or the calling app. Check for duplicate feeds. **Bypass** transmits your original voice. Effects can leave recognizable traits.

If the route breaks, stop, reconnect and refresh devices. Check microphone consent, endpoint availability, shared access and device format. Try 48 kHz mono/stereo. Bluetooth hands-free mode may expose different endpoints. Fast starts at four 10 ms blocks and increases to seven on starvation. After 30 seconds of healthy buffering it tries once per stream to lower the target gradually. If the call still skips, stop and try Stable. It starts at seven blocks. Use Diagnostics for actual queue levels, overruns and callback deadlines. The effect delay alone excludes buffering, virtual routing and the network.

## Source builds

Run from this directory. See [CI.md](CI.md) for prerequisites and [PIPEWIRE.md](PIPEWIRE.md) for the temporary Linux bridge. Use stable Rust, a C++17 compiler and Node 24.16.0. Windows CI targets MSVC. On the development PC the untracked `dev.ps1` sets up the existing portable Rust GNU and LLVM-MinGW tools for one PowerShell session.

```powershell
npm --prefix ui ci
npm --prefix ui run check
npm --prefix ui test
npm --prefix ui run build
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace --all-targets
cargo test --locked --release -p voxora-io --lib -- --ignored
cargo test --locked --release -p voxora-desktop compressed_synthetic_clips -- --ignored
cargo build --locked --release --workspace
.\target\release\voxora-desktop.exe
```

Only the optional compressed-clip test requires FFmpeg. To create an unsigned portable ZIP and a per-user Windows installer, run `.\scripts\Package-Windows.ps1 -Installer` with PowerShell 7.2 or later after npm install. The first NSIS bundle needs the Tauri tool downloads. A portable build can be removed by closing it and removing its extracted folder. For an installed alpha use Windows Installed apps → Voxora 3 Aurora → Uninstall. User data for `com.amurpk2.voxora3` is separate. Existing virtual drivers are managed by their owners.

## Reproducible audio checks

The CLI runs without Tauri. Use `cargo build --release --locked -p voxora-cli` if you only need headless tests.

```powershell
$cli = '.\target\release\voxora-cli.exe'
& $cli devices
& $cli effects
& $cli bench all 5
& $cli bench radio 1800
& $cli bench feminine 1800
& $cli analyze
& $cli render bypass dry.wav
& $cli render radio radio.wav dry.wav
& $cli render feminine feminine.wav dry.wav
```

Rendering accepts 48 kHz mono/stereo WAV up to two minutes and refuses to overwrite files. Each output is mono 16-bit PCM with nominal shifter latency trimmed. An optional input to `analyze` is an 8–120 second WAV with speech and brief pauses. Without a file it measures a synthetic fixture. See [DSP and analysis](crates/core/README.md) for parameters and limits.

**Local two-client check** — Stop other senders, leave calls and verify the chosen cable is idle. In terminal 1, use the exact playback ID from `devices`. In terminal 2 choose the corresponding virtual capture ID. Use no physical mic for this check. Keep IDs quoted.

```powershell
.\target\release\voxora-cli.exe live --send '<playback-ID>' --effect clean
```

```powershell
cargo build --locked --release -p voxora-io --example virtual_reader
.\target\release\examples\virtual_reader.exe --verify '<virtual-capture-ID>' --effect clean --seconds 12
```

Match the effect ID at both ends. The reader checks 6–60 seconds of level windows in memory for the synthetic amplitude pattern. It does not retain a recording or measure one-way delay. Type `status`, `mute`, `unmute`, `effect deep`, then `stop` in terminal 1. An explicit mic preview looks like `voxora-cli live --mic '<physical-ID>' --monitor '<headphone-ID>' --effect radio`. The sender stops on EOF.

## Reproduce the AI tests

Run these from `desktop` on Windows x64 with a complete local 2.4 installation. Replace the example path with its root folder. These commands use generated samples and do not open audio devices.

```powershell
$env:VOXORA_24_ROOT = 'D:\Voxora'
.\target\release\voxora-cli.exe voices
cargo test --locked --release -p voxora-ai --all-targets -- --include-ignored
cargo run --locked --release -p voxora-ai --example benchmark -- all 4
cargo run --locked --release -p voxora-ai --example benchmark -- ai:skye 60
cargo run --locked --release -p voxora-ai --example benchmark -- ai:yomi 60
```

For a local cable check, reuse the two-client procedure above with `--effect ai:skye` or `--effect ai:yomi` on **both** ends. Set the same root in each terminal and leave the default input pitch at 125 Hz. The reader computes the expected pattern through a second, independent model instance before opening the specified virtual capture endpoint. No AI assets are needed for the regular DSP tests.

See [PROGRESS.md](PROGRESS.md) for measured results, limitations and the next tests.
