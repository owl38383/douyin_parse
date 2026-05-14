"""
抖音全功能GUI启动脚本
"""
import sys
import os

# 添加项目根目录到Python路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    try:
        from PySide6.QtWidgets import QApplication
        from gui.main import DouyinGUIApp
        
        app = QApplication(sys.argv)
        window = DouyinGUIApp()
        window.show()
        sys.exit(app.exec())
    except ImportError as e:
        print(f"错误: 缺少必要的依赖: {e}")
        print("请运行: pip install -r requirements.txt")
        sys.exit(1)
