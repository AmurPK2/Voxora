#include "include/stretch/signalsmith-stretch.h"

// One stream per instance, always mono at 48 kHz. Keep state across calls.
using Voice = signalsmith::stretch::SignalsmithStretch<float>;
extern "C" {
__declspec(dllexport) Voice *voice_create() {
    auto *engine = new Voice(48);
    engine->configure(1, 2160, 240, false);
    engine->setFormantBase(145.f/48000);
    return engine;
}
__declspec(dllexport) void voice_delete(Voice *engine) {
    delete engine;
}
__declspec(dllexport) int voice_latency(Voice *engine) {
    return engine->inputLatency() + engine->outputLatency();
}
__declspec(dllexport) void voice_process(Voice *engine, const float *src, float *dst, float pitch, float timbre) {
    engine->setTransposeSemitones(pitch, 7500.f/48000);
    engine->setFormantSemitones(timbre, true);
    engine->process(&src, 480, &dst, 480);
}
}
