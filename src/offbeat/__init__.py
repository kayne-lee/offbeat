"""offbeat: sync a WHOOP 5.0 / MG strap to your Mac over Bluetooth, with no account or subscription."""
from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("offbeat")
except PackageNotFoundError:  # running from an uninstalled source tree
    __version__ = "0.1.0"
