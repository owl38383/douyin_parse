from fastapi import APIRouter, Query, Request, HTTPException
from api.models.response import ResponseModel, ErrorResponseModel
from core.crawler import DouyinAPICrawler

router = APIRouter(prefix="/api/douyin", tags=["live"])
crawler = DouyinAPICrawler()

@router.get("/fetch_live_info", response_model=ResponseModel, summary="获取直播流数据")
async def fetch_live_info(
    request: Request,
    webcast_id: str = Query(..., description="直播间webcast_id")
):
    try:
        data = await crawler.fetch_live_info(webcast_id)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"webcast_id": webcast_id}
        ).dict())

@router.get("/fetch_live_info_by_room_id", response_model=ResponseModel, summary="获取指定用户直播流数据")
async def fetch_live_info_by_room_id(
    request: Request,
    room_id: str = Query(..., description="直播间room_id")
):
    try:
        data = await crawler.fetch_live_info_by_room_id(room_id)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"room_id": room_id}
        ).dict())

@router.get("/fetch_live_gift_rank", response_model=ResponseModel, summary="获取直播间礼物排行榜")
async def fetch_live_gift_rank(
    request: Request,
    room_id: str = Query(..., description="直播间room_id"),
    rank_type: int = Query(default=30, description="排行类型")
):
    try:
        data = await crawler.fetch_live_gift_rank(room_id, rank_type)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"room_id": room_id}
        ).dict())

@router.get("/extract_webcast_id", response_model=ResponseModel, summary="提取直播间ID")
async def extract_webcast_id(
    request: Request,
    url: str = Query(..., description="直播间URL")
):
    try:
        webcast_id = await crawler.extract_webcast_id(url)
        return ResponseModel(code=200, router=request.url.path, data={"webcast_id": webcast_id})
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"url": url}
        ).dict())
