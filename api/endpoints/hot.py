from fastapi import APIRouter, Query, Request, HTTPException
from api.models.response import ResponseModel, ErrorResponseModel
from core.crawler import DouyinAPICrawler

router = APIRouter(prefix="/api/douyin", tags=["search"])
crawler = DouyinAPICrawler()

@router.get("/hot_search", response_model=ResponseModel, summary="获取抖音热榜")
async def hot_search(request: Request):
    try:
        data = await crawler.fetch_hot_search()
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path
        ).dict())

@router.get("/fetch_related_videos", response_model=ResponseModel, summary="获取相关视频")
async def fetch_related_videos(
    request: Request,
    aweme_id: str = Query(..., description="作品id"),
    count: int = Query(default=20, description="数量")
):
    try:
        data = await crawler.fetch_related_videos(aweme_id, count)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"aweme_id": aweme_id}
        ).dict())
