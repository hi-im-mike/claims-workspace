import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
RULES_ROOT = HERE.parent
default_packs = RULES_ROOT.parent.parent / "product-lines"
if not default_packs.exists():
    default_packs = Path("/app/product-lines")
os.environ.setdefault("RULES_PACKS_DIR", str(default_packs))
os.environ.pop("RULES_DATABASE_URL", None)
FIXTURES = RULES_ROOT / "contract" / "fixtures"
