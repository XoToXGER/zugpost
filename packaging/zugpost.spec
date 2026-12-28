# PyInstaller-Bauplan für Windows und macOS: pyinstaller packaging/zugpost.spec
import os, re, sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata
root = os.path.dirname(SPECPATH); version = re.search(r'VERSION\s*=\s*"([^"]+)"', open(os.path.join(root, "zugpost", "__init__.py"), encoding="utf-8").read())[1]
win, mac = sys.platform == "win32", sys.platform == "darwin"
a = Analysis([os.path.join(SPECPATH, "start.py")], pathex=[root], datas=[(os.path.join(root, n), "zugpost") for n in ("LIESMICH.md", "NEUIGKEITEN.md")] + copy_metadata("keyring") + (collect_data_files("tzdata") if win else []),
             hiddenimports=["zugpost." + f[:-3] for f in os.listdir(os.path.join(root, "zugpost")) if f.startswith("mod_")] + collect_submodules("keyring.backends") + (["tzdata"] if win else ["AppKit"]), excludes=["setuptools", "tkinter", "numpy", "PIL", "unittest.mock", "PySide6.QtQuick3D", "PySide6.QtCharts", "PySide6.Qt3DCore"])

# Ballast weglassen: Oberflächenbausteine aus QML, 3D, Diagramme, Entwicklerwerkzeuge und fremde Sprachen des eingebauten Browsers
LOS = re.compile(r"(^|/)Qt/qml/|(^|/)PySide6/qml/|qtwebengine_devtools_resources|(^|/)(lib)?Qt6?(3D|Quick3D|QuickControls2|QuickDialogs2|QuickTemplates2|QuickTimeline|QuickParticles|QuickEffects|QuickShapes|QuickVectorImage|QuickLayouts|QuickTest|Labs|Charts|DataVis|Graphs|Location|VirtualKeyboard|WaylandCompositor|Multimedia|SpatialAudio|Sensors|SerialPort|Scxml|StateMachine|RemoteObjects|TextToSpeech|Bodymovin|Designer|Help|Test|Sql|WebView|WebEngineQuick|PdfQuick|Bluetooth|Nfc|QmlLocalStorage|QmlDesignSupport|QmlNetwork|QmlXmlListModel|WebSockets|PositioningQuick|WebChannelQuick|ShaderTools)|plugins/qmltooling/|qtvirtualkeyboardplugin|qtposition_nmea")
SPRACHE = re.compile(r"translations/(qtwebengine_locales/)?[^/]+\.(qm|pak)$|qtwebengine_locales/[^/]+\.pak$|QtWebEngineCore.*/[^/]+\.lproj/")
DEUTSCH = re.compile(r"(_de|_en|/de|/en-US)\.(qm|pak)$|/(de|en|en_US)\.lproj/")


def schlank(toc):
    weg = lambda n: bool(LOS.search(n)) or bool(SPRACHE.search(n)) and not DEUTSCH.search(n)
    return [t for t in toc if not weg(t[0].replace("\\", "/"))]


a.binaries, a.datas = schlank(a.binaries), schlank(a.datas)
exe = EXE(PYZ(a.pure), a.scripts, [], exclude_binaries=True, name="Zugpost", console=False, icon=os.path.join(root, "data", "zugpost.ico" if win else "zugpost.icns"))
col = COLLECT(exe, a.binaries, a.datas, name="Zugpost")
if mac:
    app = BUNDLE(col, name="Zugpost.app", icon=os.path.join(root, "data", "zugpost.icns"), bundle_identifier="de.zugpost.Zugpost", version=version, info_plist={
        "CFBundleDisplayName": "Zugpost", "CFBundleDevelopmentRegion": "de", "NSHighResolutionCapable": True, "LSApplicationCategoryType": "public.app-category.productivity", "NSRequiresAquaSystemAppearance": False,
        "CFBundleURLTypes": [{"CFBundleURLName": "E-Mail", "CFBundleURLSchemes": ["mailto"]}]})
