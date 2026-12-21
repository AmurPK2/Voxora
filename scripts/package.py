"""Build the single per-user installer after building the native DSP on Windows."""
from pathlib import Path
import argparse
import hashlib
import os
import subprocess
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

import runtime

ROOT = Path(__file__).resolve().parents[1]
CSC = Path(os.environ["WINDIR"])/"Microsoft.NET/Framework64/v4.0.30319/csc.exe"
VERSION = "2.4.0"
# Intentionally no globs from the developer checkout. Never ship preferences,
# recordings, developer environments, third-party packs or the driver.
FILES = """
app.py effects.py engine.py fitting.py glass.py listening.py my_voice.py pads.py
personal_tuning.py quality.py route_watch.py routing.py samples.py soundboard.py
studio.py visuals.py voice_analysis.py assets/Voxora.ico assets/Voxora.svg
assets/Voxora.png assets/down.svg dsp/__init__.py dsp/voice_v2.dll
dsp/include/linear/LICENSE.txt dsp/include/stretch/LICENSE.txt
Stemmer.txt docs/credits.md requirements.txt tests/host_check.py scripts/__init__.py
scripts/voices.py scripts/virtual_mic.py scripts/runtime.py
scripts/download_voices.py scripts/install_client.py
""".split()


def compile_cs(out, *args):
    subprocess.run([str(CSC),"/nologo","/platform:x64","/target:winexe","/codepage:65001",
                    r"/win32icon:assets\Voxora.ico","/r:System.Windows.Forms.dll",
                    "/out:"+str(out), *args], cwd=ROOT, check=True)


def build(output, qa=False):
    output.mkdir(exist_ok=True,parents=True)
    if [w[0] for w in runtime.WHEELS] != (ROOT/"requirements.txt").read_text("utf-8-sig").splitlines():
        raise RuntimeError("Review wheel hashes before changing the pinned Python packages")
    for name in ("Launcher.cs","visuals.py","scripts/SetupCore.cs","scripts/SetupWindow.cs"):
        if VERSION not in (ROOT/name).read_text("utf-8-sig"):
            raise RuntimeError("Check release version in "+name)
    with tempfile.TemporaryDirectory(dir=output) as folder:
        tmp=Path(folder)
        runtime.prepare(tmp)
        compile_cs(tmp/"Voxora.exe","Launcher.cs")
        payload=tmp/"app.zip"
        with ZipFile(payload,"w", ZIP_DEFLATED,compresslevel=6) as z:
            for name in FILES:
                path=ROOT/name
                if path.resolve()!=path:
                    raise ValueError("Unexpected link in package")
                z.write(path,name)
            z.write(tmp/"Voxora.exe","Voxora.exe")
            for path in sorted((tmp/"runtime").iterdir()):
                if not path.is_file():
                    raise ValueError("Unexpected directory in the Python runtime")
                z.write(path,"runtime/"+path.name)
        args=["/r:System.Drawing.dll","/r:System.IO.Compression.dll","/r:Microsoft.CSharp.dll",
              "/resource:"+str(payload)+",Voxora.Payload",r"/resource:docs\hero.png,Voxora.Hero",
              r"scripts\SetupCore.cs",r"scripts\SetupWindow.cs"]
        target=output/("Voxora-Setup-"+VERSION+".exe")
        compile_cs(tmp/target.name,*args)
        (tmp/target.name).replace(target)
        if qa:
            compile_cs(output/"VerifySetup.exe","/define:SETUP_TEST",*args)
    digest=hashlib.sha256(target.read_bytes()).hexdigest()
    (output/"SHA256SUMS.txt").write_text(digest+"  "+target.name+"\n",encoding="ascii")
    print(target, target.stat().st_size, digest)


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path,default=ROOT/"dist")
    ap.add_argument("--qa",action="store_true",help="Also build a separate isolated test host")
    args=ap.parse_args()
    build(args.out.resolve(),args.qa)
