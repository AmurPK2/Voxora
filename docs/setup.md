# Setup and verification

The [Windows installer](https://github.com/AmurPK2/Voxora/releases/download/v2.4.0/Voxora-Setup-2.4.0.exe) is the normal route. These notes are for maintainers and offline source builds.

## What runs when

- **Packaging** builds the branded launcher, unpacks the official Windows x64 [CPython embeddable distribution](https://docs.python.org/3.14/using/windows.html#the-embeddable-package) and puts an explicit set of files inside the setup EXE. Python's license is retained in `runtime/LICENSE.txt`. The distribution is configured to search the app and private dependencies.
- **Initial install** writes only to the local user’s app folder and creates shortcuts. Downloaded wheels are identified by the exact filenames, byte counts and SHA-256 hashes in [runtime.py](../scripts/runtime.py). The worker extracts checked wheels directly. No system Python or pip invocation is needed.
- **Full install** also gets the Beatrice Windows plugin and eight model banks from [these pinned sources](../scripts/download_voices.py). Each pack is verified before publication to the local folder. Already verified packs can be reused after an interruption.
- **Startup test** uses simulated devices with the microphone off. It checks the native app, UI and a processor before shortcuts are created. Setup can separately open VB-Audio’s official driver installer on request. No driver is included in the EXE.
- **Normal use** starts `Voxora.exe` directly. There is no model downloader on the audio path.

## Source builds and offline import

After following the source build instructions in the [README](../README.md#build-from-source), the following commands list publisher versions, import a folder of archives and validate all installed packs. Use a dedicated folder and close Voxora first.

```powershell
.\.venv\Scripts\python.exe scripts\voices.py --sources
.\.venv\Scripts\python.exe scripts\voices.py --import-from "D:\VoxoraPacks"
.\.venv\Scripts\python.exe scripts\voices.py --check
```

## Test an installer build

```powershell
.\.venv\Scripts\python.exe tests\runtime_check.py
.\.venv\Scripts\python.exe tests\download_voices_check.py
.\.venv\Scripts\python.exe tests\virtual_mic_setup.py
.\.venv\Scripts\python.exe scripts\package.py --qa
```

The first three checks are offline. Packaging requires network access. The optional `VerifySetup.exe` is a separate test harness. It installs in a test directory beside itself, uses no real shortcuts or drivers, and must stay out of the release. Run with `preview` to render the UI, `effects` to test the base app, or `exercise` to test the full install including real publisher downloads and a test shortcut. Review [voice terms](../Stemmer.txt) before running the full test.

Publish only the versioned setup EXE and `SHA256SUMS.txt`. The first setup requires the upstream services. If a publisher changes a file, the installer rejects the changed file.
