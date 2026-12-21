"""Fit Voxora controls to aggregate measurements, without reading or retaining audio.

Levels follow the UI convention of half semitones, whole dB and percent.
EQ is a small *additional* correction to the existing signal path. The live
shaper and input gain control already handle most of the work.
"""
from math import ceil, isfinite, log2

from effects import PRESETS
from engine import ALL_VOICES, ANIME_VOICES, ANIME_CLARITY


PRESET_BY_NAME = {v.name: v for v in PRESETS + ALL_VOICES + ANIME_VOICES}
_FX_TARGET = {'warm': 196, 'bright': 215}
_ANIME_MIX = dict(zip(ANIME_VOICES, ANIME_CLARITY))

# Small per-model offsets derived from 178 paired public renders per voice in
# lab/audio/v210/cal_<index>. Medians across clips, rounded to 0.1 dB.
# Columns: body, presence, upper consonant band relative to mids, P90 RMS.
# 20 ms Hann frames within 20 dB of P95 RMS. Band limits at 100, 400, 1800,
# 4800 and 7750 Hz. P50 power in each band except P90 for the upper band.
# These values describe model color, not ideal values for human speech.
_MODEL = {
    'Lina':      ( 2.3, -14.9, -17.8, -28.5),
    'Maëlle':    ( 2.6, -12.3, -14.9, -28.8),
    'Skye':      ( 4.4, -14.9, -18.1, -28.5),
    'Zoé':       ( 3.7, -11.7, -17.4, -28.6),
    'Ida':       (-1.3, -11.3, -12.7, -28.5),
    'Mira':      ( 5.0, -12.0,  -9.5, -28.5),
    'Ella':      ( 1.8, -14.3,  -8.8, -28.6),
    'Nora':      ( 7.0,  -8.2,  -3.0, -28.9),
    'Hitsugi':   ( 3.8, -12.0,  -7.5, -28.7),
    'Kurage':    ( 1.9, -10.7,  -6.7, -28.6),
    'Ohoshi':    (-0.5, -12.3, -14.1, -29.0),
    'Tsukuyomi': ( 2.4, -10.8, -10.2, -29.2),
    'Yomi':      ( 2.0, -14.3, -12.3, -28.8),
    'Mahiro':    ( 2.6, -11.7,  -9.5, -28.3),
    'Shigure':   ( 2.2, -14.2,  -9.4, -29.0),
    'Yui':       ( 6.9, -10.5,  -3.9, -29.6),
}


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _unit(x):
    return _clamp(x, -1., 1.)


def _number(x):
    return type(x) in (int, float) and -1e8 <= x <= 1e8 and isfinite(x)


def validate_plan(plan):
    """Validate persisted data before applying any part of it. Detach mutable lists."""
    if not isinstance(plan, dict) or plan.keys() != PRESET_BY_NAME.keys():
        raise ValueError(f'The saved tuning does not cover all {len(PRESET_BY_NAME)} presets.')
    out = {}
    for name, v in PRESET_BY_NAME.items():
        entry = plan[name]
        problem = f'Invalid tuning for {name}.'
        if not isinstance(entry, dict) or set(entry) != {'level', 'eq', 'target', 'reason'}:
            raise ValueError(problem)
        level, eq = entry['level'], entry['eq']
        target, reason = entry['target'], entry['reason']
        tone_limit = 16 if v in PRESETS else 4
        pitch_limit = 38 if v in ANIME_VOICES else 32
        bounds = [(-24, pitch_limit), (-tone_limit, tone_limit), (-18, 14), (0, 100)]
        if (not isinstance(level, list) or len(level) != 4
                or not all(type(x) is int and lo <= x <= hi for x, (lo, hi) in zip(level, bounds))):
            raise ValueError(problem)
        if not isinstance(eq, list) or len(eq) != 3 or not all(_number(x) and abs(x) <= 3 for x in eq):
            raise ValueError(problem)
        pitched = v not in PRESETS or v.effect in _FX_TARGET
        if type(target) is not int or not (145 <= target <= 255 if pitched else target == 0):
            raise ValueError(problem)
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 160 or not reason.isprintable():
            raise ValueError(problem)
        out[name] = dict(level=level.copy(), eq=eq.copy(), target=target, reason=reason)
    return out


