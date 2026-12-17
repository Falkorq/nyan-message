"""Shared Chromium launcher and artifact directory helper for Playwright browser tests."""
import os
from pathlib import Path

WINDOWS_CHROME = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')


def launch_browser(playwright):
    explicit = os.getenv('CHROME_PATH', '').strip()
    if explicit:
        return playwright.chromium.launch(executable_path=explicit, headless=True)
    try:
        return playwright.chromium.launch(headless=True)
    except Exception:
        if WINDOWS_CHROME.is_file():
            return playwright.chromium.launch(executable_path=str(WINDOWS_CHROME), headless=True)
        raise


def artifact_dir(name):
    base = os.getenv('SMOKE_ARTIFACT_DIR') or os.getenv('BRAND_ARTIFACT_DIR')
    path = (Path(base) / name) if base else (Path('outputs') / name)
    path.mkdir(parents=True, exist_ok=True)
    return path
