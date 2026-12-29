from importlib.metadata import version

__version__ = version("actilca")
from .bundle import verify_run
from .exchange import import_file, inspect_file
from .provider import check_provider
from .review import review_file, verify_package
from .run import run_study

__all__ = [
    "__version__",
    "check_provider",
    "import_file",
    "inspect_file",
    "review_file",
    "run_study",
    "verify_package",
    "verify_run",
]
