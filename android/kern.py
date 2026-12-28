"""Stellt den Python-Teil der App zusammen: python3 android/kern.py <Zielordner>"""
import importlib.util, shutil, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; OUT = Path(sys.argv[1]).resolve(); shutil.rmtree(OUT, ignore_errors=True); (OUT / "zugpost").mkdir(parents=True)
for n in "__init__ store net mailutil rules ical extras crypt gcal plat sigcore demo ki bezug layout sorter smime pgp update ed25519".split():
    shutil.copy(ROOT / "zugpost" / f"{n}.py", OUT / "zugpost")
skip = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyi", "zoneinfo*tar*"); shutil.copytree(ROOT / "android/py/zpdroid", OUT / "zpdroid", ignore=skip); shutil.copy(ROOT / "android/shim/keyring.py", OUT)
for n in ("dateutil", "tzdata"):
    shutil.copytree(Path(importlib.util.find_spec(n).origin).parent, OUT / n, ignore=skip)
shutil.copy(importlib.util.find_spec("six").origin, OUT / "six.py")
