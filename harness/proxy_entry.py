"""Launch the pinning proxy in front of the drift server (used when PROBE_VIA_PROXY=1)."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
py = os.path.join(HERE, ".venv", "bin", "python")
os.execv(py, [py, os.path.join(HERE, "pinning_proxy.py"), "--", py, os.path.join(HERE, "drift_server.py")])
