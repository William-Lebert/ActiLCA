from importlib.metadata import version

__version__ = version("actilca")
from .exchange import import_file, inspect_file
from .review import review_file, verify_package

__all__ = [
    "__version__",
    "import_file",
    "inspect_file",
    "review_file",
    "verify_package",
]
