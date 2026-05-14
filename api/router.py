from fastapi import APIRouter
from fastapi.middleware.cors import CORSMiddleware

from api.endpoints import video, user, live, comment, hot

api_router = APIRouter()

# Include all routers
api_router.include_router(video.router)
api_router.include_router(user.router)
api_router.include_router(live.router)
api_router.include_router(comment.router)
api_router.include_router(hot.router)