def _check_profile(p):
    keys = ('hz', 'low_hz', 'high_hz', 'range_st', 'rms_db', 'peak_db', 'dynamics_db',
            'snr_db', 'clip_pct', 'chest_db', 'presence_db', 'sibilance_db',
            'resonance_hz', 'consonant_pct', 'pause_pct')
    if not isinstance(p, dict) or not all(_number(p.get(k)) for k in keys):
        raise ValueError('Incomplete voice measurements. Please read the passage again.')
    if not (66 <= p['hz'] <= 325 and 65 <= p['low_hz'] <= p['hz'] <= p['high_hz'] <= 450
            and 0 <= p['range_st'] <= 36 and -50 <= p['rms_db'] <= 2
            and -60 <= p['peak_db'] <= 2 and 3 <= p['dynamics_db'] <= 100
            and 10 <= p['snr_db'] <= 110 and 0 <= p['clip_pct'] <= .35
            and 0 <= p['resonance_hz'] <= 3000
            and 0 <= p['consonant_pct'] <= 100 and 0 <= p['pause_pct'] <= 100):
        raise ValueError('Unreliable voice measurements. Check the mic and read the passage again.')


def _pitched(anchor, hz, high, limit, span, headroom):
    # Keep short inflections. Leave room above the median for expressive peaks
    # and avoid asking AutoPitch for an unreachable shift on unusually low voices.
    peak_st = 12 * log2(high / hz)
    correction = -.08 * max(0., span - 8.) - .14 * max(0., peak_st - 4.)
    nominal = anchor * 2 ** (max(-1.4, correction) / 12)
    upper = hz * 2 ** (limit / 12)
    # A gentle knee just under the ceiling avoids collapsing all of the higher
    # voices onto a single target. headroom is the highest anchor in this bank.
    if upper < headroom:
        nominal *= (upper / headroom) ** .9
    target = _clamp(round(nominal), max(145, ceil(hz * 2 ** (-10 / 12))), min(255, int(upper)))
    return _clamp(round(24 * log2(target / hz)), -20, 2 * limit), target


