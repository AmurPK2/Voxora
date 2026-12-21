# Voxora 3.0 Aurora • Alpha 3 verification

Windows-first migration from v2.4.0, branch `rewrite/rust`. The alpha remains in testing. No drivers were installed, no default devices were changed and the old installation was left intact. Use the [build, routing and benchmark commands](README.md) to reproduce these checks.

## Alpha 3 on Windows

On 2026-12-22 the AMD Ryzen 5 9600X Windows x64 test PC ran all 16 existing 2.4 voices offline. The engine hosts the local Beatrice VST3 directly with the [Rust vst3 bindings](https://docs.rs/vst3/0.3.0/vst3/) and follows the [VST3 processor lifecycle](https://steinbergmedia.github.io/vst3_doc/vstinterfaces/classSteinberg_1_1Vst_1_1IAudioProcessor.html). All 75 pack members matched the 2.4 manifest. No model was retrained or redistributed. The Windows plugin is optional.

The model processes persistent 10 ms mono blocks at 48 kHz. Model loading, verification and eight warm-up blocks run outside the audio thread. A single conversion feeds send and monitor. Gain recovery is bounded, weak endings have a short hold, and output EQ reduces low mids and lifts consonants. Changing clarity never mixes microphone audio back in. A private five-second microphone preview can suggest natural pitch before conversion. Applying the suggestion explicitly retunes the active voice and replaces its state.

### Offline inference

The generated source was a pulsed vowel around 110 Hz. The table shows per-block wall times in ms. Startup includes file verification and warm-up. Offline runs execute as quickly as possible.

| Input | Startup ms | p50 | p95 | p99 | Max | Blocks ≥10 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| All 16 voices, 4 s each, range across voices | 94.5–149.1 | 0.337–0.426 | 0.388–0.498 | 0.415–0.682 | 0.868 | 0 / 6,400 |
| Skye, 60 s | 149.6 | 0.414 | 0.520 | 0.606 | 1.003 | 0 / 6,000 |
| Yomi, 60 s | 163.6 | 0.428 | 0.673 | 0.833 | 2.336 | 0 / 6,000 |

The four-second runs measured processor envelope delay around 35 ms at 5 ms resolution. The earlier 2.4 figure of 65 ms includes its queues. Subtracting the two would overstate any improvement. Maximum absolute pitch error was 5.6 Hz on this synthetic source. These tests cannot judge speaker likeness, natural consonants or the user's microphone.

### Virtual route and checks

Two 12-second synthetic runs used the local WASAPI HitPaw pair at 44.1 kHz stereo, Fast send, no physical mic or monitor. The separate reader measured envelope correlations of 0.980 for Skye and 0.984 for Yomi with no suspected 10 ms gaps. The sender recorded zero AI deadline misses, underruns and overruns. Both runs also exercised mute, unmute, a switch to the other voice and stop. The receiver in a real call has not been evaluated.

All 71 Rust tests passed including the optional native model checks. All 27 UI tests passed against a simulated engine. Local formatting, Clippy, Svelte checks, Windows production builds and ZIP file verification passed. The unsigned installer was built without installation. Calibration tests covered synthetic 44.1 kHz and 48 kHz input, quiet input, private preview and explicit clearing. AI is currently Windows x64 only. The [previous Alpha 2 CI run](https://github.com/AmurPK2/Voxora/actions/runs/50923234043) passed on Windows and stopped at the lint step on Linux and macOS. These platforms remain unverified.

## Alpha 2 on Windows

Tested 2026-12-22 on the Windows x64 machine described below. Both WASAPI runs used the production CLI with a generated signal, Fast buffering, intensity 0.8 and send gain 0.8. Each run used a separate reader for 12 seconds on the idle HitPaw capture endpoint at 44.1 kHz stereo. Both had zero reported underruns, overruns and callback deadline misses. Mute emptied the send queue and reduced the send peak to zero.

| Effect | Reader envelope correlation | Suspected 10 ms gaps | Peak | Max callback work |
| --- | ---: | ---: | ---: | ---: |
| Clear speech | 0.968 | 0 | 0.1255 | 26 µs |
| Deep | 0.971 | 0 | 0.1840 | 41 µs |

These checks confirm local signal continuity over short intervals. They cannot establish speech quality, the cause of a specific caller's problem or end-to-end latency. No physical mic, headphone playback or remote call was used.

- **Microphone and buffering.** A simulated 0.5 ms offset between stereo channels previously cancelled a 1 kHz tone. Capture now follows one usable channel. Tests also cover 2,048-frame requests at 44.1 kHz, exact packet boundaries and a one-frame shortage. In the 90-second simulation the queue after one 50 ms stall settled near 31 ms instead of staying near 60 ms. Windows processing now requests MMCSS Audio scheduling when available.
- **Listening.** Simulated tests verify headphone changes during send, independent send and playback, private five-second review, mute and clearing. They also verify queued speech is discarded when leaving Clear speech for Deep. The Soundboard button and the DSP-only label are visible on the main screen.
- **Timing.** Two offline sweeps covered 23 modes including bypass, 500 measured blocks per mode. The first had one 34.43 ms block on Tiny creature. A separate 6,000-block run of that effect peaked at 0.76 ms, and the second sweep had no blocks at or above 10 ms. A short benchmark cannot rule out intermittent stalls.
- **Build.** All 53 Rust tests passed in release mode including ignored cases and reader tests. All 16 UI tests passed with the fake engine. Rustfmt, Clippy, Svelte checks and production builds passed. The four files in the portable ZIP matched their source files by SHA-256. The unsigned NSIS installer was built locally and left uninstalled.

## Alpha 1 Windows results

Test host on 2026-12-21: Windows x64 build 26300, AMD Ryzen 5 9600X, stable Rust 1.100.1 for x86_64-pc-windows-gnu with LLVM-MinGW, Node 24.16.0. CPU processing only. The release binaries include the UI and native shifter. The portable folder includes the matching WebView2 loader. The unsigned NSIS installer was built but never installed. The portable ZIP was checked against the individual files.

| What was tested | Observed result | Boundary |
| --- | --- | --- |
| Reference 2.4 on this PC | Fast queue, jitter and latency checks passed. Dame, Skye and Yomi each measured 65 ms with a 5 ms resolution. Muted processor peak was zero. | Synthetic Python session, no device or network |
| 3.0 Windows discovery | WASAPI reported seven playback and four capture endpoints, including Arctis, Lenovo, Sonar and HitPaw | Enumerated devices, no physical mic opened |
| 3.0 synthetic Radio → Line (HitPaw Virtual Audio) → separate reader on Microphone (HitPaw Virtual Audio) | Two six-second runs. Envelope correlation 0.961 then 0.979. No suspected 10 ms gaps. Final RMS 0.0438 per channel, peak 0.1486 and channel difference 0.0000. | Real local virtual endpoints, WASAPI 44.1 kHz stereo f32, Fast, gain 0.8. No Discord verification or latency estimate |
| Final sender after reader check | Mute reduced send peak and queued audio to zero, then unmute, switch to Deep and stop. No underruns, overruns or callback deadline misses. Maximum measured app callback work 21 µs. | About eight seconds total. Handler time excludes driver overhead. Monitor off |
| Deterministic DSP sweep | All 21 effects and bypass produced finite output with zero 10 ms overruns over 500 measured blocks per mode | CPU timing after 50 warm-up blocks, generated fixture |
| Rust tests | 36 passed including drift matrix, WAV, MP3, FLAC, DSP, analysis, controls, legacy import and mute during clip playback | Release, all targets, including ignored tests. FFmpeg generated in-memory codec fixtures |
| Frontend | 12 tests passed with a deterministic fake. Strict Svelte/TypeScript check, production build, rustfmt and Clippy passed. | Simulated devices at 800×600, 1140×760 and 1440×900. Windows smoke test on the earlier native build verified effect selection and the HitPaw device hint. The final pad dialog was exercised in a headless browser |
| Clock and stall simulations | 36 × 180 s at 44.1, 48 and 96 kHz, ±100 and ±300 ppm. No overflows. Fast recovered by moving from four to seven blocks after one underrun in each 50 ms case. Stable and Fast with 20 ms stalls had none. | Accelerated software test, independent monitor and sender. No hotplug or sleep test |

For the old baseline, run these commands from a complete 2.4 checkout with its private environment, model assets and plugin. All use generated fixtures.

```powershell
.\.venv\Scripts\python.exe -B tests\fast_queue.py
.\.venv\Scripts\python.exe -B tests\tx_jitter.py
.\.venv\Scripts\python.exe -B tests\latency_probe.py
```

### Sustained processing costs

Each row is 180,000 ten-millisecond blocks of audio run as fast as possible, with 50 warm-up blocks excluded. Timings in milliseconds cover one DSP call. The first run overlapped compilation. The second ran without compilation. These tests do not establish continuous 30-minute playback, dropout rates, measured capture-to-reader latency or achievement of the release targets.

| Mode | Load | p50 | p95 | p99 | Max | Blocks ≥10 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Radio | Build | 0.0108 | 0.0125 | 0.0203 | 2.2589 | 0 |
| Feminine | Build | 0.2907 | 0.4231 | 1.1619 | 12.9467 | 5 |
| Radio | Repeat | 0.0079 | 0.0120 | 0.0176 | 1.5737 | 0 |
| Feminine | Repeat | 0.2493 | 0.3267 | 0.6461 | 15.4100 | 1 |

The shifted path has a nominal 2,160-sample delay at 48 kHz. A queue, asynchronous output resampler, optional input rate conversion and the driver add delay. Fast and Stable control the jitter reserve. These costs cannot be compared directly with the old 65 ms measurement.

## Migration checklist

| Area | Implemented in 3.0 | Remaining |
| --- | --- | --- |
| Audio | Native headless runner and Tauri service. Bounded SPSC queues, worker, independent DSP states, adaptive resampling, mute generations, safety checks and counters | Real microphone evaluation, unplug/sleep recovery matrix, tighter device timestamp tracking and receiver delay percentiles |
| DSP | Nine reference effects and thirteen new designs, including Clear speech. Signalsmith and Linear from the reference tree with their MIT notices. No model downloads | Level-matched listening in Norwegian and English, advanced tuning, undo, preset export and profile calibration |
| Studio | Aurora controls, preview, headphone changes during send, five-second voice test, favorites, filtering, effect intensity, send/monitor gains, routing guidance, diagnostics, emergency stop while focused | Full Voice Lab, personal EQ, background tray mode, global shortcuts and persistent presets |
| Soundboard | Eight synthesized pads, WAV/MP3/FLAC file selection, local gain, reset, stop and keys 1–8. Cancelled clips cannot resume on unmute | Custom files and levels are session-only. One clip plays at a time |
| AI voices | All 16 local speakers in eight banks, Windows x64, live switching, one inference for two outputs, clarity, optional pitch measurement and verified local folder selection | Longer load tests, listening trials, cross-platform runtime and full Voice Lab parity |
| Compatibility | Opt-in import of four settings. Legacy application, packs and settings preserved | AI personal profiles and routes stay in 2.4. No automatic switchover |
| Platform | Windows binary and NSIS, cross-platform CI definition, Linux PipeWire helper and CPAL backend, Core Audio via CPAL on macOS | Native Linux and macOS builds, route tests, packaging, signing, rights review and CI execution |

## Model and dependency notes

The [Project Beatrice](https://prj-beatrice.com/) Windows x64 VST3 2.0.0-rc.3 uses TOML, separate binary tensors and per-bank assets. See [the importer](../scripts/voices.py) and [speaker restrictions](../Stemmer.txt). Model assets and user recordings are excluded from the alpha. Keep all original notices with the optional packs. The AI host stops on verification or processing errors. There is no live AI fallback to unprocessed audio.

Current locked builds use [Tauri](https://github.com/tauri-apps/tauri) 2.13.1, [Svelte](https://github.com/sveltejs/svelte) 5.63.0, [CPAL](https://github.com/RustAudio/cpal) 0.18.2, [rtrb](https://github.com/mgeier/rtrb) 0.4.1, [Rubato](https://github.com/HEnquist/rubato) 0.16.2, [Hound](https://github.com/ruuda/hound) 3.5.1, [Symphonia](https://github.com/pdeljanov/Symphonia) 0.5.5 and [rfd](https://github.com/PolyMeilex/rfd) 0.15.4. See both lockfiles and the generated NOTICES.txt for package versions, source links and available notices. Review all licenses, source availability requirements, model rights, branding and redistribution terms before a public release.

## Next verification

1. Add common-clock timestamps and unique markers to the synthetic sender and receiver. Measure p50, p95 and p99 from capture through each virtual route. Repeat for 30 real minutes with rapid switching, soundboard, UI stalls and added CPU load. Track memory, CPU, deadline misses and discontinuities.
2. With permission, compare the same take at dry input, processed send, a separate virtual reader and a consenting remote client. Compare English and Norwegian consonants, pauses and low voices. Isolate changes in call processing one at a time. No caller-side or human listening claims yet.
3. Run the [Linux bridge check](PIPEWIRE.md). On macOS, build on Apple Silicon, grant mic consent only for a deliberate test and verify an existing BlackHole route, channel mapping, unplug and sleep recovery. Never change defaults automatically.
