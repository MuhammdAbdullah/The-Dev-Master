"""Entry script for the packaged Windows app (PyInstaller starts here)."""  # module purpose
import sys  # exit code
from axiom.app import main  # the app's entry point
sys.exit(main())  # run Axiom Studio
