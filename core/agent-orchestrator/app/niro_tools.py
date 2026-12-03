"""Compatibility alias. NIRO implementation now lives entirely in app.niro."""
import sys
from app import niro as _niro
sys.modules[__name__] = _niro
