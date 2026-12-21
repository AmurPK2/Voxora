# From your microphone to a call

Voxora reads 10 ms frames. The effect engine or AI model processes each frame once. A soundboard clip, when active, joins the stream after voice processing. Separate queues feed the virtual microphone and the headphone monitor.

```text
Physical microphone
        │
        ▼
Pitch tracking → Voice model or local effect → Soundboard mix
                                                     ├── Virtual mic → Game or call
                                                     └── Monitor gain → Headphones
```

The AI path passes only the model output to the mixer. **Clarity** adjusts input conditioning and post-processing. It never adds a copy of the raw waveform. A voice can remain recognizable because the conversion preserves pronunciation, rhythm and pitch movement. Local effects alter your signal directly.

## Choose the right input

| Virtual route | Voxora sends to | Recording device for calls |
| --- | --- | --- |
| VB-CABLE | CABLE Input | CABLE Output |
| SteelSeries Sonar | Sonar – Microphone | Sonar – Microphone |
| HitPaw | Line (HitPaw Virtual Audio) | Microphone (HitPaw Virtual Audio) |

Keep the calling app on **Default** for automatic switching. A pinned microphone can bypass Voxora. A pinned virtual device can go silent after Stop. Avoid sending a second copy of the physical mic through a hardware mixer or a second voice app.

**Discord · Virtual mic in use** means the Discord desktop app has an active capture session on the selected virtual device. The peak shows recent Windows input activity when available. Neither confirms what a receiver hears.

## Timing and troubleshooting

**Fast send** starts with four 10 ms blocks. The first block plays when the fourth arrives. If the queue runs dry, the sender refills to seven blocks and stays there until Stop. Turn off Fast send before Start to use seven from the beginning. The headphone queue stays at four. The processing and queue times shown in the app exclude model lookahead, drivers and network transport.

In a synthetic 48 kHz test with aligned callbacks, the Feminine effect, Skye and Yomi each measured approximately **65 ms** from input to the virtual send with Fast send. The previous seven-block queue measured approximately **95 ms**. Resolution was 5 ms. These measurements exclude driver latency and the calling app. Muting the processor gave zero output on both paths in this test.

During simulated 20 ms input stalls, the fast buffer stayed full enough to keep playing. In the repeated 50 ms stall test it had one initial interruption of about 30 ms before switching to the longer buffer. The stable buffer handled those stalls from the start. Real delays depend on your PC.

| Symptom | Check |
| --- | --- |
| Friends hear your regular voice | Verify System-wide, Start, the Discord input and other senders on the virtual device. |
| Headphones sound right but friends hear gaps | Check the virtual mic peak and **Send** counter. Try turning off Fast send before the next session. Check the calling app’s voice activation and suppression settings separately. |
| Both outputs break up | Check **In** interruptions, hardware mute, mic level and device connectivity. |
| Only the monitor is quiet | Raise **Monitor** gradually. Keep Volume at a comfortable send level. |
| Words sound blurred | Compare Natural and Revoice using the same line in Voice lab. Distinct uses stronger model coloration and may soften consonants. |

## Offline checks

Run from the project directory after installation. These tests use synthetic inputs, simulated audio callbacks or an offscreen window.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe tests\clean_start.py
.\.venv\Scripts\python.exe tests\latency_probe.py --effects-only
.\.venv\Scripts\python.exe tests\fast_queue.py
.\.venv\Scripts\python.exe tests\route_watch_check.py
.\.venv\Scripts\python.exe tests\soundboard_check.py
.\.venv\Scripts\python.exe tests\voice_analysis_check.py
.\.venv\Scripts\python.exe tests\personal_tuning_check.py
```

With all models installed, omit `--effects-only` to include Skye and Yomi. Use `tests\revoice.py` to test all 16 AI voices. After calibration, `tests\verify_saved.py` checks all 25 profiles against the controls through two simulated window loads without writing to your settings file.
