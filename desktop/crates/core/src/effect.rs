use std::{fmt, str::FromStr};

macro_rules! presets {
    ($( $variant:ident: $id:literal, $name:literal, $description:literal, $pitch:expr, $formant:expr; )*) => {
        /// Built-in effects, not model speakers. Persist the string IDs, not ordinals.
        #[derive(Debug, Clone, Copy, Eq, PartialEq)]
        #[repr(u8)]
        pub enum Effect { $( $variant, )* }

        impl Effect {
            pub const ALL: &'static [Self] = &[$(Self::$variant,)*];
            pub const fn id(self) -> &'static str {
                match self { $( Self::$variant => $id, )* }
            }
            pub const fn name(self) -> &'static str {
                match self { $( Self::$variant => $name, )* }
            }
            pub const fn description(self) -> &'static str {
                match self { $( Self::$variant => $description, )* }
            }
            /// Base pitch and formant offsets, in semitones.
            pub const fn shifts(self) -> (f32, f32) {
                match self { $( Self::$variant => ($pitch, $formant), )* }
            }
        }
    };
}

presets! {
    Bypass: "bypass", "Bypass", "Unmodified microphone", 0., 0.;
    Feminine: "feminine", "Feminine", "Higher pitch with soft presence", 9.5, 3.5;
    Bright: "bright", "Bright", "High pitch and crisp vowels", 11., 4.;
    Deep: "deep", "Deep", "Lower pitch with extra bass", -4., -2.;
    Monster: "monster", "Monster", "Low growl with a short echo", -9., -5.;
    Robot: "robot", "Robot", "Metallic ring modulation", -1., 0.;
    Radio: "radio", "Radio", "Walkie-talkie crunch", 0., 0.;
    Echo: "echo", "Echo", "Repeats every 230 ms", 1., 0.;
    Chipmunk: "chipmunk", "Chipmunk", "Helium pitch and sharp highs", 11., 8.;
    Trump: "trump", "Donald Trump", "Rally parody with a raspy edge", -2., -1.;
    Narrator: "narrator", "Warm narrator", "Rounded lows and softer peaks", 0., 0.;
    Conversational: "conversational", "Bright conversation", "Clear speech with less low mid", 0., 0.;
    RadioHost: "radio-host", "Low radio host", "Low pitch with broadcast drive", -3., -1.;
    SoftStudio: "soft-studio", "Soft studio", "Soft highs and gentle de-essing", 0., 0.;
    Announcer: "announcer", "Crisp announcer", "Even volume and clear consonants", 0., 0.;
    Telephone: "telephone", "Vintage telephone", "Thin, resonant handset sound", 0., 0.;
    Intercom: "intercom", "Intercom", "Hollow speaker with room slap", 0., 0.;
    TinyCreature: "tiny-creature", "Tiny creature", "Tiny squeaks with a quick wobble", 14., 6.;
    Giant: "giant", "Giant", "Huge, low voice in a cavern", -11., -5.;
    SpectralDouble: "spectral-double", "Spectral double", "A drifting double tracks you", 0., 0.;
    Vocoder: "vocoder", "Synth vocoder", "Speech on a synth chord", 0., 0.;
    SpacePilot: "space-pilot", "Space pilot", "Radio with a metallic flutter", 0., 0.;
    Clean: "clean", "Clear speech", "Natural pitch, less boxy sound", 0., 0.;
}

impl Effect {
    /// Nominal algorithmic delay. Excludes audio device, queue and routing time.
    pub const fn latency_samples(self) -> usize {
        let (pitch, formant) = self.shifts();
        if pitch == 0. && formant == 0. {
            0
        } else {
            2160
        }
    }
}

impl fmt::Display for Effect {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.id())
    }
}

impl FromStr for Effect {
    type Err = String;
    fn from_str(id: &str) -> Result<Self, Self::Err> {
        Self::ALL
            .iter()
            .copied()
            .find(|e| e.id() == id)
            .ok_or_else(|| "Unknown effect ID".to_owned())
    }
}
