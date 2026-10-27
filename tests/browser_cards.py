"""Compatibility entry point for the redesigned card and navigation workflow."""
import os
os.environ.setdefault('UX_TEST_URL',os.getenv('CARDS_TEST_URL','http://127.0.0.1:8767'))
import browser_ux
