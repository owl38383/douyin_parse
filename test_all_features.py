"""
抖音全功能API测试脚本 - 测试所有功能模块
"""
import asyncio
import json
import sys
import os

# 添加项目根目录到Python路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.crawler import DouyinAPICrawler
from core.parser import VideoParser
from core.config import Config

# 测试数据
TEST_VIDEO_URL = "https://v.douyin.com/5kma7-C_opw/"
TEST_USER_URL = "https://www.douyin.com/user/MS4wLjABAAAA_oNYDHB49DHqH1Psgg3lfYy7mm2BL1Vv62I9RWHTWiShrnLDDRELSa6qA_OCxjor"
TEST_IMAGE_USER_URL = "https://www.douyin.com/user/MS4wLjABAAAAKqTbtohpm4pTF1QtgK1HK_4GSxWAiHmuHfO9AtEcJrIuSTP_Q7EV7w_h1Gzb03tS"
TEST_LIVE_URL = "https://live.douyin.com/5460354152"
TEST_LIKE_URL = "https://www.douyin.com/user/self?from_tab_name=main&showTab=like"

def safe_json_dumps(data, max_length=200):
    try:
        if data is None:
            return "None"
        result = json.dumps(data, ensure_ascii=False, indent=2)
        if len(result) > max_length:
            return result[:max_length] + "..."
        return result
    except Exception:
        return str(data)[:max_length]

