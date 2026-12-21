# Desktop checks

[Desktop CI](../.github/workflows/desktop.yml) checks Windows x64, Ubuntu x64 and macOS arm64 on [GitHub-hosted runners](https://github.com/actions/runner-images). It runs for relevant pull requests and pushes to `rewrite/rust` or `main`, with a manual trigger as well. It has read-only repository access. It builds unsigned binaries without publishing or installing them.

## Local setup

Use Node.js 24.16.0, rustup, [stable Rust with rustfmt and Clippy](https://rust-lang.github.io/rustup/concepts/components.html), a C++17 compiler and the [Tauri 2 prerequisites](https://v2.tauri.app/start/prerequisites/) for your OS. Windows CI uses MSVC. On macOS, install the Xcode command line tools. On Ubuntu 24.04, use the workflow's apt packages, including [CPAL's ALSA development headers](https://github.com/RustAudio/cpal#linux-build-dependencies).

From `desktop/`, build the UI before compiling the shell so Tauri can embed `ui/dist`.

```sh
rustup toolchain install stable --profile minimal --component rustfmt --component clippy --no-self-update
npm --prefix ui ci
npm --prefix ui run check
npm --prefix ui test
npm --prefix ui run build
cargo +stable fmt --all -- --check
cargo +stable clippy --workspace --all-targets --locked -- -D warnings
cargo +stable test --workspace --locked
cargo +stable test --release --locked -p voxora-io --lib -- --ignored --exact pipeline::tests::independent_clocks
cargo +stable build --release --workspace --locked --features voxora-desktop/custom-protocol
cargo +stable run --release --locked -p voxora-cli -- bench all 1
```

The drift test simulates 36 three-minute cases at 44.1, 48 and 96 kHz with independent clocks and injected stalls. The CLI benchmark uses synthetic audio for one second per preset. These checks exercise software paths only. Real-time endurance, microphone permissions, virtual routes and what a second caller hears still require separate native tests.
