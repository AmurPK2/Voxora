# Temporary Voxora Mic on Linux

**Linux device verification is pending.** This helper was syntax-checked on Windows. The Linux client, session manager, graph links, sound quality and teardown have not been tested together. Run the following checks on a Linux desktop before using it in a call.

The helper uses the [PipeWire loopback module](https://docs.pipewire.org/page_module_loopback.html) in a foreground [pw-loopback client](https://docs.pipewire.org/page_man_pw-loopback_1.html). It requests a mono playback sink named **Voxora Send** and a mono recording source named **Voxora Mic**. The app processes samples at 48 kHz and negotiates the device boundary with the host. Nothing in the script selects a physical mic, writes a configuration file, starts a service or changes a default device. It requests low [session priority](https://docs.pipewire.org/page_man_pipewire-props_7.html). Check your desktop's actual defaults and links because session policy can vary.

## Build and start

Use three terminals in `desktop/` as the same signed-in desktop user with a running PipeWire server and session manager, such as WirePlumber. Close calls and disconnect other senders from the test route first. The following package names are for Ubuntu 24.04 with stable Rust already available. The [PipeWire tools](https://packages.ubuntu.com/noble/pipewire-bin) and [jq](https://packages.ubuntu.com/noble/jq) are runtime dependencies of the helper. The headless build needs a C++ compiler, ALSA and [PipeWire headers](https://packages.ubuntu.com/noble/libpipewire-0.3-dev) and libclang.

```sh
sudo apt install build-essential pkg-config libasound2-dev libpipewire-0.3-dev libclang-dev pipewire-bin jq
cargo build --locked --release -p voxora-cli
cargo build --locked --release -p voxora-io --example virtual_reader
```

In terminal 1, launch a single bridge and leave it running.

```sh
sh scripts/voxora-pipewire.sh
```

In terminal 2, inspect the live graph with [pw-dump](https://docs.pipewire.org/page_man_pw-dump_1.html). Expect exactly one `voxora.send` of class `Audio/Sink` and one `voxora.mic` of class `Audio/Source`.

```sh
pw-dump -N | jq -r '.[] | select(.type == "PipeWire:Interface:Node") | .info.props |
  select(.["node.name"] == "voxora.send" or .["node.name"] == "voxora.mic") |
  [.["node.name"], .["media.class"], .["node.description"], .["audio.channels"]] | @tsv'
./target/release/voxora-cli devices | jq '.[] | select(.name == "Voxora Send" or .name == "Voxora Mic") | {backend, input, id, name}'
```

Check that the backend is PipeWire and the IDs below match. [CPAL's PipeWire backend](https://github.com/RustAudio/cpal/blob/v0.18.2/src/host/pipewire/device.rs) can also list a sink as a recording device. Use **Voxora Send** only for playback. If either endpoint is absent, stop here and check the session daemon and build features. Avoid selecting a default device as a substitute.

## Check the receiving side

In terminal 2, start the synthetic Radio fixture. Omit `--mic` to keep physical microphones closed.

```sh
./target/release/voxora-cli live --send pipewire:voxora.send --effect radio
```

In terminal 3, run the independent capture client after the sender starts.

```sh
./target/release/examples/virtual_reader --verify pipewire:voxora.mic
pw-link -iol
```

The reader exits after six seconds of 10 ms level windows. A pass needs at least 0.8 envelope correlation, no suspected gaps and a peak between 0.001 inclusive and 1 exclusive. For mono, both displayed channel levels come from the same sample. The reader writes no audio file. Inspect [graph links](https://docs.pipewire.org/page_man_pw-link_1.html) for unintended playback paths or competing senders. This checks a local test pattern. Latency and reception by Discord still need separate measurements.

Type `status`, `mute`, `unmute` and finally `stop` in terminal 2. Running the reader while muted should fail the signal check. After successful local verification, select a physical input explicitly in Voxora, **Voxora Send** as the outgoing device, and **Voxora Mic** in Discord or OBS. Check with a consenting receiver.

## Stop and recover

Stop the sender before closing the bridge. Press Ctrl-C in terminal 1, then repeat the graph query. Both nodes should disappear. The shell hands off to the foreground PipeWire client, so no detached helper needs a separate shutdown. If the server restarts, stop the app's route, check for surviving endpoints, restart the helper if needed, refresh devices and repeat the synthetic test. Automatic graph repair and hotplug recovery remain unverified.
