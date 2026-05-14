from pydantic import BaseModel
from typing import Optional, List, Any

class ResponseModel(BaseModel):
    code: int = 200
    message: str = "success"
    data: Any = None
    router: Optional[str] = None

class ErrorResponseModel(BaseModel):
    code: int = 400
    message: str = "error"
    router: Optional[str] = None
    params: Optional[dict] = None

class VideoQualityResponse(BaseModel):
    url: str
    ratio: str
    bit_rate: int
    quality_label: str

class ImageDataResponse(BaseModel):
    image_urls: List[str]
    image_count: int
    preview_url: Optional[str] = None
    is_live: bool = False

class VideoMetaResponse(BaseModel):
    aweme_id: Optional[str] = None
    desc: str = ""
    author: dict = {}
    statistics: dict = {}
    cover: str = ""
    content_type: str = "video"
    duration: int = 0
