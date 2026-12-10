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
        from PySide6.QtGui import QIcon
        from PySide6.QtWidgets import QApplication
        from gui.main import DouyinGUIApp

        app = QApplication(sys.argv)
        icon_path = project_root / "assets" / "yingsu_icon.png"
        if icon_path.is_file():
            app.setWindowIcon(QIcon(str(icon_path)))
        # Use Qt's Windows 11 native control style when it is available.
        # This keeps menus, tables, buttons and scroll bars consistent with
        # the user's Windows desktop instead of applying a web-like skin.
        app.setStyle("windows11")
        window = DouyinGUIApp()
        if icon_path.is_file():
            window.setWindowIcon(QIcon(str(icon_path)))
        window.show()
        return app.exec()
    except ImportError as e:
        print(f"错误: 缺少必要的依赖: {e}")
        print("请运行: pip install -r requirements.txt")
        return 1


if __name__ == "__main__":
    sys.exit(main())
