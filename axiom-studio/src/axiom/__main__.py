"""Allow "python -m axiom" to start the app."""  # module purpose
import sys  # exit code
from .app import main  # entry point
sys.exit(main())  # start the app and return its exit code
