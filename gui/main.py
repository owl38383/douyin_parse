"""
抖音全功能GUI主程序 - 整合所有抖音功能
"""
import sys
import os
import json
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QTabWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QTextEdit, QTableWidget, QTableWidgetItem,
    QHeaderView, QSpinBox, QCheckBox, QFileDialog, QMessageBox, QProgressBar,
    QSplitter, QGroupBox, QFormLayout, QComboBox, QScrollArea
)
from PySide6.QtCore import Qt, QThread, Signal, QUrl, QSize
from PySide6.QtGui import QPixmap, QIcon
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply

from core.crawler import DouyinAPICrawler
from core.parser import VideoParser
from core.config import Config

class WorkerThread(QThread):
    finished = Signal(object)
    error = Signal(str)
    progress = Signal(int)

    def __init__(self, func, *args, **kwargs):
        super().__init__()
        self.func = func
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            import asyncio
            import inspect
            result = self.func(*self.args, **self.kwargs)
            if inspect.iscoroutine(result):
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                result = loop.run_until_complete(result)
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))

class BatchDownloadWorker(QThread):
    progress = Signal(int, int, str)
    finished_signal = Signal(int, int, str)
    status_update = Signal(str, str)
    
    def __init__(self, crawler, parser, aweme_ids, save_dir, quality=None):
        super().__init__()
        self.crawler = crawler
        self.parser = parser
        self.aweme_ids = aweme_ids
        self.save_dir = save_dir
        self.quality = quality
    
    def run(self):
        import asyncio
        downloaded = 0
        failed = 0
        total = len(self.aweme_ids)
        
        for i, aweme_id in enumerate(self.aweme_ids):
            try:
                self.progress.emit(i + 1, total, f"正在下载 {aweme_id}...")
                self.status_update.emit(aweme_id, "下载中...")
                
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                data = loop.run_until_complete(self.crawler.fetch_one_video(aweme_id))
                
                content_type = VideoParser.get_content_type(data)
                
                if content_type == "video":
                    qualities = VideoParser.extract_video_qualities(data)
                    if qualities:
                        url = self._select_quality_url(qualities, self.quality)
                        filename = f"{aweme_id}.mp4"
                        self.parser.download_video(url, self.save_dir, filename)
                        self.status_update.emit(aweme_id, "成功")
                        downloaded += 1
                    else:
                        self.status_update.emit(aweme_id, "失败")
                        failed += 1
                else:
                    image_data = VideoParser.extract_image_data(data)
                    if image_data:
                        img_dir = os.path.join(self.save_dir, aweme_id)
                        self.parser.download_images(image_data["image_urls"], img_dir, image_data.get("is_live", False))
                        self.status_update.emit(aweme_id, "成功")
                        downloaded += 1
                    else:
                        self.status_update.emit(aweme_id, "失败")
                        failed += 1
            except Exception as e:
                print(f"下载失败 {aweme_id}: {e}")
                self.status_update.emit(aweme_id, "失败")
                failed += 1
        
        self.finished_signal.emit(downloaded, failed, self.save_dir)
    
    def _select_quality_url(self, qualities, target_quality):
        if not target_quality:
            return qualities[0]["url"]
        
        for q in qualities:
            if q.get("ratio") == target_quality:
                return q["url"]
        
        return qualities[0]["url"]

class DouyinGUIApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.config = Config()
        self.crawler = DouyinAPICrawler()
        self.parser = VideoParser(cookie=self.config.get("TokenManager.douyin.headers.Cookie", ""))
        self.current_thread = None
        self.current_sec_user_id = None
        self.network_managers = []
        
        self.init_ui()
        
    def init_ui(self):
        self.setWindowTitle("抖音全功能工具 v3.0.0")
        self.setGeometry(100, 100, 1200, 800)
        
        # 主布局
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        
        # 标签页
        self.tabs = QTabWidget()
        main_layout.addWidget(self.tabs)
        
        # 添加所有功能标签页
        self.tabs.addTab(self.create_video_tab(), "视频下载")
        self.tabs.addTab(self.create_user_tab(), "用户解析")
        self.tabs.addTab(self.create_live_tab(), "直播解析")
        self.tabs.addTab(self.create_comment_tab(), "评论查看")
        self.tabs.addTab(self.create_hot_tab(), "抖音热榜")
        self.tabs.addTab(self.create_settings_tab(), "设置")
        
    def create_video_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)
        
        # 顶部输入区
        input_layout = QHBoxLayout()
        input_layout.addWidget(QLabel("链接:"))
        self.video_url_input = QTextEdit()
        self.video_url_input.setPlaceholderText("输入抖音分享链接，每行一个...")
        self.video_url_input.setMaximumHeight(60)
        input_layout.addWidget(self.video_url_input)
        
        parse_btn = QPushButton("解析")
        parse_btn.setMinimumWidth(80)
        parse_btn.clicked.connect(self.parse_videos)
        input_layout.addWidget(parse_btn)
        layout.addLayout(input_layout)
        
        self.status_label = QLabel("等待输入...")
        layout.addWidget(self.status_label)
        
        # 视频列表
        self.video_table = QTableWidget()
        self.video_table.setColumnCount(11)
        self.video_table.setHorizontalHeaderLabels(["选择", "缩略图", "视频ID", "描述", "作者", "发布时间", "时长/图片", "点赞", "评论", "分享", "状态"])
        self.video_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.video_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.video_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.video_table.verticalHeader().setDefaultSectionSize(80)
        self.video_table.setIconSize(QSize(120, 80))
        self.video_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.video_table.horizontalHeader().setSectionsClickable(True)
        self.video_table.horizontalHeader().sectionClicked.connect(self.on_header_clicked)
        self.all_selected = False
        layout.addWidget(self.video_table, stretch=1)
        
        # 底部操作栏
        bottom_layout = QHBoxLayout()
        bottom_layout.addWidget(QLabel("下载分辨率:"))
        self.quality_combo = QComboBox()
        self.quality_combo.setMinimumWidth(180)
        bottom_layout.addWidget(self.quality_combo)
        self.quality_info = QLabel("")
        bottom_layout.addWidget(self.quality_info)
        bottom_layout.addStretch()
        
        self.download_progress = QProgressBar()
        self.download_progress.setMaximumWidth(200)
        self.download_progress.setVisible(False)
        bottom_layout.addWidget(self.download_progress)
        
        download_selected_btn = QPushButton("下载选中")
        download_selected_btn.setMinimumWidth(100)
        download_selected_btn.clicked.connect(self.download_selected_videos)
        bottom_layout.addWidget(download_selected_btn)
        layout.addLayout(bottom_layout)
        
        return widget
    
    def create_user_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)
        
        # 用户信息
        group1 = QGroupBox("用户信息查询")
        layout1 = QVBoxLayout()
        layout1.setContentsMargins(8, 8, 8, 8)
        layout1.setSpacing(5)
        
        user_input_layout = QHBoxLayout()
        user_input_layout.setSpacing(5)
        user_input_layout.addWidget(QLabel("用户链接:"), 0)
        self.user_profile_input = QComboBox()
        self.user_profile_input.setEditable(True)
        self.user_profile_input.setPlaceholderText("输入用户主页链接...")
        self.user_profile_input.setMaximumHeight(25)
        self.load_user_history()
        user_input_layout.addWidget(self.user_profile_input, 1)
        
        fetch_btn = QPushButton("查询")
        fetch_btn.setMaximumWidth(60)
        fetch_btn.clicked.connect(self.fetch_user_profile)
        user_input_layout.addWidget(fetch_btn, 0)
        
        clear_history_btn = QPushButton("清除历史")
        clear_history_btn.setMaximumWidth(70)
        clear_history_btn.clicked.connect(self.clear_user_history)
        user_input_layout.addWidget(clear_history_btn, 0)
        
        layout1.addLayout(user_input_layout)
        
        self.user_profile_info = QTextEdit()
        self.user_profile_info.setReadOnly(True)
        self.user_profile_info.setMaximumHeight(100)
        layout1.addWidget(self.user_profile_info)
        
        group1.setLayout(layout1)
        group1.setMaximumHeight(180)
        layout.addWidget(group1, 0)
        
        # 用户作品/喜欢/收藏
        group2 = QGroupBox("用户内容")
        layout2 = QVBoxLayout()
        layout2.setContentsMargins(8, 8, 8, 8)
        layout2.setSpacing(5)
        
        content_type_layout = QHBoxLayout()
        content_type_layout.setSpacing(5)
        content_type_layout.addWidget(QLabel("内容类型:"), 0)
        self.content_type_combo = QComboBox()
        self.content_type_combo.setMaximumWidth(100)
        self.content_type_combo.addItems(["作品", "喜欢", "收藏"])
        content_type_layout.addWidget(self.content_type_combo, 0)
        
        fetch_content_btn = QPushButton("获取")
        fetch_content_btn.setMaximumWidth(60)
        fetch_content_btn.clicked.connect(self.fetch_user_content)
        content_type_layout.addWidget(fetch_content_btn, 0)
        content_type_layout.addStretch(1)
        
        layout2.addLayout(content_type_layout, 0)
        
        self.user_content_table = QTableWidget()
        self.user_content_table.setColumnCount(8)
        self.user_content_table.setHorizontalHeaderLabels(["视频ID", "描述", "点赞", "评论", "分享", "发布时间", "类型", "操作"])
        self.user_content_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.user_content_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.user_content_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.user_content_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.user_content_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.user_content_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.user_content_table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.user_content_table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.user_content_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.user_content_table.verticalHeader().setDefaultSectionSize(50)
        layout2.addWidget(self.user_content_table, 1)
        
        # 翻页控件
        pagination_layout = QHBoxLayout()
        pagination_layout.setSpacing(5)
        
        self.prev_page_btn = QPushButton("上一页")
        self.prev_page_btn.setMaximumWidth(70)
        self.prev_page_btn.setEnabled(False)
        self.prev_page_btn.clicked.connect(self.prev_page)
        pagination_layout.addWidget(self.prev_page_btn, 0)
        
        self.page_label = QLabel("第 1 页")
        self.page_label.setMinimumWidth(80)
        self.page_label.setAlignment(Qt.AlignCenter)
        pagination_layout.addWidget(self.page_label, 0)
        
        self.next_page_btn = QPushButton("下一页")
        self.next_page_btn.setMaximumWidth(70)
        self.next_page_btn.setEnabled(False)
        self.next_page_btn.clicked.connect(self.next_page)
        pagination_layout.addWidget(self.next_page_btn, 0)
        
        pagination_layout.addStretch(1)
        
        self.page_size_combo = QComboBox()
        self.page_size_combo.setMaximumWidth(80)
        self.page_size_combo.addItems(["10", "20", "50"])
        self.page_size_combo.setCurrentText("20")
        self.page_size_combo.currentTextChanged.connect(self.on_page_size_changed)
        pagination_layout.addWidget(QLabel("每页:"), 0)
        pagination_layout.addWidget(self.page_size_combo, 0)
        
        self.content_count_label = QLabel("共 0 条")
        pagination_layout.addWidget(self.content_count_label, 0)
        
        layout2.addLayout(pagination_layout, 0)
        
        group2.setLayout(layout2)
        layout.addWidget(group2, 1)
        
        # 翻页状态
        self.current_page = 1
        self.total_pages = 1
        self.has_more = False
        self.current_cursor = 0
        self.page_size = 20
        self.cursor_history = []
        
        return widget
    
    def create_live_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        group = QGroupBox("直播信息查询")
        layout1 = QVBoxLayout()
        
        live_layout = QHBoxLayout()
        live_layout.addWidget(QLabel("直播间链接:"))
        self.live_url_input = QLineEdit()
        self.live_url_input.setPlaceholderText("输入直播间链接...")
        live_layout.addWidget(self.live_url_input)
        
        fetch_live_btn = QPushButton("查询")
        fetch_live_btn.clicked.connect(self.fetch_live_info)
        live_layout.addWidget(fetch_live_btn)
        
        layout1.addLayout(live_layout)
        
        self.live_info = QTextEdit()
        self.live_info.setReadOnly(True)
        layout1.addWidget(self.live_info)
        
        group.setLayout(layout1)
        layout.addWidget(group)
        
        return widget
    
    def create_comment_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        group = QGroupBox("视频评论")
        layout1 = QVBoxLayout()
        
        comment_layout = QHBoxLayout()
        comment_layout.addWidget(QLabel("视频链接:"))
        self.comment_video_input = QLineEdit()
        self.comment_video_input.setPlaceholderText("输入视频链接...")
        comment_layout.addWidget(self.comment_video_input)
        
        comment_layout.addWidget(QLabel("数量:"))
        self.comment_count_spin = QSpinBox()
        self.comment_count_spin.setRange(1, 100)
        self.comment_count_spin.setValue(20)
        comment_layout.addWidget(self.comment_count_spin)
        
        fetch_comments_btn = QPushButton("获取评论")
        fetch_comments_btn.clicked.connect(self.fetch_comments)
        comment_layout.addWidget(fetch_comments_btn)
        
        layout1.addLayout(comment_layout)
        
        self.comments_table = QTableWidget()
        self.comments_table.setColumnCount(4)
        self.comments_table.setHorizontalHeaderLabels(["用户", "评论内容", "点赞数", "时间"])
        self.comments_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.comments_table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout1.addWidget(self.comments_table)
        
        group.setLayout(layout1)
        layout.addWidget(group)
        
        return widget
    
    def create_hot_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        group = QGroupBox("抖音热榜")
        layout1 = QVBoxLayout()
        
        btn_layout = QHBoxLayout()
        fetch_hot_btn = QPushButton("获取热榜")
        fetch_hot_btn.clicked.connect(self.fetch_hot_list)
        btn_layout.addWidget(fetch_hot_btn)
        btn_layout.addStretch()
        
        layout1.addLayout(btn_layout)
        
        self.hot_table = QTableWidget()
        self.hot_table.setColumnCount(4)
        self.hot_table.setHorizontalHeaderLabels(["排名", "标题", "热度", "链接"])
        self.hot_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.hot_table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout1.addWidget(self.hot_table)
        
        group.setLayout(layout1)
        layout.addWidget(group)
        
        return widget
    
    def create_settings_tab(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        
        group = QGroupBox("配置管理")
        layout1 = QFormLayout()
        
        # Cookie设置
        self.cookie_input = QTextEdit()
        self.cookie_input.setMaximumHeight(100)
        current_cookie = self.config.get("TokenManager.douyin.headers.Cookie", "")
        self.cookie_input.setPlainText(current_cookie)
        layout1.addRow("Cookie:", self.cookie_input)
        
        # 下载目录
        dir_layout = QHBoxLayout()
        self.download_dir_input = QLineEdit()
        self.download_dir_input.setText(self.config.get("settings.download_dir", "./downloads"))
        dir_layout.addWidget(self.download_dir_input)
        
        browse_btn = QPushButton("浏览")
        browse_btn.clicked.connect(self.browse_download_dir)
        dir_layout.addWidget(browse_btn)
        
        layout1.addRow("下载目录:", dir_layout)
        
        # 保存按钮
        save_btn = QPushButton("保存配置")
        save_btn.clicked.connect(self.save_config)
        layout1.addWidget(save_btn)
        
        group.setLayout(layout1)
        layout.addWidget(group)
        
        # API信息
        api_group = QGroupBox("API服务信息")
        api_layout = QVBoxLayout()
        api_info = QLabel(
            "API服务地址: http://localhost:8000\n"
            "API文档地址: http://localhost:8000/docs\n\n"
            "启动API服务: python start_api.py\n"
            "启动GUI程序: python start_gui.py"
        )
        api_layout.addWidget(api_info)
        api_group.setLayout(api_layout)
        layout.addWidget(api_group)
        
        layout.addStretch()
        
        return widget
    
    # 功能实现
    def parse_videos(self):
        text = self.video_url_input.toPlainText()
        if not text.strip():
            QMessageBox.warning(self, "警告", "请输入视频链接")
            return
        
        lines = [line.strip() for line in text.split("\n") if line.strip()]
        if not lines:
            QMessageBox.warning(self, "警告", "请输入有效的视频链接")
            return
        
        self.video_table.setRowCount(0)
        self.status_label.setText(f"正在解析 {len(lines)} 个视频...")
        
        from core.algorithm import AwemeIdFetcher
        aweme_ids = []
        for line in lines:
            aweme_id = AwemeIdFetcher.get_aweme_id(line)
            if aweme_id:
                aweme_ids.append(aweme_id)
        
        if not aweme_ids:
            self.status_label.setText("无法提取任何视频ID，请检查链接格式")
            return
        
        self.current_thread = WorkerThread(self.fetch_multiple_videos, aweme_ids)
        self.current_thread.finished.connect(self.on_videos_fetched)
        self.current_thread.error.connect(self.on_error)
        self.current_thread.start()
    
    def fetch_multiple_videos(self, aweme_ids):
        import asyncio
        results = []
        for aweme_id in aweme_ids:
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                data = loop.run_until_complete(self.crawler.fetch_one_video(aweme_id))
                if data:
                    results.append(data)
            except Exception as e:
                print(f"获取视频 {aweme_id} 失败: {e}")
        return results
    
    def on_videos_fetched(self, data_list):
        if not data_list:
            self.status_label.setText("解析失败，请检查链接或网络")
            return
        
        self.video_table.setRowCount(len(data_list))
        
        # 收集所有分辨率选项
        all_qualities = {}
        
        for i, data in enumerate(data_list):
            aweme = data.get("aweme_detail", data)
            
            aweme_id = aweme.get("aweme_id", "")
            desc = aweme.get("desc", "")[:30]
            author = aweme.get("author", {}).get("nickname", "")
            create_time = aweme.get("create_time", 0)
            if create_time:
                import datetime
                publish_time = datetime.datetime.fromtimestamp(create_time).strftime("%Y-%m-%d %H:%M")
            else:
                publish_time = ""
            stats = aweme.get("statistics", {})
            digg_count = stats.get("digg_count", 0)
            comment_count = stats.get("comment_count", 0)
            share_count = stats.get("share_count", 0)
            
            # 时长或图片数量
            video = aweme.get("video", {})
            duration_ms = video.get("duration", 0)
            if duration_ms:
                duration_sec = duration_ms / 1000
                duration_str = f"{int(duration_sec // 60)}:{int(duration_sec % 60):02d}"
            else:
                images = aweme.get("images", [])
                duration_str = f"{len(images)}张" if images else "-"
            
            # 获取缩略图
            cover = video.get("cover", {})
            cover_list = cover.get("url_list", [])
            cover_url = cover_list[0] if cover_list else ""
            
            # 获取分辨率信息
            qualities = VideoParser.extract_video_qualities(data)
            if qualities:
                for q in qualities:
                    ratio = q.get("ratio", "unknown")
                    if ratio not in all_qualities:
                        all_qualities[ratio] = q.get("bit_rate", 0)
                    else:
                        all_qualities[ratio] = max(all_qualities[ratio], q.get("bit_rate", 0))
            
            checkbox = QTableWidgetItem()
            checkbox.setCheckState(Qt.Unchecked)
            self.video_table.setItem(i, 0, checkbox)
            
            # 缩略图
            if cover_url:
                thumb_item = QTableWidgetItem()
                thumb_item.setData(Qt.UserRole, cover_url)
                self.video_table.setItem(i, 1, thumb_item)
                self.load_thumbnail(i, cover_url)
            else:
                self.video_table.setItem(i, 1, QTableWidgetItem("-"))
            
            self.video_table.setItem(i, 2, QTableWidgetItem(str(aweme_id)))
            self.video_table.setItem(i, 3, QTableWidgetItem(desc))
            self.video_table.setItem(i, 4, QTableWidgetItem(author))
            self.video_table.setItem(i, 5, QTableWidgetItem(publish_time))
            self.video_table.setItem(i, 6, QTableWidgetItem(duration_str))
            self.video_table.setItem(i, 7, QTableWidgetItem(str(digg_count)))
            self.video_table.setItem(i, 8, QTableWidgetItem(str(comment_count)))
            self.video_table.setItem(i, 9, QTableWidgetItem(str(share_count)))
            self.video_table.setItem(i, 10, QTableWidgetItem("待下载"))
        
        # 更新分辨率选项
        self.quality_combo.clear()
        sorted_qualities = sorted(all_qualities.items(), key=lambda x: x[1], reverse=True)
        for ratio, bit_rate in sorted_qualities:
            size_mb = bit_rate / 8 / 1024 / 1024 if bit_rate else 0
            label = f"{ratio} ({bit_rate // 1000}Kbps, ~{size_mb:.1f}MB/min)" if bit_rate else ratio
            self.quality_combo.addItem(label, ratio)
        
        if sorted_qualities:
            best_ratio, best_bit_rate = sorted_qualities[0]
            size_mb = best_bit_rate / 8 / 1024 / 1024 if best_bit_rate else 0
            self.quality_info.setText(f"最高: {best_ratio} ({best_bit_rate // 1000}Kbps, ~{size_mb:.1f}MB/min)")
        
        self.status_label.setText(f"共解析到 {len(data_list)} 个视频")
    
    def load_thumbnail(self, row, url):
        """异步加载缩略图"""
        manager = QNetworkAccessManager(self)
        self.network_managers.append(manager)
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent", b"Mozilla/5.0")
        request.setRawHeader(b"Referer", b"https://www.douyin.com/")
        reply = manager.get(request)
        
        def on_finished():
            try:
                if reply.error() == QNetworkReply.NetworkError.NoError:
                    data = reply.readAll()
                    pixmap = QPixmap()
                    pixmap.loadFromData(data)
                    if not pixmap.isNull():
                        scaled = pixmap.scaled(120, 80, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                        icon = QIcon(scaled)
                        item = self.video_table.item(row, 1)
                        if item:
                            item.setIcon(icon)
                            item.setText("")
            except Exception as e:
                print(f"加载缩略图失败: {e}")
            reply.deleteLater()
        
        reply.finished.connect(on_finished)
    
    def download_selected_videos(self):
        selected_rows = []
        for row in range(self.video_table.rowCount()):
            item = self.video_table.item(row, 0)
            if item and item.checkState() == Qt.Checked:
                selected_rows.append(row)
        
        if not selected_rows:
            QMessageBox.warning(self, "警告", "请先选择要下载的视频")
            return
        
        save_dir = self.config.get("settings.download_dir", "./downloads")
        if not os.path.exists(save_dir):
            os.makedirs(save_dir)
        
        aweme_ids = []
        for row in selected_rows:
            aweme_id_item = self.video_table.item(row, 2)
            if aweme_id_item:
                aweme_ids.append(aweme_id_item.text())
        
        if not aweme_ids:
            QMessageBox.warning(self, "警告", "无法获取视频ID")
            return
        
        selected_quality = self.quality_combo.currentData()
        
        self.download_progress.setVisible(True)
        self.download_progress.setRange(0, len(aweme_ids))
        self.download_progress.setValue(0)
        self.status_label.setText("开始下载...")
        
        self.batch_download_worker = BatchDownloadWorker(self.crawler, self.parser, aweme_ids, save_dir, selected_quality)
        self.batch_download_worker.progress.connect(self.on_batch_download_progress)
        self.batch_download_worker.finished_signal.connect(self.on_batch_download_finished)
        self.batch_download_worker.status_update.connect(self.on_download_status_update)
        self.batch_download_worker.start()
    
    def on_download_status_update(self, aweme_id, status):
        for row in range(self.video_table.rowCount()):
            item = self.video_table.item(row, 2)
            if item and item.text() == aweme_id:
                status_item = self.video_table.item(row, 10)
                if status_item:
                    status_item.setText(status)
                    if status == "成功":
                        status_item.setForeground(Qt.green)
                    elif status == "失败":
                        status_item.setForeground(Qt.red)
                    elif status == "下载中...":
                        status_item.setForeground(Qt.blue)
                break
    
    def on_header_clicked(self, index):
        if index == 0:
            self.all_selected = not self.all_selected
            state = Qt.Checked if self.all_selected else Qt.Unchecked
            for row in range(self.video_table.rowCount()):
                item = self.video_table.item(row, 0)
                if item:
                    item.setCheckState(state)
    
    def on_batch_download_progress(self, current, total, message):
        self.download_progress.setValue(current)
        self.status_label.setText(message)
    
    def on_batch_download_finished(self, success, failed, save_dir):
        self.download_progress.setVisible(False)
        QMessageBox.information(self, "下载完成", f"成功: {success}\n失败: {failed}\n保存目录: {save_dir}")
    
    def fetch_user_profile(self):
        display_text = self.user_profile_input.currentText()
        url_data = self.user_profile_input.currentData()
        url = url_data if url_data else display_text
        
        if not url.strip():
            QMessageBox.warning(self, "警告", "请输入用户链接")
            return
        
        self.save_user_history(url.strip())
        
        from core.algorithm import SecUserIdFetcher
        sec_user_id = SecUserIdFetcher.get_sec_user_id(url)
        if not sec_user_id:
            self.user_profile_info.setText("无法提取用户ID，请检查链接格式")
            return
        
        self.current_sec_user_id = sec_user_id
        
        self.current_thread = WorkerThread(self.crawler.fetch_user_profile, sec_user_id)
        self.current_thread.finished.connect(self.on_profile_fetched)
        self.current_thread.error.connect(self.on_error)
        self.current_thread.start()
    
    def on_profile_fetched(self, data):
        user = data.get("user", {})
        nickname = user.get('nickname', '')
        uid = user.get('uid', '')
        unique_id = user.get('unique_id', '')
        signature = user.get('signature', '')
        follower_count = user.get('follower_count', 0)
        following_count = user.get('following_count', 0)
        aweme_count = user.get('aweme_count', 0)
        total_favorited = user.get('total_favorited', 0)
        
        info_text = f"昵称: {nickname}\n"
        info_text += f"UID: {uid}\n"
        info_text += f"短ID: {unique_id}\n"
        info_text += f"签名: {signature}\n"
        info_text += f"粉丝: {follower_count}\n"
        info_text += f"关注: {following_count}\n"
        info_text += f"作品: {aweme_count}\n"
        info_text += f"获赞: {total_favorited}"
        
        self.user_profile_info.setText(info_text)
        
        url = self.user_profile_input.currentText()
        self.save_user_history(url, nickname)
    
    def load_user_history(self):
        history = self.config.get("user_query_history", [])
        self.user_profile_input.clear()
        for item in history[:20]:
            if isinstance(item, dict):
                display_text = item.get("display", "")
                url = item.get("url", "")
            else:
                display_text = str(item)
                url = str(item)
            if display_text:
                self.user_profile_input.addItem(display_text, url)
    
    def save_user_history(self, url: str, nickname: str = ""):
        history = self.config.get("user_query_history", [])
        
        new_item = {
            "url": url,
            "nickname": nickname,
            "display": f"{nickname}|{url}" if nickname else url
        }
        
        cleaned_history = []
        for item in history:
            if isinstance(item, dict):
                item_url = item.get("url", "")
            else:
                item_url = str(item)
            if item_url != url:
                cleaned_history.append(item if isinstance(item, dict) else {"url": item, "nickname": "", "display": item})
        
        cleaned_history.insert(0, new_item)
        cleaned_history = cleaned_history[:20]
        
        self.config.set("user_query_history", cleaned_history)
        self.load_user_history()
        
        display_text = f"{nickname}|{url}" if nickname else url
        self.user_profile_input.setCurrentText(display_text)
    
    def clear_user_history(self):
        reply = QMessageBox.question(self, "确认", "确定要清除查询历史吗？", QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            self.config.set("user_query_history", [])
            self.load_user_history()
            QMessageBox.information(self, "提示", "查询历史已清除")
    
    def fetch_user_content(self, cursor=0, is_next=True):
        if not self.current_sec_user_id:
            QMessageBox.warning(self, "警告", "请先查询用户信息")
            return
        
        content_type = self.content_type_combo.currentText()
        self.user_content_table.setRowCount(0)
        
        if is_next and cursor > 0:
            self.cursor_history.append(cursor)
        
        if content_type == "作品":
            self.current_thread = WorkerThread(self.crawler.fetch_user_post_videos, self.current_sec_user_id, cursor, self.page_size)
            self.current_thread.finished.connect(lambda data: self.on_user_content_fetched(data, cursor))
            self.current_thread.error.connect(self.on_error)
            self.current_thread.start()
        elif content_type == "喜欢":
            self.current_thread = WorkerThread(self.crawler.fetch_user_like_videos, self.current_sec_user_id, cursor, self.page_size)
            self.current_thread.finished.connect(lambda data: self.on_user_content_fetched(data, cursor))
            self.current_thread.error.connect(self.on_error)
            self.current_thread.start()
        else:
            QMessageBox.information(self, "提示", "收藏功能需要用户登录，暂不支持")
    
    def on_user_content_fetched(self, data, cursor=0):
        aweme_list = data.get("aweme_list", [])
        if not aweme_list:
            aweme_list = []
        
        has_more = data.get("has_more", 0)
        max_cursor = data.get("max_cursor", 0)
        
        self.user_content_table.setRowCount(len(aweme_list))
        
        for i, aweme in enumerate(aweme_list):
            aweme_id = aweme.get("aweme_id", "")
            desc = aweme.get("desc", "")[:50]
            stats = aweme.get("statistics", {})
            digg_count = stats.get("digg_count", 0)
            comment_count = stats.get("comment_count", 0)
            share_count = stats.get("share_count", 0)
            
            create_time = aweme.get("create_time", 0)
            if create_time:
                import time
                time_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(create_time))
            else:
                time_str = ""
            
            video = aweme.get("video", {})
            images = aweme.get("images", [])
            if images:
                content_type = f"图集({len(images)}张)"
            elif video.get("duration", 0):
                duration_sec = video.get("duration", 0) / 1000
                content_type = f"视频({int(duration_sec // 60)}:{int(duration_sec % 60):02d})"
            else:
                content_type = "视频"
            
            self.user_content_table.setItem(i, 0, QTableWidgetItem(str(aweme_id)))
            self.user_content_table.setItem(i, 1, QTableWidgetItem(desc))
            self.user_content_table.setItem(i, 2, QTableWidgetItem(str(digg_count)))
            self.user_content_table.setItem(i, 3, QTableWidgetItem(str(comment_count)))
            self.user_content_table.setItem(i, 4, QTableWidgetItem(str(share_count)))
            self.user_content_table.setItem(i, 5, QTableWidgetItem(time_str))
            self.user_content_table.setItem(i, 6, QTableWidgetItem(content_type))
            
            download_btn = QPushButton("下载")
            download_btn.setMaximumWidth(50)
            download_btn.clicked.connect(lambda checked, aid=aweme_id: self.download_single_video(aid))
            self.user_content_table.setCellWidget(i, 7, download_btn)
        
        self.has_more = has_more == 1
        self.current_cursor = max_cursor
        
        self.page_label.setText(f"第 {self.current_page} 页")
        self.content_count_label.setText(f"共 {len(aweme_list)} 条")
        self.prev_page_btn.setEnabled(self.current_page > 1)
        self.next_page_btn.setEnabled(self.has_more)
    
    def prev_page(self):
        if self.current_page > 1 and len(self.cursor_history) > 0:
            self.cursor_history.pop()
            if len(self.cursor_history) > 0:
                prev_cursor = self.cursor_history[-1]
            else:
                prev_cursor = 0
            self.current_page -= 1
            self.fetch_user_content(prev_cursor, is_next=False)
    
    def next_page(self):
        if self.has_more:
            self.current_page += 1
            self.fetch_user_content(self.current_cursor, is_next=True)
    
    def on_page_size_changed(self, text):
        try:
            self.page_size = int(text)
            self.current_page = 1
            self.current_cursor = 0
            self.cursor_history = []
            if self.current_sec_user_id:
                self.fetch_user_content(0, is_next=False)
        except ValueError:
            pass
    
    def download_single_video(self, aweme_id: str):
        save_dir = self.config.get("settings.download_dir", "./downloads")
        if not os.path.exists(save_dir):
            os.makedirs(save_dir)
        
        self.status_label.setText(f"正在下载视频 {aweme_id}...")
        
        self.current_thread = WorkerThread(self.crawler.fetch_one_video, aweme_id)
        self.current_thread.finished.connect(lambda data: self.on_video_fetched_for_download(data, save_dir))
        self.current_thread.error.connect(self.on_error)
        self.current_thread.start()
    
    def on_video_fetched_for_download(self, data, save_dir):
        aweme = data.get("aweme_detail", data)
        aweme_id = aweme.get("aweme_id", "")
        desc = aweme.get("desc", "")[:30]
        
        content_type = VideoParser.get_content_type(data)
        
        if content_type == "video":
            qualities = VideoParser.extract_video_qualities(data)
            if qualities:
                url = qualities[0]["url"]
                filename = f"{aweme_id}_{desc}.mp4" if desc else f"{aweme_id}.mp4"
                try:
                    self.parser.download_video(url, save_dir, filename)
                    QMessageBox.information(self, "下载成功", f"视频已保存到:\n{save_dir}")
                    self.status_label.setText("下载完成")
                except Exception as e:
                    QMessageBox.warning(self, "下载失败", f"错误: {str(e)}")
                    self.status_label.setText("下载失败")
            else:
                QMessageBox.warning(self, "下载失败", "无法获取视频下载地址")
        elif content_type == "image":
            image_data = VideoParser.extract_image_data(data)
            if image_data:
                img_dir = os.path.join(save_dir, f"{aweme_id}_{desc}" if desc else aweme_id)
                try:
                    self.parser.download_images(image_data["image_urls"], img_dir, image_data.get("is_live", False))
                    QMessageBox.information(self, "下载成功", f"图集已保存到:\n{img_dir}")
                    self.status_label.setText("下载完成")
                except Exception as e:
                    QMessageBox.warning(self, "下载失败", f"错误: {str(e)}")
                    self.status_label.setText("下载失败")
            else:
                QMessageBox.warning(self, "下载失败", "无法获取图片下载地址")
        else:
            QMessageBox.warning(self, "下载失败", "不支持的内容类型")
    
    def fetch_live_info(self):
        url = self.live_url_input.text()
        if not url:
            QMessageBox.warning(self, "警告", "请输入直播间链接")
            return
        
        # 使用同步方式提取webcast_id
        from core.algorithm import WebCastIdFetcher
        webcast_id = WebCastIdFetcher.get_webcast_id(url)
        if not webcast_id:
            self.live_info.setText("无法提取直播间ID，请检查链接格式")
            return
        
        self.current_thread = WorkerThread(self.crawler.fetch_live_info, webcast_id)
        self.current_thread.finished.connect(self.on_live_info_fetched)
        self.current_thread.error.connect(self.on_error)
        self.current_thread.start()
    
    def on_live_info_fetched(self, data):
        self.live_info.setText(json.dumps(data, indent=2, ensure_ascii=False))
    
    def fetch_comments(self):
        url = self.comment_video_input.text()
        if not url:
            QMessageBox.warning(self, "警告", "请输入视频链接")
            return
        
        count = self.comment_count_spin.value()
        
        # 使用同步方式提取aweme_id
        from core.algorithm import AwemeIdFetcher
        aweme_id = AwemeIdFetcher.get_aweme_id(url)
        if not aweme_id:
            self.comments_table.setRowCount(0)
            QMessageBox.warning(self, "警告", "无法提取视频ID，请检查链接格式")
            return
        
        self.current_thread = WorkerThread(self.crawler.fetch_video_comments, aweme_id, 0, count)
        self.current_thread.finished.connect(self.on_comments_fetched)
        self.current_thread.error.connect(self.on_error)
        self.current_thread.start()
    
    def on_comments_fetched(self, data):
        comments = data.get("comments", [])
        self.comments_table.setRowCount(len(comments))
        
        for i, comment in enumerate(comments):
            user = comment.get("user", {})
            self.comments_table.setItem(i, 0, QTableWidgetItem(user.get("nickname", "")))
            self.comments_table.setItem(i, 1, QTableWidgetItem(comment.get("text", "")))
            self.comments_table.setItem(i, 2, QTableWidgetItem(str(comment.get("digg_count", 0))))
            self.comments_table.setItem(i, 3, QTableWidgetItem(str(comment.get("create_time", ""))))
    
    def fetch_hot_list(self):
        self.current_thread = WorkerThread(self.crawler.fetch_hot_search)
        self.current_thread.finished.connect(self.on_hot_list_fetched)
        self.current_thread.error.connect(self.on_error)
        self.current_thread.start()
    
    def on_hot_list_fetched(self, data):
        word_list = data.get("word_list", [])
        self.hot_table.setRowCount(len(word_list))
        
        for i, item in enumerate(word_list):
            self.hot_table.setItem(i, 0, QTableWidgetItem(str(i + 1)))
            self.hot_table.setItem(i, 1, QTableWidgetItem(item.get("word", "")))
            self.hot_table.setItem(i, 2, QTableWidgetItem(str(item.get("hot_value", 0))))
            self.hot_table.setItem(i, 3, QTableWidgetItem(item.get("sentence_id", "")))
    
    def browse_download_dir(self):
        dir_path = QFileDialog.getExistingDirectory(self, "选择下载目录")
        if dir_path:
            self.download_dir_input.setText(dir_path)
    
    def save_config(self):
        cookie = self.cookie_input.toPlainText()
        download_dir = self.download_dir_input.text()
        
        self.config.set("TokenManager.douyin.headers.Cookie", cookie)
        self.config.set("settings.download_dir", download_dir)
        
        QMessageBox.information(self, "成功", "配置已保存")
    
    def on_error(self, error_msg):
        QMessageBox.critical(self, "错误", f"操作失败:\n{error_msg}")
        self.status_label.setText(f"错误: {error_msg}")
