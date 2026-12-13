"""Launcher của skill — chuyển lệnh sang lazydoc_core.bootstrap (chỉ dùng thư viện chuẩn).

Logic nằm trong lazydoc_core/bootstrap.py.
"""

import sys
from pathlib import Path

# scripts/ → gốc skill
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lazydoc_core.bootstrap import main  # noqa: E402

sys.exit(main(sys.argv[1:]))
