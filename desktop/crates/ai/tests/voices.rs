//! Optional native checks against an explicitly provided local 2.4 folder.
use voxora_ai::{Renderer, VOICES};
use voxora_core::Fixture;

#[test]
fn rejects_invalid_requests_before_opening_assets() {
    let dir = std::path::Path::new("absent");
    assert!(Renderer::prepare(dir, "ai:skye", f32::NAN).is_err());
    assert!(Renderer::prepare(dir, "ai:missing", 125.).is_err());
    assert!(Renderer::prepare(dir, "ai:skye", 125.).is_err());
}

#[test]
#[ignore = "set VOXORA_24_ROOT for local Windows x64 VST3 processing"]
fn local_speakers() {
    let root = std::env::var_os("VOXORA_24_ROOT").expect("VOXORA_24_ROOT");
    let mut prior = Vec::<Vec<f32>>::new();
    for v in VOICES {
        eprintln!("Testing {}", v.id);
        let mut engine = Renderer::prepare(std::path::Path::new(&root), v.id, 125.).unwrap();
        let mut fixture = Fixture::new();
        let (mut x, mut y) = ([0.; 480], [0.; 480]);
        let mut pcm = Vec::new();
        for _ in 0..100 {
            fixture.next_block(&mut x);
            engine.process(&x, &mut y, 0.8).unwrap();
            assert!(y.iter().all(|x| x.is_finite() && x.abs() <= 0.98));
            pcm.extend_from_slice(&y);
        }
        let rms = (pcm.iter().map(|s| s * s).sum::<f32>() / pcm.len() as f32).sqrt();
        eprintln!("{} rms={rms:.5} shift={}", v.id, engine.shift());
        assert!(rms > 0.003);
        for last in &prior {
            assert!(last.iter().zip(&pcm).any(|(a, b)| (a - b).abs() > 0.01));
        }
        prior.push(pcm);
    }
}
