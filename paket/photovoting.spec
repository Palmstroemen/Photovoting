# PyInstaller-Bauplan für die Laptop-Fassung. Aufruf (im Projektordner):  pyinstaller --noconfirm paket/photovoting.spec
# Windows: eine einzelne Photovoting.exe · macOS: Photovoting.app · Linux: eine einzelne Datei „Photovoting“.
import sys
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs

datas = [("../photovoting/web", "photovoting/web")]
binaries, hidden = [], ["photovoting.laptop", "photovoting.server", "photovoting.katalog", "photovoting.aussen"]
for paket in ("imageio_ffmpeg", "pillow_heif"):
    d, b, h = collect_all(paket)
    datas += d; binaries += b; hidden += h

a = Analysis(["start.py"], pathex=[".."], datas=datas, binaries=binaries, hiddenimports=hidden, noarchive=False)
pyz = PYZ(a.pure)
icon = "icon.png"

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Photovoting", console=False, icon=icon)
    coll = COLLECT(exe, a.binaries, a.datas, name="Photovoting")
    app = BUNDLE(coll, name="Photovoting.app", icon=icon, bundle_identifier="io.github.palmstroemen.photovoting",
                 info_plist={"NSHighResolutionCapable": True, "LSApplicationCategoryType": "public.app-category.photography",
                             "NSLocalNetworkUsageDescription": "Photovoting zeigt die Diaschau für Fernseher und Handys im Heimnetz."})
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="Photovoting", console=False, icon=icon, upx=False)
