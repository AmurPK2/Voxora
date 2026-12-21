//! Allow-list compatible UI settings only. No route IDs, profiles, recordings,
//! plugin paths, model files, system defaults or live state from v2 are applied.
use serde::Serialize;
use serde_json::Value;
use voxora_core::Effect;

#[derive(Serialize, Debug)]
#[serde(rename_all = "camelCase")]
pub struct Import {
    effect: Option<&'static str>,
    intensity: Option<f32>,
    monitor_gain: Option<f32>,
    stable: Option<bool>,
}

fn effect(name: &str) -> Option<Effect> {
    Some(match name {
        "Dame" => Effect::Feminine,
        "Lys dame" => Effect::Bright,
        "Dyp" => Effect::Deep,
        "Monster" => Effect::Monster,
        "Robot" => Effect::Robot,
        "Radio" => Effect::Radio,
        "Ekko" => Effect::Echo,
        "Ekorn" => Effect::Chipmunk,
        "Donald Trump" => Effect::Trump,
        _ => return None,
    })
}

pub fn parse(contents: &str) -> Result<Import, String> {
    if contents.len() > 256 * 1024 {
        return Err("Choose a settings file smaller than 256 KiB.".into());
    }
    let settings: Value = serde_json::from_str(contents.trim_start_matches('\u{feff}'))
        .map_err(|_| "Invalid JSON. Choose a Voxora 2.4 valg.json file.")?;
    let name = settings["fx_name"].as_str().unwrap_or_default();
    let selected = effect(name).map(|fx| fx.id());
    let intensity = selected
        .and_then(|_| settings["levels"][name].as_array())
        .filter(|v| v.len() == 4)
        .and_then(|v| v[3].as_u64())
        .filter(|n| *n <= 100)
        .map(|n| n as f32 / 100.);
    let monitor_gain = settings["monitor_db"]
        .as_i64()
        .filter(|db| (-18..=12).contains(db))
        .map(|db| 10.0f32.powf(db as f32 / 20.).min(0.5));
    let stable = settings["fast_send"].as_bool().map(|fast| !fast);
    if selected.is_none() && monitor_gain.is_none() && stable.is_none() {
        return Err("No compatible Voxora 2.4 settings found.".into());
    }
    Ok(Import {
        effect: selected,
        intensity,
        monitor_gain,
        stable,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_import_effect_and_safe_settings() {
        let data = r#"{"ai":true,"ai_name":"Skye","input":"test","hear":true,"whole":true,
            "fast_send":false,"fx_name":"Dyp","levels":{"Dyp":[-8,-4,3,68]},"monitor_db":12}"#;
        let result = serde_json::to_value(parse(data).unwrap()).unwrap();
        assert_eq!(result["effect"], "deep");
        assert_eq!(result["stable"], true);
        assert_eq!(result["monitorGain"], 0.5);
        assert_eq!(result.as_object().unwrap().len(), 4);
        assert_eq!(parse(data).unwrap().intensity, Some(0.68));
    }
    #[test]
    fn reject_unsafe_or_unrecognized_values() {
        for bad in [
            r#"{"fx_name":"Skye"}"#,
            r#"{"monitor_db":88}"#,
            "[]",
            "{}",
            "null",
            "x",
        ] {
            assert!(parse(bad).is_err());
        }
        assert!(parse(&" ".repeat(256 * 1024 + 1)).is_err());
        let invalid = r#"{"fx_name":"Dame","levels":{"Dame":[0,0,0,101]}}"#;
        assert!(parse(invalid).unwrap().intensity.is_none());
    }
}
