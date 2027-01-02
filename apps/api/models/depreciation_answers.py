"""What a door of the section 32 block register answers (POST-A-998)."""
from __future__ import annotations

from typing import ClassVar

from models.answers import StoredRow


class RecordedAssetBlock(StoredRow):
    """The block as it stands once one fact of it is recorded."""
    TABLE: ClassVar[str] = "income_tax_asset_blocks"
