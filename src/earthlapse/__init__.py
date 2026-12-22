"""earthlapse: watch any place on Earth change, from free satellite images."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("earthlapse")  # from pyproject.toml, the one place it is set
except PackageNotFoundError:  # run from a source tree that was never installed
    __version__ = "unknown"
