"""
抖音全功能API服务启动脚本
"""
import uvicorn
import sys
import os

# 添加项目根目录到Python路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    print("启动抖音全功能API服务...")
    print("API文档地址: http://localhost:8001/docs")
    print("按 Ctrl+C 停止服务")
    
    uvicorn.run(
        "api.main:app",
        host="0.0.0.0",
        port=8001,
        reload=True,
        log_level="info"
    )
