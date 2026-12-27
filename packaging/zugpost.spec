# PyInstaller-Bauplan für Windows und macOS: pyinstaller packaging/zugpost.spec
import os, re, sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata
root = os.path.dirname(SPECPATH); version = re.search(r'VERSION\s*=\s*"([^"]+)"', open(os.path.join(root, "zugpost", "__init__.py"), encoding="utf-8").read())[1]
win, mac = sys.platform == "win32", sys.platform == "darwin"
a = Analysis([os.path.join(SPECPATH, "start.py")], pathex=[root], datas=[(os.path.join(root, n), "zugpost") for n in ("LIESMICH.md", "NEUIGKEITEN.md")] + copy_metadata("keyring") + (collect_data_files("tzdata") if win else []),
             hiddenimports=collect_submodules("keyring.backends") + (["tzdata"] if win else ["AppKit"]), excludes=["tkinter", "numpy", "PIL", "unittest.mock", "PySide6.QtQuick3D", "PySide6.QtCharts", "PySide6.Qt3DCore"])
exe = EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name="Zugpost", console=False, icon=os.path.join(root, "data", "zugpost.ico" if win else "zugpost.icns"))
col = COLLECT(exe, a.binaries, a.datas, name="Zugpost")
if mac:
    app = BUNDLE(col, name="Zugpost.app", icon=os.path.join(root, "data", "zugpost.icns"), bundle_identifier="de.zugpost.Zugpost", version=version, info_plist={
        "CFBundleDisplayName": "Zugpost", "CFBundleDevelopmentRegion": "de", "NSHighResolutionCapable": True, "LSApplicationCategoryType": "public.app-category.productivity", "NSRequiresAquaSystemAppearance": False,
        "CFBundleURLTypes": [{"CFBundleURLName": "E-Mail", "CFBundleURLSchemes": ["mailto"]}]})
