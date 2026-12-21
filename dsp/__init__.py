"""Streaming pitch and independent formant shifting for 48 kHz mono voice."""
from ctypes import CDLL, c_float, c_void_p, c_int
from pathlib import Path
from weakref import finalize

import numpy as np

_lib = CDLL(str(Path(__file__).resolve().with_name('voice_v2.dll')))
_lib.voice_create.argtypes = ()
_lib.voice_create.restype = c_void_p
_lib.voice_delete.argtypes = (c_void_p,)
_lib.voice_delete.restype = None
_lib.voice_latency.argtypes = (c_void_p,)
_lib.voice_latency.restype = c_int
_lib.voice_process.argtypes = (c_void_p, c_void_p, c_void_p, c_float, c_float)
_lib.voice_process.restype = None


class Shifter:
    """One instance per mono stream. Both controls are measured in semitones."""

    def __init__(self):
        self._ptr = _lib.voice_create()
        if not self._ptr:
            raise MemoryError("Could not initialise the pitch shifter")
        self._release = finalize(self, _lib.voice_delete, self._ptr)
        self.latency = _lib.voice_latency(self._ptr)

    def process(self, x, pitch, timbre):
        x = np.ascontiguousarray(x, dtype=np.float32)
        if x.shape != (480,):
            raise ValueError("Expected 480 samples of 48 kHz mono audio")
        if not (-24 <= pitch <= 24 and -24 <= timbre <= 24):
            raise ValueError("Pitch and timbre must be between -24 and +24 semitones")
        y = np.empty(480, dtype=np.float32)
        _lib.voice_process(self._ptr, x.ctypes.data, y.ctypes.data, pitch, timbre)
        return y
