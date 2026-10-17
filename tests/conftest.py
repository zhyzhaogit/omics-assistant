"""Shared pytest setup: repository-root imports and a hermetic environment.

`biomni/agent/a1.py` calls `load_dotenv(".env", override=False)` at import
time, so any test module importing it leaks the developer's root `.env` into
`os.environ` during collection. Pin the auth defaults the suite historically
assumes so the results do not depend on whether a `.env` file happens to
exist; `override=False` means an explicitly set value always wins.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("BIOMNI_AUTH_MODE", "disabled")
os.environ.setdefault("BIOMNI_ALLOW_REGISTER", "")
os.environ.setdefault("BIOMNI_COOKIE_SECURE", "")
# Unit tests opt into the explicit in-memory backend; deployed services must
# provide BIOMNI_FUSION_DB_PATH instead.
os.environ.setdefault("BIOMNI_ALLOW_MEMORY_STORAGE", "1")
