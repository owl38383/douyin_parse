from fastapi import APIRouter, Query, Request, HTTPException
from api.models.response import ResponseModel, ErrorResponseModel
from core.crawler import DouyinAPICrawler
from core.parser import VideoParser

router = APIRouter(prefix="/api/douyin", tags=["video"])
crawler = DouyinAPICrawler()
parser = VideoParser()

@router.get("/fetch_one_video", response_model=ResponseModel, summary="获取单个作品数据")
async def fetch_one_video(
    request: Request,
    aweme_id: str = Query(..., description="作品id")
):
    try:
        data = await crawler.fetch_one_video(aweme_id)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"aweme_id": aweme_id}
        ).dict())

@router.get("/fetch_user_post_videos", response_model=ResponseModel, summary="获取用户主页作品数据")
async def fetch_user_post_videos(
    request: Request,
    sec_user_id: str = Query(..., description="用户sec_user_id"),
    max_cursor: int = Query(default=0, description="最大游标"),
    count: int = Query(default=20, description="每页数量")
):
    try:
        data = await crawler.fetch_user_post_videos(sec_user_id, max_cursor, count)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"sec_user_id": sec_user_id}
        ).dict())

@router.get("/fetch_user_like_videos", response_model=ResponseModel, summary="获取用户喜欢作品数据")
async def fetch_user_like_videos(
    request: Request,
    sec_user_id: str = Query(..., description="用户sec_user_id"),
    max_cursor: int = Query(default=0, description="最大游标"),
    count: int = Query(default=20, description="每页数量")
):
    try:
        data = await crawler.fetch_user_like_videos(sec_user_id, max_cursor, count)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"sec_user_id": sec_user_id}
        ).dict())

@router.get("/fetch_user_collection_videos", response_model=ResponseModel, summary="获取用户收藏作品数据")
async def fetch_user_collection_videos(
    request: Request,
    cookie: str = Query(..., description="用户Cookie"),
    cursor: int = Query(default=0, description="游标"),
    count: int = Query(default=20, description="每页数量")
):
    try:
        data = await crawler.fetch_user_collection_videos(cookie, cursor, count)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"cookie": "***"}
        ).dict())

@router.get("/fetch_user_mix_videos", response_model=ResponseModel, summary="获取用户合辑作品数据")
async def fetch_user_mix_videos(
    request: Request,
    mix_id: str = Query(..., description="合辑id"),
    cursor: int = Query(default=0, description="游标"),
    count: int = Query(default=20, description="每页数量")
):
    try:
        data = await crawler.fetch_user_mix_videos(mix_id, cursor, count)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"mix_id": mix_id}
        ).dict())

@router.get("/extract_video_qualities", response_model=ResponseModel, summary="提取视频质量选项")
async def extract_video_qualities(
    request: Request,
    aweme_id: str = Query(..., description="作品id")
):
    try:
        data = await crawler.fetch_one_video(aweme_id)
        qualities = VideoParser.extract_video_qualities(data)
        return ResponseModel(code=200, router=request.url.path, data={"qualities": qualities})
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"aweme_id": aweme_id}
        ).dict())

@router.get("/extract_image_data", response_model=ResponseModel, summary="提取图集数据")
async def extract_image_data(
    request: Request,
    aweme_id: str = Query(..., description="作品id")
):
    try:
        data = await crawler.fetch_one_video(aweme_id)
        image_data = VideoParser.extract_image_data(data)
        return ResponseModel(code=200, router=request.url.path, data=image_data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"aweme_id": aweme_id}
        ).dict())

@router.get("/get_content_type", response_model=ResponseModel, summary="获取内容类型")
async def get_content_type(
    request: Request,
    aweme_id: str = Query(..., description="作品id")
):
    try:
        data = await crawler.fetch_one_video(aweme_id)
        content_type = VideoParser.get_content_type(data)
        return ResponseModel(code=200, router=request.url.path, data={"content_type": content_type})
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"aweme_id": aweme_id}
        ).dict())
