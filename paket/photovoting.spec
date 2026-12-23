# PyInstaller-Bauplan für die Laptop-Fassung. Aufruf (im Projektordner):  pyinstaller --noconfirm paket/photovoting.spec
# Windows: eine einzelne Photovoting.exe · macOS: Photovoting.app · Linux: eine einzelne Datei „Photovoting“.
import os
import sys
from PyInstaller.utils.hooks import collect_all

WURZEL = os.path.abspath(os.path.join(SPECPATH, ".."))           # Projektordner, egal von wo gebaut wird
datas = [(os.path.join(WURZEL, "photovoting", "web"), "photovoting/web")]
binaries, hidden = [], ["photovoting.laptop", "photovoting.server", "photovoting.katalog", "photovoting.aussen"]
for paket in ("imageio_ffmpeg", "pillow_heif"):
    d, b, h = collect_all(paket)
    datas += d; binaries += b; hidden += h

a = Analysis([os.path.join(SPECPATH, "start.py")], pathex=[WURZEL], datas=datas, binaries=binaries, hiddenimports=hidden, noarchive=False)
pyz = PYZ(a.pure)
icon = os.path.join(SPECPATH, "icon.png")

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Photovoting", console=False, icon=icon)
    coll = COLLECT(exe, a.binaries, a.datas, name="Photovoting")
    app = BUNDLE(coll, name="Photovoting.app", icon=icon, bundle_identifier="io.github.palmstroemen.photovoting",
                 info_plist={"NSHighResolutionCapable": True, "LSApplicationCategoryType": "public.app-category.photography",
                             "NSLocalNetworkUsageDescription": "Photovoting zeigt die Diaschau für Fernseher und Handys im Heimnetz."})
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="Photovoting", console=False, icon=icon, upx=False)
