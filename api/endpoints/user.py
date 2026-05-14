from fastapi import APIRouter, Query, Request, HTTPException
from api.models.response import ResponseModel, ErrorResponseModel
from core.crawler import DouyinAPICrawler

router = APIRouter(prefix="/api/douyin", tags=["user"])
crawler = DouyinAPICrawler()

@router.get("/fetch_user_profile", response_model=ResponseModel, summary="获取用户详细信息")
async def fetch_user_profile(
    request: Request,
    sec_user_id: str = Query(..., description="用户sec_user_id")
):
    try:
        data = await crawler.fetch_user_profile(sec_user_id)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"sec_user_id": sec_user_id}
        ).dict())

@router.get("/fetch_user_following", response_model=ResponseModel, summary="获取用户关注列表")
async def fetch_user_following(
    request: Request,
    sec_user_id: str = Query(..., description="用户sec_user_id"),
    offset: int = Query(default=0, description="偏移量"),
    count: int = Query(default=20, description="每页数量")
):
    try:
        data = await crawler.fetch_user_following(sec_user_id, offset, count)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"sec_user_id": sec_user_id}
        ).dict())

@router.get("/fetch_user_follower", response_model=ResponseModel, summary="获取用户粉丝列表")
async def fetch_user_follower(
    request: Request,
    sec_user_id: str = Query(..., description="用户sec_user_id"),
    offset: int = Query(default=0, description="偏移量"),
    count: int = Query(default=20, description="每页数量")
):
    try:
        data = await crawler.fetch_user_follower(sec_user_id, offset, count)
        return ResponseModel(code=200, router=request.url.path, data=data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"sec_user_id": sec_user_id}
        ).dict())

@router.get("/extract_sec_user_id", response_model=ResponseModel, summary="提取用户sec_user_id")
async def extract_sec_user_id(
    request: Request,
    url: str = Query(..., description="用户主页URL")
):
    try:
        sec_user_id = await crawler.extract_sec_user_id(url)
        return ResponseModel(code=200, router=request.url.path, data={"sec_user_id": sec_user_id})
    except Exception as e:
        raise HTTPException(status_code=400, detail=ErrorResponseModel(
            code=400, router=request.url.path, params={"url": url}
        ).dict())
