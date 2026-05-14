from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from api.router import api_router
import uvicorn

app = FastAPI(
    title="抖音全功能API",
    description="整合抖音所有功能的API服务 - 视频、用户、直播、评论、搜索、热榜",
    version="3.0.0"
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include all routers
app.include_router(api_router)

@app.get("/")
async def root():
    return {
        "message": "抖音全功能API服务",
        "version": "3.0.0",
        "docs": "/docs",
        "features": [
            "视频解析下载",
            "用户作品/喜欢/收藏/合辑",
            "用户信息和关注/粉丝列表",
            "直播流和直播间信息",
            "视频评论和回复",
            "抖音热榜",
            "相关视频推荐"
        ]
    }

@app.get("/health")
async def health():
    return {"status": "ok"}

if __name__ == "__main__":
    uvicorn.run("api.main:app", host="0.0.0.0", port=8001, reload=True)
