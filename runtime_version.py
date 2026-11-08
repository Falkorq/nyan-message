"""Dependency-free guard, safe to import before configuration and storage."""
import sys


def require_python(version=None):
    if tuple(sys.version_info if version is None else version) < (3, 11):
        raise SystemExit('Nyan requires Python 3.11 or newer. Upgrade Python before starting.')
