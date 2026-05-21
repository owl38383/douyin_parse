"""Entry point for the Douyin GUI application."""

from __future__ import annotations

import sys
from pathlib import Path

# Add project root to Python path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))


def main() -> int:
    """Run the Douyin GUI application."""
    try:
        from PySide6.QtWidgets import QApplication
        from gui.main import DouyinGUIApp

        app = QApplication(sys.argv)
        window = DouyinGUIApp()
        window.show()
        return app.exec()
    except ImportError as e:
        print(f"错误: 缺少必要的依赖: {e}")
        print("请运行: pip install -r requirements.txt")
        return 1


if __name__ == "__main__":
    sys.exit(main())
