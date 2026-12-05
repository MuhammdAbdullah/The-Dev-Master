# PyInstaller recipe for Axiom Studio (run: pyinstaller axiom-studio.spec from the packaging folder)
# Collect the app package and the optional Python engines with their data files and DLLs
from PyInstaller.utils.hooks import collect_all, collect_submodules  # hook helpers

datas = [("../src/axiom/engines/freecad_host.py", "axiom/engines")]  # script run inside FreeCAD
binaries = []  # extra DLLs
hidden = collect_submodules("axiom")  # include lazily loaded workspaces
for package in ("OCP", "gmsh", "snap7", "asyncua", "pypdf", "serial", "keyring", "anthropic"):  # optional engines and libraries loaded at run time
    try:  # a package may be missing on the build machine
        d, b, h = collect_all(package)  # its data, DLLs and modules
        datas += d  # add data files
        binaries += b  # add DLLs
        hidden += h  # add modules
    except Exception as exc:  # not installed
        print(f"skip {package}: {exc}")  # say so in the build log

# Analyse the entry script and everything it imports
a = Analysis(
    ["axiom_studio.py"],  # entry script
    pathex=["../src"],  # where the axiom package lives
    datas=datas,  # data files
    binaries=binaries,  # DLLs
    hiddenimports=hidden,  # modules found only at run time
    excludes=["tkinter"],  # not used
)
# Bundle the Python modules
pyz = PYZ(a.pure)
# The windowed executable
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Axiom Studio", console=False)
# One folder with the exe and its libraries
coll = COLLECT(exe, a.binaries, a.datas, name="Axiom Studio")
