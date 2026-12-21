# Voxora 3.0 Aurora • Windows alpha 2

This branch continues Voxora 2.4.0 at `0cfcd58`. Everything required by the reference build remains at the repository root. The Rust engine, Tauri 2 shell, Svelte 5 frontend and headless runner live here while the migration is underway. Keep 2.4 installed for AI voices and full personal tuning. Avoid sending from both versions at once.

## Try it without a microphone

In the extracted Windows x64 package, keep `WebView2Loader.dll` next to `Voxora.exe`. Open **Voxora.exe**. The WebView2 runtime must be installed. All on-device DSP is local. No account, Python, web server or model download is needed.

1. Leave **Input** on **Test signal** and **Send to** empty. Select headphones, make sure **Hear myself** is on at a low volume, then press **Preview**. Start with **Clear speech** and compare **Deep** and **Bypass**. Clear speech preserves your pitch and sounds close to your own voice. All 3.0 effects use local DSP. AI voices are available in 2.4.
2. Open **Soundboard** at the top. Use keys 1–8 inside that window. Each pad has a volume and a local WAV, MP3 or FLAC picker. Only the first 20 seconds of files up to 24 MiB are decoded. A new clip replaces the previous one. Custom clips last until exit.
3. **Stop all** ends capture, send and monitor. Ctrl+Shift+X works with Voxora focused. If you want to speak, explicitly choose your mic and try **Preview** again. Never monitor a microphone through nearby speakers.
4. Optional, with audio stopped, use **Setup guide → Import 2.4 settings** and select the old `valg.json`. This imports the last compatible effect, its intensity, monitor gain capped at 50% and the send buffer into the current session. Mic, cable, system preferences, AI, profile, pitch and EQ stay untouched. Favorites persist separately in the 3.0 WebView.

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

See [PROGRESS.md](PROGRESS.md) for measured results, limitations and the next tests.
