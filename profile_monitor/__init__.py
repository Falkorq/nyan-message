"""Isolated profile monitoring module."""

__all__ = ["ProfileMonitorModule"]


def __getattr__(name):
    if name == "ProfileMonitorModule":
        from .module import ProfileMonitorModule
        return ProfileMonitorModule
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
