"""Keep repository imports and test defaults independent of developer settings."""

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
