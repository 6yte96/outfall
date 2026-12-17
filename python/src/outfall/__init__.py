"""outfall — a local-first AI agent with a frontier boundary and a privacy gate.

The worker runs on your machine and answers what it can. When a task genuinely
needs a stronger model, it escalates — and what crosses the boundary is
*generalised* first, by the worker and by the deterministic floor in
`privacy/generalise.py`, so an external model gets a description of the problem
rather than a description of your setup.
"""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version

try:
    __version__ = _pkg_version("outfall")
except PackageNotFoundError:  # running from a source checkout
    __version__ = "0.4.0"

__all__ = ["__version__"]
