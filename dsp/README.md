# Voxora DSP

The native shifter accepts mono float32 audio at 48 kHz, 480 samples per call. Keep one instance alive per stream. Pitch and timbre are expressed in semitones.

```python
from dsp import Shifter

voice = Shifter()
output = voice.process(frame, pitch=6, timbre=2.5)
```

The shifter uses a 45 ms window with 5 ms updates. `Shifter.latency` reports the nominal processor delay in samples. Device and queue delays are additional.

Close Voxora and run `.\scripts\build.ps1` from the project root after setup. Test with `.\.venv\Scripts\python.exe -m dsp.test`.

Included headers and notices come from [Stretch 1.3.2](https://github.com/Signalsmith-Audio/signalsmith-stretch/tree/88061fd4eda56a2353c5d65c74aa3f4ccf76f9da) and [Linear](https://github.com/Signalsmith-Audio/linear/tree/7bb1c8f36794d6980080ce817c91f8da8fe56a66). See the MIT licenses for [Stretch](include/stretch/LICENSE.txt) and [Linear](include/linear/LICENSE.txt).
