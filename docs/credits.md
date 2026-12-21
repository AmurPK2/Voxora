# Components and credits

Voxora is maintained by [@AmurPK2](https://github.com/AmurPK2).

- The bundled native effect engine uses [Signalsmith Stretch](../dsp/include/stretch/LICENSE.txt) and [Signalsmith Linear](../dsp/include/linear/LICENSE.txt). Both MIT notices are included in the source and the Windows package.
- The Windows installer includes [CPython 3.14.11](https://www.python.org/downloads/release/python-31411/) and its license in `runtime/LICENSE.txt`. The private search path is configured for Voxora. [Python dependencies](../requirements.txt) are downloaded from PyPI during setup. They include PySide6, NumPy, SciPy, sounddevice, pycaw and pedalboard. The local build uses Zig and the .NET Framework compiler.
- Setup downloads the optional [Beatrice](https://prj-beatrice.com/) voice conversion plugin and models from their publishers. See the [pinned versions](../scripts/download_voices.py) and [offline import instructions](../scripts/voices.py).
- [VB-CABLE](https://www.vb-cable.com/) by VB-Audio is donationware. Contributions are welcome. The optional driver setup opens the publisher's separate installer. Review [licensing](https://vb-audio.com/Services/licensing.htm) for professional use.
- AI voices use the French multispeaker bank by [fox3000foxy](https://huggingface.co/fox3000foxy/beatrice-fr-multispeaker) and VCTK banks from [Nekochu](https://huggingface.co/Nekochu/RVC-VCTK_Voice-sample). The anime bank uses [GokRack](https://huggingface.co/GokRack/beatrice-gokrack-voice-collection), [Kurage](https://huggingface.co/yasyune/Kurage_Kikoto_Beatrice_2.0.0-beta.2) and [Shigure](https://huggingface.co/yasyune/Shigure_Tokina_Beatrice_2.0.0-beta.2). See [individual credits and use terms](../Stemmer.txt).
- The built-in soundboard synthesizes its eight sounds locally. The Donald Trump preset is a signal-processing parody effect. It contains no samples or trained likeness.

The repository does not include third-party voice models, VST binaries, virtual audio drivers or private recordings. Each external component retains its own terms.