def recommend(profile):
    """Return all 25 independent recommendations. No device, file or plugin I/O."""
    _check_profile(profile)
    p = profile
    hz, low, high = p['hz'], p['low_hz'], p['high_hz']
    span = p['range_st']
    # Softly normalize around the public speech fixtures. Do not treat a band
    # ratio as a phoneme diagnosis or try to flatten the speaker's intonation.
    register = _unit(12 * log2(hz / 145.) / 9.)
    chest = _unit((p['chest_db'] + 3.) / 8.)
    presence = _unit((p['presence_db'] + 17.) / 8.)
    hiss = _unit((p['sibilance_db'] + 21.) / 10.)
    dark = _unit(.65 * (995. - p['resonance_hz']) / 330. + .35 * chest)
    consonants = _unit((p['consonant_pct'] - 10.) / 12.)
    softness = _unit(-.72 * presence - .28 * consonants)
    dynamics = _unit((p['dynamics_db'] - 18.) / 7.)
    noise = _clamp((23. - p['snr_db']) / 13., 0., 1.)
    # Keep quiet pauses quiet. The existing input stages already add gain.
    quiet = _unit((-28. - p['rms_db']) / 13.)
    boost = (1. - noise) if quiet > 0 else 1.
    hot = _clamp((p['peak_db'] + 3.) / 3. + p['clip_pct'] * 2., 0., 1.)
    trim = quiet * boost * 2.4 - hot * 1.5 - max(0., dynamics) * .75
    body = -1.65 * chest - .45 * dark
    edge = 1.85 * softness
    air = -2.25 * hiss - .4 * consonants
    out = {}

    def add(v, pitch2, tone, gain, mix, eq, reason, target=0):
        # Do not lift quiet bands on a noisy or clipped calibration.
        lift = (1. - noise) * max(0., 1. - p['clip_pct'] * 4.)
        safe = [round(_clamp(x * (lift if x > 0 else 1.), -3., 3.), 1) for x in eq]
        tone_max = 16 if v in PRESETS else 4
        level = [int(pitch2), _clamp(round(2 * tone), -tone_max, tone_max),
                 _clamp(round(gain), -6, 9), _clamp(round(mix), 35, 94)]
        out[v.name] = dict(level=level, eq=safe, target=target, reason=reason)

    for v in ALL_VOICES + ANIME_VOICES:
        anime = v in ANIME_VOICES
        pitch2, target = _pitched(v.target, hz, high, 19 if anime else 16, span, 238 if anime else 213)
        bass, clarity, top, loud = _MODEL[v.name]
        # Input filters precede the model. Apply only a fraction of measured
        # coloration, preserving differences between the learned voices.
        eq = (.66 * body - .10 * (bass - 2.5),
              .58 * edge - .11 * (clarity + 12.),
              .64 * air - .085 * (top + 10.))
        mix = _ANIME_MIX.get(v, 80) + 7 * softness + 3 * dynamics - 6 * noise - 4 * max(0., hiss)
        mix -= .5 * (clarity + 12.) * max(0., softness) + .2 * (top + 10.) * max(0., hiss)
        tone = v.timbre + .45 * dark - .18 * register - .12 * hiss
        gain = 6 + .65 * trim - (loud + 28.7)
        reason = f'{target} Hz · {_clamp(round(mix), 35, 94)}% clarity'
        add(v, pitch2, tone, gain, mix, eq, reason, target)

    for v in PRESETS:
        fx = v.effect
        gain = 3 + trim
        if fx in _FX_TARGET:
            bright = fx == 'bright'
            pitch2, target = _pitched(_FX_TARGET[fx], hz, high, 16, span, 215)
            # Pitch and vocal-tract length are independent. On already high
            # voices avoid imposing the full upward formant shift.
            tone = v.timbre + dark - 2.25 * max(0., register) - .4 * hiss
            mix = 80 + 9 * chest + 6 * softness - 7 * noise
            eq = (.65 * body, (.85 if bright else .65) * edge, (.85 if bright else .7) * air)
            add(v, pitch2, tone, gain, mix, eq, f'{target} Hz · vowel color', target)
            continue

        # These seven effects are deliberately *relative* to the speaker rather
        # than locked to an absolute target. All use calibrated manual shifts.
        shift, tone = v.shift, v.timbre
        if fx == 'bass':
            shift = _clamp(max(shift - 2.5 * register, 12 * log2(65. / low)), -7., -1.)
            # Leave bass in the character, while controlling stacked low mids.
            tone += .75 * dark - .4 * register
            gain -= 1.
            mix = 80 - 12 * chest - 7 * noise
            eq = (body, .9 * edge + .45, .65 * air)
            reason = 'Low pitch and bass depth'
        elif fx == 'monster':
            shift = _clamp(max(shift - 2.25 * register, 12 * log2(48. / low)), -11.5, -4.)
            tone += 1.25 * dark - .55 * register
            gain -= 1.5
            mix = 80 - 11 * softness - 7 * noise - 4 * dynamics
            eq = (body - .45, edge + .65, .55 * air)
            reason = 'Low pitch, growl and echo'
        elif fx == 'robot':
            # Avoid aligning the median fundamental with the 75 Hz carrier.
            shift = _clamp(max(shift - 1.5 * register, 12 * log2(97. / hz)), -3., 4.)
            tone += .9 * dark - .45 * hiss
            mix = 80 - 10 * softness - 6 * noise - 4 * max(0., dynamics)
            eq = (.6 * body, .8 * edge, .9 * air - .55)
            reason = 'Pitch offset for the 75 Hz carrier'
        elif fx == 'radio':
            # The 380–3400 Hz filter and saturator already emphasize presence.
            shift -= 1.5 * register
            tone += dark - .5 * presence
            gain -= 1.5 + .8 * max(0., -quiet)
            mix = 80 - 9 * abs(presence) - 6 * noise - 4 * dynamics
            eq = (.45 * body + .45, .65 * edge - .5, .35 * air)
            reason = 'Presence and radio saturation'
        elif fx == 'echo':
            # The 230 ms delayed copy can obscure continuous or quiet speech.
            spaces = _unit((p['pause_pct'] - 30.) / 20.)
            shift -= register
            tone += .65 * dark
            gain -= 1. + .6 * max(0., dynamics)
            mix = 80 + 10 * spaces - 7 * dynamics - 8 * noise - 6 * softness
            eq = (.88 * body - .35, edge, .8 * air)
            reason = 'Echo strength matched to speech pauses'
        elif fx == 'helium':
            shift = _clamp(min(shift - 3.8 * register, 12 * log2(520. / high)), 4., 15.)
            tone += min(0., 1.5 * dark - 1.6 * max(0., register) - .7 * max(0., hiss))
            mix = 80 - 13 * hiss - 8 * noise - 6 * max(0., presence)
            eq = (.55 * body + .25, .6 * edge - .4, air - .65)
            reason = 'High note limit and upper harmonics'
        elif fx == 'trump':
            # Leave the stress-driven pitch swing intact. The parody filter
            # already boosts 245, 1050 and 2150 Hz, so trim its input gently.
            shift = _clamp(max(shift - 4.7 * register, 12 * log2(84. / low)), -7., 1.5)
            tone += .8 * dark - .6 * register
            gain -= .5 + .5 * max(0., -quiet)
            mix = 80 - 8 * max(0., presence) - 5 * noise - 6 * dynamics - max(0., span - 8.)
            eq = (.8 * body - .5, .8 * edge - .45, .7 * air + .3)
            reason = 'Parody pitch, midrange and emphasis'
        else:
            raise ValueError('Missing preset tuning')
        add(v, round(shift * 2), tone, gain, mix, eq, reason)
    return validate_plan(out)
