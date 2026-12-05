"""Test setup: headless Qt and a private settings folder for every test run."""  # module purpose

import os  # environment variables

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # run Qt without a screen (cloud and CI)
os.environ.setdefault("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")  # never touch a real keychain in tests