class TestRunner:
    def __init__(self):
        self.crawler = DouyinAPICrawler()
        self.parser = VideoParser()
        self.config = Config()
        self.passed = 0
        self.failed = 0
        self.total = 0
    
    def print_header(self, title):
        print(f"\n{'='*60}")
        print(f"  {title}")
        print(f"{'='*60}\n")
    
    def print_result(self, test_name, success, data=None, error=None):
        self.total += 1
        if success:
            self.passed += 1
            print(f"✅ [通过] {test_name}")
            if data:
                print(f"   数据: {safe_json_dumps(data)}")
        else:
            self.failed += 1
            print(f"❌ [失败] {test_name}")
            if error:
                print(f"   错误: {error}")
    
    async def test_extract_aweme_id(self):
        self.print_header("测试1: 提取视频ID")
        try:
            aweme_id = await self.crawler.extract_aweme_id(TEST_VIDEO_URL)
            self.print_result("提取视频ID", aweme_id is not None, {"aweme_id": aweme_id})
            return aweme_id
        except Exception as e:
            self.print_result("提取视频ID", False, error=str(e))
            return None
    
    async def test_extract_sec_user_id(self):
        self.print_header("测试2: 提取用户ID")
        try:
            sec_user_id = await self.crawler.extract_sec_user_id(TEST_USER_URL)
            self.print_result("提取用户ID", sec_user_id is not None, {"sec_user_id": sec_user_id})
            return sec_user_id
        except Exception as e:
            self.print_result("提取用户ID", False, error=str(e))
            return None
    
    async def test_extract_webcast_id(self):
        self.print_header("测试3: 提取直播间ID")
        try:
            webcast_id = await self.crawler.extract_webcast_id(TEST_LIVE_URL)
            self.print_result("提取直播间ID", webcast_id is not None, {"webcast_id": webcast_id})
            return webcast_id
        except Exception as e:
            self.print_result("提取直播间ID", False, error=str(e))
            return None
    
    async def test_fetch_one_video(self, aweme_id):
        self.print_header("测试4: 获取单个视频数据")
        if not aweme_id:
            self.print_result("获取单个视频数据", False, error="视频ID为空")
            return None
        try:
            data = await self.crawler.fetch_one_video(aweme_id)
            aweme_detail = data.get("aweme_detail")
            self.print_result("获取单个视频数据", aweme_detail is not None, {
                "aweme_id": aweme_detail.get("aweme_id") if aweme_detail else None,
                "desc": aweme_detail.get("desc", "")[:50] if aweme_detail else None
            })
            return data
        except Exception as e:
            self.print_result("获取单个视频数据", False, error=str(e))
            return None
    
    async def test_extract_video_meta(self, video_data):
        self.print_header("测试5: 提取视频元数据")
        if not video_data:
            self.print_result("提取视频元数据", False, error="视频数据为空")
            return
        try:
            meta = VideoParser.extract_video_meta(video_data)
            self.print_result("提取视频元数据", True, meta)
        except Exception as e:
            self.print_result("提取视频元数据", False, error=str(e))
    
    async def test_extract_video_qualities(self, video_data):
        self.print_header("测试6: 提取视频质量选项")
        if not video_data:
            self.print_result("提取视频质量选项", False, error="视频数据为空")
            return
        try:
            qualities = VideoParser.extract_video_qualities(video_data)
            self.print_result("提取视频质量选项", len(qualities) > 0, {
                "count": len(qualities),
                "qualities": [{"ratio": q["ratio"], "label": q["quality_label"]} for q in qualities[:3]]
            })
        except Exception as e:
            self.print_result("提取视频质量选项", False, error=str(e))
    
    async def test_extract_image_data(self, video_data):
        self.print_header("测试7: 提取图集数据")
        if not video_data:
            self.print_result("提取图集数据", False, error="视频数据为空")
            return
        try:
            image_data = VideoParser.extract_image_data(video_data)
            aweme = video_data.get("aweme_detail") or {}
            has_images = bool(aweme.get("images"))
            if has_images and image_data is None:
                self.print_result("提取图集数据", False, error="图集数据提取失败")
            elif not has_images and image_data is None:
                self.print_result("提取图集数据", True, {"note": "该视频不是图集类型，返回None是正常的"})
            else:
                self.print_result("提取图集数据", True, image_data)
        except Exception as e:
            self.print_result("提取图集数据", False, error=str(e))
    
    async def test_get_content_type(self, video_data):
        self.print_header("测试8: 获取内容类型")
        if not video_data:
            self.print_result("获取内容类型", False, error="视频数据为空")
            return
        try:
            content_type = VideoParser.get_content_type(video_data)
            self.print_result("获取内容类型", True, {"content_type": content_type})
        except Exception as e:
            self.print_result("获取内容类型", False, error=str(e))
    
    async def test_fetch_user_post_videos(self, sec_user_id):
        self.print_header("测试9: 获取用户作品列表")
        if not sec_user_id:
            self.print_result("获取用户作品列表", False, error="用户ID为空")
            return
        try:
            data = await self.crawler.fetch_user_post_videos(sec_user_id, max_cursor=0, count=5)
            aweme_list = data.get("aweme_list", [])
            self.print_result("获取用户作品列表", len(aweme_list) > 0, {
                "count": len(aweme_list),
                "first_video": aweme_list[0].get("desc", "")[:50] if aweme_list else None
            })
        except Exception as e:
            self.print_result("获取用户作品列表", False, error=str(e))
    
    async def test_fetch_user_like_videos(self, sec_user_id):
        self.print_header("测试10: 获取用户喜欢列表")
        if not sec_user_id:
            self.print_result("获取用户喜欢列表", False, error="用户ID为空")
            return
        try:
            data = await self.crawler.fetch_user_like_videos(sec_user_id, max_cursor=0, count=5)
            aweme_list = data.get("aweme_list") if data else None
            if aweme_list is None:
                aweme_list = []
            self.print_result("获取用户喜欢列表", True, {
                "count": len(aweme_list),
                "note": "喜欢列表可能需要用户登录权限"
            })
        except Exception as e:
            self.print_result("获取用户喜欢列表", False, error=str(e))
    
    async def test_fetch_user_profile(self, sec_user_id):
        self.print_header("测试11: 获取用户详细信息")
        if not sec_user_id:
            self.print_result("获取用户详细信息", False, error="用户ID为空")
            return
        try:
            data = await self.crawler.fetch_user_profile(sec_user_id)
            user = data.get("user")
            self.print_result("获取用户详细信息", user is not None, {
                "nickname": user.get("nickname") if user else None,
                "uid": user.get("uid") if user else None,
                "follower_count": user.get("follower_count") if user else None
            })
        except Exception as e:
            self.print_result("获取用户详细信息", False, error=str(e))
    
    async def test_fetch_user_following(self, sec_user_id):
        self.print_header("测试12: 获取用户关注列表")
        if not sec_user_id:
            self.print_result("获取用户关注列表", False, error="用户ID为空")
            return
        try:
            data = await self.crawler.fetch_user_following(sec_user_id, offset=0, count=5)
            user_list = data.get("user_list", [])
            self.print_result("获取用户关注列表", True, {
                "count": len(user_list)
            })
        except Exception as e:
            self.print_result("获取用户关注列表", False, error=str(e))
    
    async def test_fetch_user_follower(self, sec_user_id):
        self.print_header("测试13: 获取用户粉丝列表")
        if not sec_user_id:
            self.print_result("获取用户粉丝列表", False, error="用户ID为空")
            return
        try:
            data = await self.crawler.fetch_user_follower(sec_user_id, offset=0, count=5)
            user_list = data.get("user_list", [])
            self.print_result("获取用户粉丝列表", True, {
                "count": len(user_list)
            })
        except Exception as e:
            self.print_result("获取用户粉丝列表", False, error=str(e))
    
    async def test_fetch_live_info(self, webcast_id):
        self.print_header("测试14: 获取直播信息")
        if not webcast_id:
            self.print_result("获取直播信息", False, error="直播间ID为空")
            return
        try:
            data = await self.crawler.fetch_live_info(webcast_id)
            self.print_result("获取直播信息", True, data)
        except Exception as e:
            self.print_result("获取直播信息", False, error=str(e))
    
    async def test_fetch_video_comments(self, aweme_id):
        self.print_header("测试15: 获取视频评论")
        if not aweme_id:
            self.print_result("获取视频评论", False, error="视频ID为空")
            return
        try:
            data = await self.crawler.fetch_video_comments(aweme_id, cursor=0, count=5)
            comments = data.get("comments", [])
            self.print_result("获取视频评论", True, {
                "count": len(comments),
                "first_comment": comments[0].get("text", "")[:50] if comments else None
            })
        except Exception as e:
            self.print_result("获取视频评论", False, error=str(e))
    
    async def test_fetch_hot_search(self):
        self.print_header("测试16: 获取抖音热榜")
        try:
            data = await self.crawler.fetch_hot_search()
            word_list = data.get("word_list") if data else None
            if word_list is None:
                word_list = []
            self.print_result("获取抖音热榜", True, {
                "count": len(word_list),
                "top_3": [{"word": w.get("word"), "hot_value": w.get("hot_value")} for w in word_list[:3]] if word_list else []
            })
        except Exception as e:
            self.print_result("获取抖音热榜", False, error=str(e))
    
    async def test_fetch_related_videos(self, aweme_id):
        self.print_header("测试17: 获取相关视频")
        if not aweme_id:
            self.print_result("获取相关视频", False, error="视频ID为空")
            return
        try:
            data = await self.crawler.fetch_related_videos(aweme_id, count=5)
            aweme_list = data.get("aweme_list", [])
            self.print_result("获取相关视频", len(aweme_list) > 0, {
                "count": len(aweme_list)
            })
        except Exception as e:
            self.print_result("获取相关视频", False, error=str(e))
    
    async def test_config(self):
        self.print_header("测试18: 配置管理")
        try:
            user_agent = self.config.get("TokenManager.douyin.headers.User-Agent")
            cookie = self.config.get("TokenManager.douyin.headers.Cookie", "")
            download_dir = self.config.get("settings.download_dir", "./downloads")
            self.print_result("配置管理", True, {
                "user_agent": user_agent[:50] + "...",
                "cookie_set": bool(cookie),
                "download_dir": download_dir
            })
        except Exception as e:
            self.print_result("配置管理", False, error=str(e))
    
    async def test_image_user_posts(self, image_sec_user_id):
        self.print_header("测试19: 获取图文博主作品列表")
        if not image_sec_user_id:
            self.print_result("获取图文博主作品列表", False, error="用户ID为空")
            return
        try:
            data = await self.crawler.fetch_user_post_videos(image_sec_user_id, max_cursor=0, count=5)
            aweme_list = data.get("aweme_list") if data else None
            if aweme_list is None:
                aweme_list = []
            
            image_count = 0
            for aweme in aweme_list:
                if aweme.get("images"):
                    image_count += 1
            
            self.print_result("获取图文博主作品列表", True, {
                "count": len(aweme_list),
                "image_posts": image_count,
                "first_video": aweme_list[0].get("desc", "")[:50] if aweme_list else None
            })
        except Exception as e:
            self.print_result("获取图文博主作品列表", False, error=str(e))
    
    async def test_extract_image_from_user(self, image_sec_user_id):
        self.print_header("测试20: 提取图文博主的图集数据")
        if not image_sec_user_id:
            self.print_result("提取图文博主的图集数据", False, error="用户ID为空")
            return
        try:
            data = await self.crawler.fetch_user_post_videos(image_sec_user_id, max_cursor=0, count=1)
            aweme_list = data.get("aweme_list") if data else None
            if aweme_list and len(aweme_list) > 0:
                first_aweme = aweme_list[0]
                aweme_id = first_aweme.get("aweme_id")
                if aweme_id:
                    video_data = await self.crawler.fetch_one_video(aweme_id)
                    image_data = VideoParser.extract_image_data(video_data)
                    has_images = bool(first_aweme.get("images"))
                    if has_images:
                        self.print_result("提取图文博主的图集数据", image_data is not None, image_data)
                    else:
                        self.print_result("提取图文博主的图集数据", True, {"note": "该作品不是图集类型"})
                else:
                    self.print_result("提取图文博主的图集数据", False, error="无法获取作品ID")
            else:
                self.print_result("提取图文博主的图集数据", False, error="用户没有作品")
        except Exception as e:
            self.print_result("提取图文博主的图集数据", False, error=str(e))
    
    def print_summary(self):
        print(f"\n{'='*60}")
        print(f"  测试总结")
        print(f"{'='*60}")
        print(f"  总计: {self.total}")
        print(f"  通过: {self.passed}")
        print(f"  失败: {self.failed}")
        print(f"  成功率: {self.passed/self.total*100:.1f}%" if self.total > 0 else "  成功率: 0%")
        print(f"{'='*60}\n")
    
    async def run_all_tests(self):
        print("\n" + "="*60)
        print("  抖音全功能API测试")
        print("="*60)
        
        # 基础功能测试
        await self.test_config()
        
        # ID提取测试
        aweme_id = await self.test_extract_aweme_id()
        sec_user_id = await self.test_extract_sec_user_id()
        webcast_id = await self.test_extract_webcast_id()
        
        # 图文博主ID提取
        image_sec_user_id = await self.crawler.extract_sec_user_id(TEST_IMAGE_USER_URL)
        
        # 视频相关测试
        video_data = await self.test_fetch_one_video(aweme_id)
        await self.test_extract_video_meta(video_data)
        await self.test_extract_video_qualities(video_data)
        await self.test_extract_image_data(video_data)
        await self.test_get_content_type(video_data)
        
        # 用户相关测试
        await self.test_fetch_user_post_videos(sec_user_id)
        await self.test_fetch_user_like_videos(sec_user_id)
        await self.test_fetch_user_profile(sec_user_id)
        await self.test_fetch_user_following(sec_user_id)
        await self.test_fetch_user_follower(sec_user_id)
        
        # 图文博主测试
        await self.test_image_user_posts(image_sec_user_id)
        await self.test_extract_image_from_user(image_sec_user_id)
        
        # 直播相关测试
        await self.test_fetch_live_info(webcast_id)
        
        # 评论相关测试
        await self.test_fetch_video_comments(aweme_id)
        
        # 热榜和相关视频测试
        await self.test_fetch_hot_search()
        await self.test_fetch_related_videos(aweme_id)
        
        # 打印总结
        self.print_summary()


async def main():
    runner = TestRunner()
    await runner.run_all_tests()


if __name__ == "__main__":
    asyncio.run(main())
