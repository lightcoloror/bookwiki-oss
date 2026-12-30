from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BookWikiPaths:
    data_dir: Path

    @classmethod
    def default(cls) -> BookWikiPaths:
        return cls(Path(os.environ.get("BOOKWIKI_DEMO_DATA", ".bookwiki-demo")))
