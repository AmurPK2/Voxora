"""Local calibration statistics for a single spoken reading. No storage or audio I/O."""
from __future__ import annotations

import numpy as np
from scipy.fft import rfft, irfft
from scipy.signal import butter, resample_poly, sosfilt
from engine import RATE, BLOCK, _fundamental

# A 50 ms frame spans three periods even near the bottom of the tracked range.
# Advance 20 ms at a time. Never count the full overlapping frame as voiced time.
_STEP = RATE // 50
_WIDTH = RATE // 20
_MIN_SPEECH = 'Keep reading for a little longer. Use your normal speaking voice and pause between lines.'
_NOISE = 'Too much background sound. Move closer to the microphone and pause briefly between lines.'
_QUIET = 'The recording is too quiet. Check your mic selection, move a little closer and try again.'


def _track(signal, active):
    """Normalized autocorrelation at the same lag resolution as live pitch."""
    reduced = resample_poly(signal, 1, 8)
    frames = np.lib.stride_tricks.sliding_window_view(reduced, _WIDTH // 8)
    frames = frames[::_STEP // 8][:len(active)][active].astype(np.float64)
    frames -= frames.mean(axis=1, keepdims=True)
    acf = irfft(abs(rfft(frames, 600)) ** 2, 600)[:, :98]
    power = np.pad(np.cumsum(frames * frames, axis=1), ((0, 0), (1, 0)))
    acf *= 2 / (power[:, -1:] - power[:, :98] + power[:, -1:-99:-1] + 1e-15)
    def measure(cutoff):
        hz = np.zeros(len(active))
        hz[active] = [_fundamental(row, cutoff, 13) or 0. for row in acf]
        good = (hz >= 65) & (hz <= 450)
        # Exclude isolated detections, then guard against octave slips.
        good &= np.convolve(good.astype(int), [1, 1, 1], mode='same') >= 2
        if not np.any(good):
            raise ValueError(_MIN_SPEECH)
        center = np.median(hz[good])
        good &= (hz >= center / 1.75) & (hz <= center * 1.75)
        return hz, good

    hz, good = measure(.60)
    if good.sum() >= 4 * 50:
        return hz, good
    # Rough or breathy speech can have few highly periodic frames. Require
    # at least 1.5 s of reliable pitch, and agreement within about 1.3 st
    # over at least four seconds at the less restrictive threshold.
    if good.sum() >= 75:
        anchor = np.median(hz[good])
        for cutoff in (.55, .50, .45):
            hz, good = measure(cutoff)
            if good.sum() >= 4 * 50 and abs(np.median(hz[good]) / anchor - 1) <= .08:
                return hz, good
    raise ValueError(_MIN_SPEECH)


def _spectrum(frames):
    """Broad acoustic proxies. These do not identify phonemes or formants."""
    freq = np.fft.rfftfreq(_WIDTH, 1 / RATE)
    window = np.hanning(_WIDTH).astype(np.float32)
    envelope = np.empty((len(frames), 5))
    # Weighted centroid is a spectral envelope proxy. Per-frame normalization
    # avoids letting one loud word dominate the resonant color estimate.
    focus = (freq >= 280) & (freq < 3000)
    f = freq[focus]
    for first in range(0, len(frames), 128):
        sl = slice(first, first + 128)
        power = abs(rfft(frames[sl] * window)) ** 2
        for column, (lo, hi) in enumerate(((80, 400), (400, 1800), (1800, 4800), (4800, 10000))):
            energy = power[:, (freq >= lo) & (freq < hi)].sum(axis=1)
            envelope[sl, column] = 10 * np.log10(np.maximum(energy, 1e-12))
        weighted = power[:, focus] * f ** 2
        envelope[sl, 4] = (weighted * f).sum(axis=1) / np.maximum(weighted.sum(axis=1), 1e-12)
    return envelope.T


def analyze_voice(samples) -> dict[str, float]:
    """Analyze 48 kHz mono float samples (flat, N×1 or N×480), without editing them.

    Returns compact scalars only. The caller owns and clears the audio buffer.
    Level and peak are in dBFS. Noise and SNR are estimates from quieter frames.
    Band levels are in dB relative to 400–1800 Hz. Percentages range from 0 to 100.
    """
    data = np.asarray(samples)
    if (data.ndim != 1 and (data.ndim != 2 or data.shape[1] not in (1, BLOCK))) or data.dtype.kind != 'f':
        raise ValueError('Use a mono microphone with floating-point audio.')
    if data.size < RATE * 8:
        raise ValueError(_MIN_SPEECH)
    if not np.isfinite(data).all():
        raise ValueError('Invalid microphone signal. Reconnect your microphone and try again.')
    data = data.reshape(-1)
    peak = np.max(np.abs(data))
    if peak < .001:
        raise ValueError(_QUIET)
    clipped = np.mean(np.abs(data) >= .999) * 100
    if clipped > .35 or peak > 1.2:
        raise ValueError('Your microphone is clipping. Lower the input gain or move a little farther away.')

    # Remove DC and low rumble before measuring levels or looking for vowels.
    signal = sosfilt(butter(3, 55, fs=RATE, btype='highpass', output='sos'), data).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(signal, _WIDTH)[::_STEP]
    levels = 10 * np.log10(np.maximum(np.einsum('ij,ij->i', frames, frames) / _WIDTH, 1e-10))
    noise, loud = np.percentile(levels, (8, 90))
    if loud < -49:
        raise ValueError(_QUIET)
    if loud - noise < 12:
        raise ValueError(_NOISE)
    active = levels > max(-65., loud - 26, noise + 6)
    if active.sum() < 6 * 50:
        raise ValueError(_MIN_SPEECH)
    # Long pauses must not hide an overloaded microphone during speech.
    if clipped > .35 * active.mean():
        raise ValueError('Your microphone is clipping. Lower the input gain or move a little farther away.')
    hz, voiced = _track(signal, active)
    low, center, high = np.percentile(hz[voiced], (10, 50, 90))
    if not 66 <= center <= 325:
        raise ValueError('Could not find a supported pitch. Speak in your normal register and try again.')
    soft, rms, strong = np.percentile(levels[active], (10, 50, 90))
    if rms < -50:
        raise ValueError(_QUIET)
    if rms - noise < 10:
        raise ValueError(_NOISE)
    if high / low < 1.01 or strong - soft < 3:
        raise ValueError('Very little variation detected. Read the passage aloud using your normal expression.')

    bass, mid, presence, hiss, centroid = _spectrum(frames)
    # Use the louder half of periodic frames for vowel color. Keep fricatives
    # and other unvoiced consonants in the separate high-frequency estimate.
    vowels = voiced & (levels >= np.median(levels[voiced]))
    consonants = active & ~voiced & (np.maximum(hiss, presence) > np.maximum(mid, bass) - 6)
    profile = dict(
        hz=center, low_hz=low, high_hz=high, range_st=12 * np.log2(high / low),
        rms_db=rms, peak_db=20 * np.log10(peak), dynamics_db=strong - soft,
        noise_db=noise, snr_db=rms - noise, clip_pct=clipped,
        chest_db=np.median((bass - mid)[vowels]),
        presence_db=np.median((presence - mid)[vowels]),
        sibilance_db=np.percentile(hiss[active], 90) - np.median(mid[vowels]),
        resonance_hz=np.median(centroid[vowels]),
        consonant_pct=100 * consonants.sum() / active.sum(), pause_pct=100 * (~active).mean(),
        voiced_s=voiced.sum() / 50, duration_s=data.size / RATE,
    )
    return {key: round(float(value), 3) for key, value in profile.items()}
