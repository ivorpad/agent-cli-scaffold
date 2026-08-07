"""__DESC__"""

#: Read from the installed metadata rather than written twice. pyproject.toml
#: owns the number; a copy here is one a release has to remember to bump.
try:
    from importlib.metadata import PackageNotFoundError, version as _version

    __version__ = _version("__PKG__")
except PackageNotFoundError:  # a source tree nobody has installed
    __version__ = "0+unknown"
