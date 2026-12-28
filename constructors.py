"""Instantiate registered classes using the first supported argument list."""

from __future__ import annotations

from inspect import signature


def construct_registered(factory, *argument_options: tuple):
    """Select a compatible signature before invoking the constructor once."""
    factory_signature = signature(factory)
    for arguments in argument_options:
        try:
            factory_signature.bind(*arguments)
        except TypeError:
            continue
        return factory(*arguments)
    raise TypeError(f"No supported constructor signature for {factory!r}")
