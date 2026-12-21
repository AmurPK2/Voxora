// See dsp/include/{stretch,linear}/LICENSE.txt. This translation unit owns all
// C++ objects. No C++ exceptions, STL structures or borrowed pointers escape it.
#include "stretch/signalsmith-stretch.h"
#include <memory>

using Voice = signalsmith::stretch::SignalsmithStretch<float>;

extern "C" Voice *voxora_create() noexcept {
    try {
        auto voice = std::make_unique<Voice>(48);
        voice->configure(1, 2160, 240, false);
        voice->setFormantBase(145.f / 48000);
        if (voice->inputLatency() + voice->outputLatency() != 2160) return nullptr;
        return voice.release();
    } catch (...) {
        return nullptr;
    }
}

extern "C" void voxora_destroy(Voice *voice) noexcept {
    delete voice;
}

extern "C" bool voxora_clear(Voice *voice) noexcept {
    try {
        voice->reset();
        return true;
    } catch (...) {
        return false;
    }
}

extern "C" bool voxora_shift(Voice *voice, const float *input, float *output,
                             float pitch, float formant) noexcept {
    try {
        voice->setTransposeSemitones(pitch, 7500.f / 48000);
        voice->setFormantSemitones(formant, true);
        voice->process(&input, 480, &output, 480);
        return true;
    } catch (...) {
        return false;
    }
}
