# PyInstaller recipe for Axiom Studio (run: pyinstaller packaging/axiom-studio.spec from the axiom-studio folder)
# Collect PySide6 and the app package with their data files
from PyInstaller.utils.hooks import collect_submodules  # find every app module (workspaces load lazily)

# Analyse the entry script and everything it imports
a = Analysis(
    ["axiom_studio.py"],  # entry script
    pathex=["../src"],  # where the axiom package lives
    hiddenimports=collect_submodules("axiom"),  # include lazily loaded workspaces
    datas=[("../src/axiom/engines/freecad_host.py", "axiom/engines")],  # script run inside FreeCAD
    excludes=["tkinter"],  # not used
)
# Bundle the Python modules
pyz = PYZ(a.pure)
# The windowed executable
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Axiom Studio", console=False)
# One folder with the exe and its libraries
coll = COLLECT(exe, a.binaries, a.datas, name="Axiom Studio")
