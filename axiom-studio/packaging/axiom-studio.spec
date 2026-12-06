# PyInstaller recipe for Axiom Studio (run: pyinstaller axiom-studio.spec from the packaging folder)
# Collect the app package and the optional Python engines with their data files and DLLs
from PyInstaller.utils.hooks import collect_all, collect_submodules  # hook helpers

datas = [("../src/axiom/engines/freecad_host.py", "axiom/engines"), ("../docs/help/cad", "docs/help/cad")]  # script run inside FreeCAD; CAD help pages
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

# Second program in the same folder: engine setup and self-check (packaging/axiom_setup.py), run by the installer and the Start menu
s = Analysis(
    ["axiom_setup.py"],  # entry script
    pathex=["."],  # engine_check.py sits next to it
    hiddenimports=["engine_check"],  # imported after a sys.path change, so name it
    excludes=["tkinter"],  # not used
)
# Its Python modules
spyz = PYZ(s.pure)
# The windowed setup executable (the installer reads its exit code and report file, so no console is needed)
sexe = EXE(spyz, s.scripts, [], exclude_binaries=True, name="Axiom Engine Setup", console=False)
# One folder with both programs and their shared libraries
coll = COLLECT(exe, a.binaries, a.datas, sexe, s.binaries, s.datas, name="Axiom Studio")
