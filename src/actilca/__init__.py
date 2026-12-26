from importlib.metadata import version

__version__ = version("actilca")
from .exchange import import_file, inspect_file

__all__ = ["__version__", "import_file", "inspect_file"]
