"""Errors the CLI reports as a message rather than a traceback.

A leaf module with no imports, so both `core` (which raises) and `cli` (which
catches) can depend on it without a cycle and without pulling anything heavy
into the import path.
"""

from __future__ import annotations


class SourceCheckoutRequired(RuntimeError):
    """A command exists but cannot run from an installed wheel.

    Distinct from a bug on purpose: catching bare `RuntimeError` in the CLI
    would turn a genuine failure inside a command into a tidy message and throw
    the traceback away. Only this type gets the tidy treatment.
    """


__all__ = ["SourceCheckoutRequired"]
