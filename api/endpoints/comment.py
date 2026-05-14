from fastapi import APIRouter, Query, Request, HTTPException
from api.models.response import ResponseModel, ErrorResponseModel
from core.crawler import DouyinAPICrawler

router = APIRouter(prefix="/api/douyin", tags=["comment"])
crawler = DouyinAPICrawler()

@router.get("/fetch_video_comments", response_model=ResponseModel, summary="获取视频评论数据")
async def fetch_video_comments(
    request: Request,
    aweme_id: str = Query(..., description="作品id"),
    cursor: int = Query(default=0, description="游标"),
    count: int = Query(default=20, description="数量")
):
    try:
        data = await crawler.fetch_video_comments(aweme_id, cursor, count)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"aweme_id": aweme_id}
        ).dict())

@router.get("/fetch_video_comments_reply", response_model=ResponseModel, summary="获取评论回复数据")
async def fetch_video_comments_reply(
    request: Request,
    item_id: str = Query(..., description="作品id"),
    comment_id: str = Query(..., description="评论id"),
    cursor: int = Query(default=0, description="游标"),
    count: int = Query(default=20, description="数量")
):
    try:
        data = await crawler.fetch_video_comments_reply(item_id, comment_id, cursor, count)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"item_id": item_id, "comment_id": comment_id}
        ).dict())
