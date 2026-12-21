"""Create a multi-resolution Windows icon from the same vector used in the UI."""
import struct
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QBuffer, QIODevice
from visuals import logo

ROOT=Path(__file__).resolve().parent
def build():
    q=QApplication.instance() or QApplication([])
    sizes=(16,20,24,32,40,48,64,96,128,256)
    entries=bytearray(struct.pack('<HHH',0,1,len(sizes)))
    body=bytearray()
    for size in sizes:
        pix=logo(size)
        data=QBuffer()
        data.open(QIODevice.WriteOnly)
        assert pix.save(data,'PNG')
        raw=bytes(data.data())
        entries.extend(struct.pack('<BBBBHHII',size%256,size%256,0,0,1,32,len(raw),6+16*len(sizes)+len(body)))
        body.extend(raw)
    (ROOT/'assets/Voxora.ico').write_bytes(entries+body)
    logo(256).save(str(ROOT/'assets/Voxora.png'))
    print('Windows icon sizes',sizes)

if __name__=='__main__':
    build()
