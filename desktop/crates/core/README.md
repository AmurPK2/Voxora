# Voxora DSP and voice analysis

Run the following commands from `desktop/` with stable Rust and a C++17 compiler. They use synthetic input only.

```sh
cargo test --locked -p voxora-core
cargo test --locked -p voxora-core fixture_has -- --nocapture
cargo test --locked -p voxora-core all_presets -- --nocapture
cargo clippy --locked -p voxora-core --all-targets -- -D warnings
```

## Live worker

Create one `Processor` per independent stream. Supply consecutive blocks of 480 mono f32 samples at 48 kHz. Keep the object alive across calls. Intensity is a 0–1 control for colour, modulation and echo. Changes ramp over ten milliseconds. The pitch and formant offsets stay active at zero intensity, as in 2.4. Low intensities on unshifted effects can sound very close to your natural voice. Explicit bypass sanitizes nonfinite and out-of-range samples and passes valid normalized audio through unchanged.

The first nine effects after bypass use the English labels from the 2.4 studio. Their base pitch and formant offsets come from `effects.py`. The new engine smooths input gain, applies no default +3 dB output boost and skips the native shifter on Radio. User calibration, manual pitch offsets, AI conversion and personal EQ are outside this processing path.

| New effect | What changes |
|---|---|
| Warm narrator | Boosts 190 Hz, eases 3.1 kHz and compresses peaks |
| Bright conversation | Removes low-mid buildup and adds 3.3 kHz presence |
| Low radio host | Lowers pitch and formants, then applies broadcast EQ, compression and saturation |
| Soft studio | Reduces strong sibilants with a separate high-frequency envelope |
| Crisp announcer | Rolls off rumble, lifts consonants and compresses for even delivery |
| Vintage telephone | Narrows bandwidth and adds a 1.38 kHz handset resonance |
| Intercom | Adds a 750 Hz speaker peak, soft drive and a 41 ms reflection |
| Tiny creature | Raises pitch and formants, then modulates a 2.8–3.9 ms delay at 8 Hz |
| Giant | Lowers pitch and formants with low-pass filtering and 149 ms cavern reflections |
| Spectral double | Mixes in a continuously drifting 16–27 ms copy |
| Synth vocoder | Transfers 12 speech-band envelopes to a three-note sawtooth carrier |
| Space pilot | Combines radio filtering, 47 Hz modulation and a short negative-feedback delay |
| Clear speech | Preserves pitch, removes rumble below 46 Hz and gently reduces boxiness around 330 Hz |

### Clear speech for calls

Choose `clean` when you want your natural voice. A fixed 46 Hz high-pass filter protects the lower register. Intensity adjusts a broad 330 Hz cut with Q 0.95, reaching −2.8 dB at full strength. Below 0.72 peak the signal stays linear, with a soft knee limiting stronger peaks to 0.89 before any external gain or mixing. This path has no automatic gain, pitch shift, formant shift, delay tap or lookahead. Switching to it clears the input gain and avoids crossfading delayed effects into speech.

To reproduce the software measurements, run `cargo test --locked -p voxora-core clean_ -- --nocapture --test-threads=1`. Steady 0.12-amplitude tones measured the following changes at 80% intensity on Windows x64.

| Frequency | Clear speech | Bright conversation |
|---|---:|---:|
| 74 Hz | −0.74 dB | −2.32 dB |
| 330 Hz | −2.17 dB | −2.20 dB |
| 1 kHz | −0.31 dB | +0.19 dB |
| 3.3 kHz | −0.03 dB | +3.65 dB |
| 6.8 kHz | −0.01 dB | +1.38 dB |

The 1 kHz tone at amplitude 0.0005 measured −0.31 dB with Clear speech and +12.27 dB with Bright conversation. Short, high-passed synthetic noise bursts measured −0.002 dB with Clear speech. These are isolated mono processor tests. If calls still sound hollow, compare the same signal before routing, at the virtual microphone reader and at the receiver. The mono processor cannot correct cancellation that already occurred between microphone channels or a second copy mixed elsewhere.

`Effect::latency_samples()` counts shifter buffering only. The shifter uses a 2,160-sample window and a 240-sample update interval. Its nominal latency is 45 ms before queueing, device I/O, creative delays or routing. Equal-latency switches crossfade the two colour chains over one block while sharing shifter state. Switching latency classes tapers the boundary over two milliseconds and can leave a short gap while the shifter fills. Selecting bypass takes effect immediately. Call `reset()` on discontinuity or before resuming a muted sender. Also invalidate queues and resampler state in the I/O layer.

### Native boundary

Build from the repository root tree with `dsp/include/` present. The [pinned headers](../../../dsp/README.md) and their original [Stretch](../../../dsp/include/stretch/LICENSE.txt) and [Linear](../../../dsp/include/linear/LICENSE.txt) MIT notices stay in that directory. [cc](https://github.com/rust-lang/cc-rs) compiles `src/stretch.cpp` for the target. The LLVM-MinGW path also bundles its C++ and unwind archives under the [LLVM license](https://llvm.org/LICENSE.txt). The local Windows test used LLVM-MinGW. MSVC, Linux and macOS require separate native verification.

The handle owns a single mono Signalsmith instance. It can move between workers, has no thread affinity and cannot be shared for concurrent processing. No pointer to a Rust buffer survives the synchronous call. Allocation, initialization and destruction belong outside device callbacks. The processor reuses its delay lines, shifter and fixed buffers. Native errors silence shifted modes and clear `healthy()`. A reset attempts recovery. A failed allocation at construction requires a new processor.

## Soundboard preparation

`stock_clip(index)` synthesizes one of the eight original Voxora sounds as a new 48 kHz mono f32 buffer. Use `PAD_NAMES` for the zero-based order from Bleep through Chime. Generate and retain the buffers before live playback. Synthesis allocates memory and must stay outside the live worker and device callbacks. The clips preserve the 2.4 timing and pitches. Drum noise uses a bounded deterministic generator, so its exact waveform differs from the old NumPy version. Preparation removes rumble, tapers both edges, targets 0.13 active-frame RMS and caps peaks at 0.68. The mixer still needs headroom when combining the clip with speech.

## Offline measurements

`analyze(&samples)` accepts a borrowed take of 8–120 seconds at 48 kHz. Speak naturally for at least six seconds, including at least four seconds of voiced sound. Pause briefly between phrases. The function uses [RealFFT](https://github.com/HEnquist/realfft) for spectral analysis and [Serde](https://github.com/serde-rs/serde) for serializable aggregate results. It neither opens the microphone nor saves audio. Run it outside the live worker.

- Pitch is the median of reliable voiced frames. The low and high values are the 10th and 90th percentiles. `range_st` is the intervening span in semitones. `pitch_confidence` is the median normalized autocorrelation peak. Treat it as a periodicity measure.
- Level, noise and peaks use dBFS. The noise estimate uses the eighth percentile of 50 ms frames advanced by 20 ms. Long stretches without pauses can lead to rejection. Clipping and pause fractions are percentages.
- Spectral balance uses a Hann window and four frequency bands from 80 Hz to 10 kHz. Body, presence and sibilance are relative to 400–1,800 Hz. The weighted centroid and consonant percentage are rough acoustic proxies. The analyser uses different filters from 2.4 and needs validation on consented speech before driving personalized tuning.

Tests compare normalized waveforms to catch duplicate presets and verify pitch, formant movement, reset, signal level, clipping safeguards and invalid-input handling. The synthetic comparisons cannot establish perceived loudness, naturalness, listener preference or receiving-end quality. All presets still need level-matched listening tests.
