"""Main GUI application for Douyin video tools."""

from __future__ import annotations

import asyncio
import datetime
import inspect
import json
import os
import sys
import time
from typing import Any

from PySide6.QtCore import Qt, QThread, Signal, QUrl, QSize
from PySide6.QtGui import QPixmap, QIcon
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.algorithm import AwemeIdFetcher, SecUserIdFetcher
from core.config import Config
from core.crawler import DouyinAPICrawler
from core.parser import VideoParser


# Table column indices
class VideoTableColumns:
    SELECT = 0
    THUMBNAIL = 1
    VIDEO_ID = 2
    DESCRIPTION = 3
    AUTHOR = 4
    PUBLISH_TIME = 5
    DURATION = 6
    LIKES = 7
    COMMENTS = 8
    SHARES = 9
    STATUS = 10


class UserContentColumns:
    VIDEO_ID = 0
    DESCRIPTION = 1
    LIKES = 2
    COMMENTS = 3
    SHARES = 4
    PUBLISH_TIME = 5
    CONTENT_TYPE = 6
    ACTIONS = 7


# Content type labels
CONTENT_TYPE_POST = "作品"
CONTENT_TYPE_LIKE = "喜欢"
CONTENT_TYPE_FAVORITE = "收藏"

# Status colors
STATUS_SUCCESS = Qt.green
STATUS_FAILED = Qt.red
STATUS_DOWNLOADING = Qt.blue

# Default values
DEFAULT_PAGE_SIZE = 20
DEFAULT_COMMENT_COUNT = 20
MAX_HISTORY_ITEMS = 20
DESCRIPTION_MAX_LENGTH = 30
USER_CONTENT_DESC_MAX_LENGTH = 50
MAX_QUALITY_DOWNLOAD_OPTIONS = 5
THUMBNAIL_WIDTH = 120
THUMBNAIL_HEIGHT = 80


class SortableTableWidgetItem(QTableWidgetItem):
    """A table item whose numeric value is used when the column is sorted."""

    def __init__(self, text: str, sort_value: int) -> None:
        super().__init__(text)
        self.sort_value = sort_value

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, SortableTableWidgetItem):
            return self.sort_value < other.sort_value
        return super().__lt__(other)

class WorkerThread(QThread):
    """Worker thread for executing async or sync functions."""

    result_ready = Signal(object)
    error = Signal(str)
    progress = Signal(int)

    def __init__(self, func: Any, *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.func = func
        self.args = args
        self.kwargs = kwargs

    def run(self) -> None:
        try:
            result = self.func(*self.args, **self.kwargs)
            if inspect.iscoroutine(result):
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                result = loop.run_until_complete(result)
            self.result_ready.emit(result)
        except Exception as e:
            self.error.emit(str(e))


class BatchDownloadWorker(QThread):
    """Worker thread for batch downloading videos."""

    progress = Signal(int, int, str)
    finished_signal = Signal(int, int, str)
    status_update = Signal(str, str, str)
    file_progress = Signal(str, str, int, int)

    def __init__(
        self,
        crawler: DouyinAPICrawler,
        parser: VideoParser,
        aweme_ids: list[str],
        save_dir: str,
        quality: str | None = None,
    ) -> None:
        super().__init__()
        self.crawler = crawler
        self.parser = parser
        self.aweme_ids = aweme_ids
        self.save_dir = save_dir
        self.quality = quality

    def run(self) -> None:
        downloaded = 0
        failed = 0
        total = len(self.aweme_ids)

        for i, aweme_id in enumerate(self.aweme_ids):
            try:
                self.progress.emit(i + 1, total, f"正在下载 {aweme_id}...")
                self.status_update.emit(aweme_id, "", "下载中...")

                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                data = loop.run_until_complete(self.crawler.fetch_one_video(aweme_id))

                content_type = VideoParser.get_content_type(data)

                if content_type == "video":
                    qualities = VideoParser.extract_video_qualities(data)
                    if qualities:
                        selected_quality = self._select_quality(qualities, self.quality)
                        filename = f"{aweme_id}.mp4"
                        self.parser.download_video(
                            selected_quality["url"],
                            self.save_dir,
                            filename,
                            backup_urls=selected_quality.get("backup_urls", []),
                            progress_callback=lambda downloaded, total: self.file_progress.emit(
                                aweme_id, selected_quality.get("ratio", ""), downloaded, total
                            ),
                        )
                        self.status_update.emit(
                            aweme_id, selected_quality.get("ratio", ""), "成功"
                        )
                        downloaded += 1
                    else:
                        self.status_update.emit(aweme_id, "", "失败")
                        failed += 1
                else:
                    image_data = VideoParser.extract_image_data(data)
                    if image_data:
                        img_dir = os.path.join(self.save_dir, aweme_id)
                        self.parser.download_images(
                            image_data["image_urls"], img_dir, image_data.get("is_live", False)
                        )
                        self.status_update.emit(aweme_id, "", "成功")
                        downloaded += 1
                    else:
                        self.status_update.emit(aweme_id, "", "失败")
                        failed += 1
            except Exception as e:
                print(f"下载失败 {aweme_id}: {e}")
                self.status_update.emit(aweme_id, "", "失败")
                failed += 1

        self.finished_signal.emit(downloaded, failed, self.save_dir)

    @staticmethod
    def _select_quality(qualities: list[dict], target_quality: str | None) -> dict:
        """Return the requested quality, or the best available one for this video."""
        if not target_quality:
            # ``extract_video_qualities`` orders entries by bitrate (then ratio),
            # so the first item is the best available option for this video.
            return qualities[0]

        for q in qualities:
            if q.get("ratio") == target_quality:
                return q

        return qualities[0]


class QualityDownloadWorker(QThread):
    """Download one explicitly selected video quality without blocking the GUI."""

    completed = Signal(str)
    failed = Signal(str)
    progress = Signal(int, int)

    def __init__(
        self,
        parser: VideoParser,
        url: str,
        backup_urls: list[str],
        save_dir: str,
        filename: str,
    ) -> None:
        super().__init__()
        self.parser = parser
        self.url = url
        self.backup_urls = backup_urls
        self.save_dir = save_dir
        self.filename = filename

    def run(self) -> None:
        try:
            save_path = self.parser.download_video(
                self.url,
                self.save_dir,
                self.filename,
                backup_urls=self.backup_urls,
                progress_callback=lambda downloaded, total: self.progress.emit(
                    downloaded, total
                ),
            )
            self.completed.emit(save_path)
        except Exception as error:
            self.failed.emit(str(error))

class DouyinGUIApp(QMainWindow):
    """Main GUI application for Douyin video tools."""

    APP_VERSION = "3.0.0"
    WINDOW_TITLE = "抖音全功能工具"
    WINDOW_WIDTH = 1200
    WINDOW_HEIGHT = 800
    WINDOW_X = 100
    WINDOW_Y = 100

    def __init__(self) -> None:
        super().__init__()
        self.config = Config()
        self.crawler = DouyinAPICrawler()
        self.parser = VideoParser(
            cookie=self.config.get("TokenManager.douyin.headers.Cookie", "")
        )
        self.current_thread: WorkerThread | None = None
        self.current_sec_user_id: str | None = None
        self._thumbnail_manager: QNetworkAccessManager | None = None
        self.all_selected = False
        self.batch_download_worker: BatchDownloadWorker | None = None
        self.quality_download_workers: list[QualityDownloadWorker] = []
        self._video_sort_orders: dict[int, Qt.SortOrder] = {}
        self._quality_buttons: dict[tuple[str, str], list[QPushButton]] = {}

        # Pagination state
        self.current_page = 1
        self.total_pages = 1
        self.has_more = False
        self.current_cursor = 0
        self.page_size = DEFAULT_PAGE_SIZE
        self.cursor_history: list[int] = []

        self.init_ui()

    def init_ui(self) -> None:
        """Initialize the user interface."""
        self.setWindowTitle(f"{self.WINDOW_TITLE} v{self.APP_VERSION}")
        self.setGeometry(
            self.WINDOW_X, self.WINDOW_Y, self.WINDOW_WIDTH, self.WINDOW_HEIGHT
        )

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)

        self.tabs = QTabWidget()
        main_layout.addWidget(self.tabs)

        self.tabs.addTab(self.create_video_tab(), "视频下载")
        self.tabs.addTab(self.create_user_tab(), "用户解析")
        self.tabs.addTab(self.create_live_tab(), "直播解析")
        self.tabs.addTab(self.create_comment_tab(), "评论查看")
        self.tabs.addTab(self.create_hot_tab(), "抖音热榜")
        self.tabs.addTab(self.create_settings_tab(), "设置")
        
    def create_video_tab(self) -> QWidget:
        """Create the video download tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)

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

        self.video_table = QTableWidget()
        self.video_table.setColumnCount(16)
        self.video_table.setHorizontalHeaderLabels(
            [
                "选择", "缩略图", "视频ID", "描述", "作者", "发布时间", "时长/图片", "点赞", "评论", "分享", "状态",
                "码率 1", "码率 2", "码率 3", "码率 4", "码率 5",
            ]
        )
        self.video_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.video_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.video_table.horizontalHeader().setSectionResizeMode(
            VideoTableColumns.THUMBNAIL, QHeaderView.Fixed
        )
        self.video_table.setColumnWidth(VideoTableColumns.THUMBNAIL, THUMBNAIL_WIDTH)
        for column in range(11, 11 + MAX_QUALITY_DOWNLOAD_OPTIONS):
            self.video_table.horizontalHeader().setSectionResizeMode(
                column, QHeaderView.ResizeToContents
            )
        self.video_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.video_table.verticalHeader().setDefaultSectionSize(80)
        self.video_table.setIconSize(QSize(THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT))
        self.video_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.video_table.horizontalHeader().setSectionsClickable(True)
        self.video_table.horizontalHeader().sectionClicked.connect(self.on_header_clicked)
        layout.addWidget(self.video_table, stretch=1)

        bottom_layout = QHBoxLayout()
        bottom_layout.addWidget(QLabel("下载分辨率:"))
        self.quality_combo = QComboBox()
        self.quality_combo.setMinimumWidth(180)
        self.quality_combo.addItem("自动（每个视频最高可用）", None)
        bottom_layout.addWidget(self.quality_combo)
        self.quality_info = QLabel("")
        bottom_layout.addWidget(self.quality_info)
        bottom_layout.addStretch()

        self.download_progress = QProgressBar()
        self.download_progress.setMaximumWidth(200)
        self.download_progress.setVisible(False)
        bottom_layout.addWidget(self.download_progress)

        self.file_download_progress = QProgressBar()
        self.file_download_progress.setMaximumWidth(180)
        self.file_download_progress.setVisible(False)
        bottom_layout.addWidget(self.file_download_progress)

        self.download_size_label = QLabel("")
        self.download_size_label.setVisible(False)
        bottom_layout.addWidget(self.download_size_label)

        download_selected_btn = QPushButton("下载选中")
        download_selected_btn.setMinimumWidth(100)
        download_selected_btn.clicked.connect(self.download_selected_videos)
        bottom_layout.addWidget(download_selected_btn)
        layout.addLayout(bottom_layout)

        return widget
    
    def create_user_tab(self) -> QWidget:
        """Create the user profile tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)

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

        group2 = QGroupBox("用户内容")
        layout2 = QVBoxLayout()
        layout2.setContentsMargins(8, 8, 8, 8)
        layout2.setSpacing(5)

        content_type_layout = QHBoxLayout()
        content_type_layout.setSpacing(5)
        content_type_layout.addWidget(QLabel("内容类型:"), 0)
        self.content_type_combo = QComboBox()
        self.content_type_combo.setMaximumWidth(100)
        self.content_type_combo.addItems([CONTENT_TYPE_POST, CONTENT_TYPE_LIKE, CONTENT_TYPE_FAVORITE])
        content_type_layout.addWidget(self.content_type_combo, 0)

        fetch_content_btn = QPushButton("获取")
        fetch_content_btn.setMaximumWidth(60)
        fetch_content_btn.clicked.connect(self.fetch_user_content)
        content_type_layout.addWidget(fetch_content_btn, 0)
        content_type_layout.addStretch(1)

        layout2.addLayout(content_type_layout, 0)

        self.user_content_table = QTableWidget()
        self.user_content_table.setColumnCount(8)
        self.user_content_table.setHorizontalHeaderLabels(
            ["视频ID", "描述", "点赞", "评论", "分享", "发布时间", "类型", "操作"]
        )
        self.user_content_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.user_content_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for col in range(2, 8):
            self.user_content_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.user_content_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.user_content_table.verticalHeader().setDefaultSectionSize(50)
        layout2.addWidget(self.user_content_table, 1)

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

        return widget
    
    def create_live_tab(self) -> QWidget:
        """Create the live stream tab."""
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

    def create_comment_tab(self) -> QWidget:
        """Create the comments tab."""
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
        self.comment_count_spin.setValue(DEFAULT_COMMENT_COUNT)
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

    def create_hot_tab(self) -> QWidget:
        """Create the hot list tab."""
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

    def create_settings_tab(self) -> QWidget:
        """Create the settings tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)

        group = QGroupBox("配置管理")
        layout1 = QFormLayout()

        self.cookie_input = QTextEdit()
        self.cookie_input.setMaximumHeight(100)
        current_cookie = self.config.get("TokenManager.douyin.headers.Cookie", "")
        self.cookie_input.setPlainText(current_cookie)
        layout1.addRow("Cookie:", self.cookie_input)

        dir_layout = QHBoxLayout()
        self.download_dir_input = QLineEdit()
        self.download_dir_input.setText(self.config.get("settings.download_dir", "./downloads"))
        dir_layout.addWidget(self.download_dir_input)

        browse_btn = QPushButton("浏览")
        browse_btn.clicked.connect(self.browse_download_dir)
        dir_layout.addWidget(browse_btn)

        layout1.addRow("下载目录:", dir_layout)

        save_btn = QPushButton("保存配置")
        save_btn.clicked.connect(self.save_config)
        layout1.addWidget(save_btn)

        group.setLayout(layout1)
        layout.addWidget(group)

        layout.addStretch()

        return widget
    
    # ==================== Video Download Methods ====================

    def _cleanup_thread(self) -> None:
        """Disconnect and clean up the current worker thread."""
        if self.current_thread is not None and self.current_thread.isRunning():
            try:
                self.current_thread.result_ready.disconnect()
            except (TypeError, RuntimeError):
                pass
            try:
                self.current_thread.error.disconnect()
            except (TypeError, RuntimeError):
                pass
            self.current_thread.quit()
            self.current_thread.wait(3000)

    def _start_worker(self, worker: WorkerThread, on_result: Any, on_error: Any = None) -> None:
        """Safely start a worker thread, cleaning up any previous one."""
        self._cleanup_thread()
        self.current_thread = worker
        worker.result_ready.connect(on_result)
        if on_error is None:
            on_error = self.on_error
        worker.error.connect(on_error)
        worker.start()

    def parse_videos(self) -> None:
        """Parse video URLs and fetch video information."""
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

        aweme_ids = []
        for line in lines:
            aweme_id = AwemeIdFetcher.get_aweme_id(line)
            if aweme_id:
                aweme_ids.append(aweme_id)

        if not aweme_ids:
            self.status_label.setText("无法提取任何视频ID，请检查链接格式")
            return

        self._start_worker(
            WorkerThread(self.fetch_multiple_videos, aweme_ids),
            self.on_videos_fetched,
        )

    def fetch_multiple_videos(self, aweme_ids: list[str]) -> list[dict]:
        """Fetch multiple video data from Douyin API."""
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

    def on_videos_fetched(self, data_list: list[dict]) -> None:
        """Handle fetched video data and populate the table."""
        if not data_list:
            self.status_label.setText("解析失败，请检查链接或网络")
            return

        valid_data: list[tuple[dict, dict]] = []
        skipped_count = 0
        for data in data_list:
            if not isinstance(data, dict):
                skipped_count += 1
                continue
            aweme_detail = data.get("aweme_detail")
            aweme = aweme_detail if isinstance(aweme_detail, dict) else data
            if not isinstance(aweme, dict) or not aweme.get("aweme_id"):
                skipped_count += 1
                continue
            valid_data.append((data, aweme))

        if not valid_data:
            self.status_label.setText("未获取到有效视频数据，请检查链接、Cookie 或网络")
            return

        self.video_table.setSortingEnabled(False)
        self.video_table.setRowCount(len(valid_data))
        self._quality_buttons.clear()

        all_qualities: dict[str, int] = {}

        for i, (data, aweme) in enumerate(valid_data):

            aweme_id = aweme.get("aweme_id", "")
            desc = aweme.get("desc", "")[:DESCRIPTION_MAX_LENGTH]
            author = aweme.get("author", {}).get("nickname", "")
            create_time = aweme.get("create_time", 0)
            if create_time:
                publish_time = datetime.datetime.fromtimestamp(create_time).strftime("%Y-%m-%d %H:%M")
            else:
                publish_time = ""
            stats = aweme.get("statistics", {})
            digg_count = stats.get("digg_count", 0)
            comment_count = stats.get("comment_count", 0)
            share_count = stats.get("share_count", 0)

            video = aweme.get("video", {})
            duration_ms = video.get("duration", 0)
            if duration_ms:
                duration_sec = duration_ms / 1000
                duration_str = f"{int(duration_sec // 60)}:{int(duration_sec % 60):02d}"
            else:
                images = aweme.get("images", [])
                duration_str = f"{len(images)}张" if images else "-"

            # ``dynamic_cover`` matches the vertical cover shown by Douyin's
            # player.  The generic ``cover`` field can be a cropped preview.
            cover = video.get("dynamic_cover") or video.get("cover") or {}
            cover_list = cover.get("url_list", [])
            cover_url = cover_list[0] if cover_list else ""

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
            self.video_table.setItem(i, VideoTableColumns.SELECT, checkbox)

            if cover_url:
                thumb_item = QTableWidgetItem()
                thumb_item.setData(Qt.UserRole, cover_url)
                self.video_table.setItem(i, VideoTableColumns.THUMBNAIL, thumb_item)
                self.load_thumbnail(thumb_item, cover_url)
            else:
                self.video_table.setItem(i, VideoTableColumns.THUMBNAIL, QTableWidgetItem("-"))

            self.video_table.setItem(i, VideoTableColumns.VIDEO_ID, QTableWidgetItem(str(aweme_id)))
            self.video_table.setItem(i, VideoTableColumns.DESCRIPTION, QTableWidgetItem(desc))
            self.video_table.setItem(i, VideoTableColumns.AUTHOR, QTableWidgetItem(author))
            self.video_table.setItem(
                i,
                VideoTableColumns.PUBLISH_TIME,
                SortableTableWidgetItem(publish_time, create_time),
            )
            self.video_table.setItem(i, VideoTableColumns.DURATION, QTableWidgetItem(duration_str))
            self.video_table.setItem(
                i,
                VideoTableColumns.LIKES,
                SortableTableWidgetItem(str(digg_count), digg_count),
            )
            self.video_table.setItem(i, VideoTableColumns.COMMENTS, QTableWidgetItem(str(comment_count)))
            self.video_table.setItem(i, VideoTableColumns.SHARES, QTableWidgetItem(str(share_count)))
            self.video_table.setItem(i, VideoTableColumns.STATUS, QTableWidgetItem("待下载"))

            for option_index, quality in enumerate(self._top_distinct_qualities(qualities)):
                button = QPushButton(quality["quality_label"])
                button.setToolTip("下载此码率档位")
                button.setProperty("default_label", quality["quality_label"])
                self._quality_buttons.setdefault(
                    (str(aweme_id), quality.get("ratio", "")), []
                ).append(button)
                button.clicked.connect(
                    lambda checked=False, aid=str(aweme_id), q=quality, btn=button:
                    self.download_selected_quality(aid, q, btn)
                )
                self.video_table.setCellWidget(i, 11 + option_index, button)

        self.quality_combo.clear()
        # A global resolution can downgrade videos which do not offer that
        # resolution. Keep automatic selection as the default so every item
        # uses its own highest-quality source.
        self.quality_combo.addItem("自动（每个视频最高可用）", None)
        sorted_qualities = sorted(all_qualities.items(), key=lambda x: x[1], reverse=True)
        for ratio, bit_rate in sorted_qualities:
            size_mb = bit_rate / 8 / 1024 / 1024 if bit_rate else 0
            label = f"{ratio} ({bit_rate // 1000}Kbps, ~{size_mb:.1f}MB/min)" if bit_rate else ratio
            self.quality_combo.addItem(label, ratio)

        if sorted_qualities:
            best_ratio, best_bit_rate = sorted_qualities[0]
            size_mb = best_bit_rate / 8 / 1024 / 1024 if best_bit_rate else 0
            self.quality_info.setText(f"最高: {best_ratio} ({best_bit_rate // 1000}Kbps, ~{size_mb:.1f}MB/min)")

        self.video_table.setSortingEnabled(True)
        message = f"共解析到 {len(valid_data)} 个视频"
        if skipped_count:
            message += f"，已跳过 {skipped_count} 条无效数据"
        self.status_label.setText(message)
    
    def load_thumbnail(self, item: QTableWidgetItem, url: str) -> None:
        """Asynchronously load video thumbnail."""
        if self._thumbnail_manager is None:
            self._thumbnail_manager = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b"User-Agent", b"Mozilla/5.0")
        request.setRawHeader(b"Referer", b"https://www.douyin.com/")
        reply = self._thumbnail_manager.get(request)

        def on_finished() -> None:
            try:
                if reply.error() == QNetworkReply.NetworkError.NoError:
                    data = reply.readAll()
                    pixmap = QPixmap()
                    pixmap.loadFromData(data)
                    if not pixmap.isNull():
                        scaled = pixmap.scaled(
                            THUMBNAIL_WIDTH,
                            THUMBNAIL_HEIGHT,
                            Qt.KeepAspectRatio,
                            Qt.SmoothTransformation,
                        )
                        item.setIcon(QIcon(scaled))
                        item.setText("")
            except Exception as e:
                print(f"加载缩略图失败: {e}")
            reply.deleteLater()

        reply.finished.connect(on_finished)

    @staticmethod
    def _top_distinct_qualities(qualities: list[dict]) -> list[dict]:
        """Return at most five quality tiers, excluding CDN mirrors of one tier."""
        top_qualities: list[dict] = []
        seen_tiers: set[tuple[int, str]] = set()
        for quality in qualities:
            tier = (quality.get("bit_rate", 0), quality.get("ratio", ""))
            if tier in seen_tiers:
                continue
            seen_tiers.add(tier)
            top_qualities.append(quality)
            if len(top_qualities) == MAX_QUALITY_DOWNLOAD_OPTIONS:
                break
        return top_qualities

    def download_selected_quality(
        self, aweme_id: str, quality: dict, button: QPushButton
    ) -> None:
        """Download one quality button from the video table."""
        url = quality.get("url")
        if not url:
            QMessageBox.warning(self, "下载失败", "该码率没有可用下载地址")
            return

        save_dir = self.config.get("settings.download_dir", "./downloads")
        try:
            os.makedirs(save_dir, exist_ok=True)
        except OSError as error:
            QMessageBox.warning(self, "下载失败", f"无法创建下载目录: {error}")
            return

        bit_rate = quality.get("bit_rate", 0)
        filename = f"{aweme_id}_{bit_rate // 1000}Kbps.mp4"
        button.setEnabled(False)
        self.status_label.setText(f"正在下载 {aweme_id} 的 {quality['quality_label']}...")

        worker = QualityDownloadWorker(
            self.parser, url, quality.get("backup_urls", []), save_dir, filename
        )
        self.quality_download_workers.append(worker)
        worker.completed.connect(
            lambda save_path: self.on_selected_quality_download_finished(
                worker, button, aweme_id, quality.get("ratio", ""), save_path
            )
        )
        worker.failed.connect(
            lambda error: self.on_selected_quality_download_failed(
                worker, button, aweme_id, quality.get("ratio", ""), error
            )
        )
        worker.progress.connect(
            lambda downloaded, total: self.on_file_download_progress(
                aweme_id, quality.get("ratio", ""), downloaded, total
            )
        )
        self.file_download_progress.setVisible(True)
        self.download_size_label.setVisible(True)
        worker.start()

    def on_selected_quality_download_finished(
        self,
        worker: QualityDownloadWorker,
        button: QPushButton,
        aweme_id: str,
        ratio: str,
        save_path: str,
    ) -> None:
        """Restore the quality button after a successful direct download."""
        self._release_quality_download_worker(worker, button)
        self.file_download_progress.setVisible(False)
        self.download_size_label.setVisible(False)
        self.on_download_status_update(aweme_id, ratio, "成功")
        self.status_label.setText("下载完成")
        QMessageBox.information(self, "下载成功", f"视频已保存到:\n{save_path}")

    def on_selected_quality_download_failed(
        self,
        worker: QualityDownloadWorker,
        button: QPushButton,
        aweme_id: str,
        ratio: str,
        error: str,
    ) -> None:
        """Restore the quality button after a failed direct download."""
        self._release_quality_download_worker(worker, button)
        self.file_download_progress.setVisible(False)
        self.download_size_label.setVisible(False)
        self.on_download_status_update(aweme_id, ratio, "失败")
        self.status_label.setText("下载失败")
        QMessageBox.warning(self, "下载失败", f"错误: {error}")

    def _release_quality_download_worker(
        self, worker: QualityDownloadWorker, button: QPushButton
    ) -> None:
        button.setEnabled(True)
        if worker in self.quality_download_workers:
            self.quality_download_workers.remove(worker)
        worker.deleteLater()

    def download_selected_videos(self) -> None:
        """Download selected videos from the table."""
        selected_rows = []
        for row in range(self.video_table.rowCount()):
            item = self.video_table.item(row, VideoTableColumns.SELECT)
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
            aweme_id_item = self.video_table.item(row, VideoTableColumns.VIDEO_ID)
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

        self.batch_download_worker = BatchDownloadWorker(
            self.crawler, self.parser, aweme_ids, save_dir, selected_quality
        )
        self.batch_download_worker.progress.connect(self.on_batch_download_progress)
        self.batch_download_worker.finished_signal.connect(self.on_batch_download_finished)
        self.batch_download_worker.status_update.connect(self.on_download_status_update)
        self.batch_download_worker.file_progress.connect(self.on_file_download_progress)
        self.batch_download_worker.start()

    def on_download_status_update(self, aweme_id: str, ratio: str, status: str) -> None:
        """Update download status for a specific video."""
        for row in range(self.video_table.rowCount()):
            item = self.video_table.item(row, VideoTableColumns.VIDEO_ID)
            if item and item.text() == aweme_id:
                status_item = self.video_table.item(row, VideoTableColumns.STATUS)
                if status_item:
                    status_item.setText(status)
                    if status == "成功":
                        status_item.setForeground(STATUS_SUCCESS)
                    elif status == "失败":
                        status_item.setForeground(STATUS_FAILED)
                    elif status == "下载中...":
                        status_item.setForeground(STATUS_DOWNLOADING)
                break
        self._set_quality_button_status(aweme_id, ratio, status)

    def on_header_clicked(self, index: int) -> None:
        """Handle table header click for select/deselect all."""
        if index == VideoTableColumns.SELECT:
            self.all_selected = not self.all_selected
            state = Qt.Checked if self.all_selected else Qt.Unchecked
            for row in range(self.video_table.rowCount()):
                item = self.video_table.item(row, VideoTableColumns.SELECT)
                if item:
                    item.setCheckState(state)
            return

        sortable_columns = {
            VideoTableColumns.PUBLISH_TIME,
            VideoTableColumns.LIKES,
        }
        if index not in sortable_columns:
            return

        previous_order = self._video_sort_orders.get(index)
        order = (
            Qt.AscendingOrder
            if previous_order == Qt.DescendingOrder
            else Qt.DescendingOrder
        )
        self._video_sort_orders[index] = order
        self.video_table.sortItems(index, order)

    def on_batch_download_progress(self, current: int, total: int, message: str) -> None:
        """Update batch download progress."""
        self.download_progress.setValue(current)
        self.status_label.setText(message)

    @staticmethod
    def _format_file_size(size: int) -> str:
        """Format a byte count for display in the download controls."""
        if size < 1024:
            return f"{size} B"
        if size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        return f"{size / 1024 / 1024:.1f} MB"

    def on_file_download_progress(
        self, aweme_id: str, ratio: str, downloaded_size: int, total_size: int
    ) -> None:
        """Show byte progress for the file currently being downloaded."""
        self.file_download_progress.setVisible(True)
        self.download_size_label.setVisible(True)
        if total_size > 0:
            percent = min(int(downloaded_size * 100 / total_size), 100)
            size_text = (
                f"{self._format_file_size(downloaded_size)} / "
                f"{self._format_file_size(total_size)}"
            )
            self.file_download_progress.setRange(0, 100)
            self.file_download_progress.setValue(percent)
            self.download_size_label.setText(size_text)
            self.status_label.setText(f"正在下载 {aweme_id}：{percent}%")
            row_status = f"下载 {percent}% · {size_text}"
        else:
            self.file_download_progress.setRange(0, 0)
            size_text = f"已下载 {self._format_file_size(downloaded_size)}"
            self.download_size_label.setText(size_text)
            self.status_label.setText(f"正在下载 {aweme_id}")
            row_status = f"下载中 · {size_text}"

        self._set_quality_button_status(aweme_id, ratio, row_status)

        for row in range(self.video_table.rowCount()):
            id_item = self.video_table.item(row, VideoTableColumns.VIDEO_ID)
            if id_item and id_item.text() == aweme_id:
                status_item = self.video_table.item(row, VideoTableColumns.STATUS)
                if status_item:
                    status_item.setText(row_status)
                    status_item.setForeground(STATUS_DOWNLOADING)
                break

    def _set_quality_button_status(
        self, aweme_id: str, ratio: str, status: str
    ) -> None:
        """Display a task's state directly on its selected quality button."""
        buttons = self._quality_buttons.get((aweme_id, ratio))
        if not buttons and not ratio:
            buttons = next(
                (
                    quality_buttons
                    for (video_id, _), quality_buttons in self._quality_buttons.items()
                    if video_id == aweme_id
                ),
                [],
            )
        if not buttons:
            return
        button = buttons[0]
        label = button.property("default_label") or button.text().split("\n", 1)[0]
        button.setText(f"{label}\n{status}")

    def on_batch_download_finished(self, success: int, failed: int, save_dir: str) -> None:
        """Handle batch download completion."""
        self.download_progress.setVisible(False)
        self.file_download_progress.setVisible(False)
        self.download_size_label.setVisible(False)
        QMessageBox.information(
            self, "下载完成", f"成功: {success}\n失败: {failed}\n保存目录: {save_dir}"
        )
    
    # ==================== User Profile Methods ====================

    def fetch_user_profile(self) -> None:
        """Fetch user profile information."""
        display_text = self.user_profile_input.currentText()
        url_data = self.user_profile_input.currentData()
        url = url_data if url_data else display_text

        if not url.strip():
            QMessageBox.warning(self, "警告", "请输入用户链接")
            return

        self.save_user_history(url.strip())

        sec_user_id = SecUserIdFetcher.get_sec_user_id(url)
        if not sec_user_id:
            self.user_profile_info.setText("无法提取用户ID，请检查链接格式")
            return

        self.current_sec_user_id = sec_user_id

        self._start_worker(
            WorkerThread(self.crawler.fetch_user_profile, sec_user_id),
            self.on_profile_fetched,
        )

    def on_profile_fetched(self, data: dict) -> None:
        """Handle fetched user profile data."""
        user = data.get("user", {})
        nickname = user.get("nickname", "")
        uid = user.get("uid", "")
        unique_id = user.get("unique_id", "")
        signature = user.get("signature", "")
        follower_count = user.get("follower_count", 0)
        following_count = user.get("following_count", 0)
        aweme_count = user.get("aweme_count", 0)
        total_favorited = user.get("total_favorited", 0)

        info_text = (
            f"昵称: {nickname}\n"
            f"UID: {uid}\n"
            f"短ID: {unique_id}\n"
            f"签名: {signature}\n"
            f"粉丝: {follower_count}\n"
            f"关注: {following_count}\n"
            f"作品: {aweme_count}\n"
            f"获赞: {total_favorited}"
        )

        self.user_profile_info.setText(info_text)

        url = self.user_profile_input.currentText()
        self.save_user_history(url, nickname)

    def load_user_history(self) -> None:
        """Load user query history from config."""
        history = self.config.get("user_query_history", [])
        self.user_profile_input.clear()
        for item in history[:MAX_HISTORY_ITEMS]:
            if isinstance(item, dict):
                display_text = item.get("display", "")
                url = item.get("url", "")
            else:
                display_text = str(item)
                url = str(item)
            if display_text:
                self.user_profile_input.addItem(display_text, url)

    def save_user_history(self, url: str, nickname: str = "") -> None:
        """Save user query to history."""
        history = self.config.get("user_query_history", [])

        new_item = {
            "url": url,
            "nickname": nickname,
            "display": f"{nickname}|{url}" if nickname else url,
        }

        cleaned_history = []
        for item in history:
            if isinstance(item, dict):
                item_url = item.get("url", "")
            else:
                item_url = str(item)
            if item_url != url:
                cleaned_history.append(
                    item if isinstance(item, dict) else {"url": item, "nickname": "", "display": item}
                )

        cleaned_history.insert(0, new_item)
        cleaned_history = cleaned_history[:MAX_HISTORY_ITEMS]

        self.config.set("user_query_history", cleaned_history)
        self.load_user_history()

        display_text = f"{nickname}|{url}" if nickname else url
        self.user_profile_input.setCurrentText(display_text)

    def clear_user_history(self) -> None:
        """Clear user query history."""
        reply = QMessageBox.question(
            self, "确认", "确定要清除查询历史吗？", QMessageBox.Yes | QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            self.config.set("user_query_history", [])
            self.load_user_history()
            QMessageBox.information(self, "提示", "查询历史已清除")
    
    # ==================== User Content Methods ====================

    def fetch_user_content(self, cursor: int = 0, is_next: bool = True) -> None:
        """Fetch user content (posts, likes, or favorites)."""
        if not self.current_sec_user_id:
            QMessageBox.warning(self, "警告", "请先查询用户信息")
            return

        content_type = self.content_type_combo.currentText()
        self.user_content_table.setRowCount(0)

        if is_next and cursor > 0:
            self.cursor_history.append(cursor)

        if content_type == CONTENT_TYPE_POST:
            self._start_worker(
                WorkerThread(
                    self.crawler.fetch_user_post_videos, self.current_sec_user_id, cursor, self.page_size
                ),
                lambda data: self.on_user_content_fetched(data, cursor),
            )
        elif content_type == CONTENT_TYPE_LIKE:
            self._start_worker(
                WorkerThread(
                    self.crawler.fetch_user_like_videos, self.current_sec_user_id, cursor, self.page_size
                ),
                lambda data: self.on_user_content_fetched(data, cursor),
            )
        else:
            QMessageBox.information(self, "提示", "收藏功能需要用户登录，暂不支持")

    def on_user_content_fetched(self, data: dict, cursor: int = 0) -> None:
        """Handle fetched user content data."""
        aweme_list = data.get("aweme_list", [])
        if not aweme_list:
            aweme_list = []

        has_more = data.get("has_more", 0)
        max_cursor = data.get("max_cursor", 0)

        self.user_content_table.setRowCount(len(aweme_list))

        for i, aweme in enumerate(aweme_list):
            aweme_id = aweme.get("aweme_id", "")
            desc = aweme.get("desc", "")[:USER_CONTENT_DESC_MAX_LENGTH]
            stats = aweme.get("statistics", {})
            digg_count = stats.get("digg_count", 0)
            comment_count = stats.get("comment_count", 0)
            share_count = stats.get("share_count", 0)

            create_time = aweme.get("create_time", 0)
            if create_time:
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

            self.user_content_table.setItem(i, UserContentColumns.VIDEO_ID, QTableWidgetItem(str(aweme_id)))
            self.user_content_table.setItem(i, UserContentColumns.DESCRIPTION, QTableWidgetItem(desc))
            self.user_content_table.setItem(i, UserContentColumns.LIKES, QTableWidgetItem(str(digg_count)))
            self.user_content_table.setItem(i, UserContentColumns.COMMENTS, QTableWidgetItem(str(comment_count)))
            self.user_content_table.setItem(i, UserContentColumns.SHARES, QTableWidgetItem(str(share_count)))
            self.user_content_table.setItem(i, UserContentColumns.PUBLISH_TIME, QTableWidgetItem(time_str))
            self.user_content_table.setItem(i, UserContentColumns.CONTENT_TYPE, QTableWidgetItem(content_type))

            download_btn = QPushButton("下载")
            download_btn.setMaximumWidth(50)
            download_btn.clicked.connect(lambda checked, aid=aweme_id: self.download_single_video(aid))
            self.user_content_table.setCellWidget(i, UserContentColumns.ACTIONS, download_btn)

        self.has_more = has_more == 1
        self.current_cursor = max_cursor

        self.page_label.setText(f"第 {self.current_page} 页")
        self.content_count_label.setText(f"共 {len(aweme_list)} 条")
        self.prev_page_btn.setEnabled(self.current_page > 1)
        self.next_page_btn.setEnabled(self.has_more)

    def prev_page(self) -> None:
        """Go to previous page."""
        if self.current_page > 1 and len(self.cursor_history) > 0:
            self.cursor_history.pop()
            if len(self.cursor_history) > 0:
                prev_cursor = self.cursor_history[-1]
            else:
                prev_cursor = 0
            self.current_page -= 1
            self.fetch_user_content(prev_cursor, is_next=False)

    def next_page(self) -> None:
        """Go to next page."""
        if self.has_more:
            self.current_page += 1
            self.fetch_user_content(self.current_cursor, is_next=True)

    def on_page_size_changed(self, text: str) -> None:
        """Handle page size change."""
        try:
            self.page_size = int(text)
            self.current_page = 1
            self.current_cursor = 0
            self.cursor_history = []
            if self.current_sec_user_id:
                self.fetch_user_content(0, is_next=False)
        except ValueError:
            pass
    
    # ==================== Download and Utility Methods ====================

    def download_single_video(self, aweme_id: str) -> None:
        """Download a single video by aweme_id."""
        save_dir = self.config.get("settings.download_dir", "./downloads")
        if not os.path.exists(save_dir):
            os.makedirs(save_dir)

        self.status_label.setText(f"正在下载视频 {aweme_id}...")

        self._start_worker(
            WorkerThread(self.crawler.fetch_one_video, aweme_id),
            lambda data: self.on_video_fetched_for_download(data, save_dir),
        )

    def on_video_fetched_for_download(self, data: dict, save_dir: str) -> None:
        """Handle video data for single video download."""
        aweme = data.get("aweme_detail", data)
        aweme_id = aweme.get("aweme_id", "")
        desc = aweme.get("desc", "")[:DESCRIPTION_MAX_LENGTH]

        content_type = VideoParser.get_content_type(data)

        if content_type == "video":
            qualities = VideoParser.extract_video_qualities(data)
            if qualities:
                url = qualities[0]["url"]
                filename = f"{aweme_id}_{desc}.mp4" if desc else f"{aweme_id}.mp4"
                try:
                    self.parser.download_video(
                        url,
                        save_dir,
                        filename,
                        backup_urls=qualities[0].get("backup_urls", []),
                    )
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
                    self.parser.download_images(
                        image_data["image_urls"], img_dir, image_data.get("is_live", False)
                    )
                    QMessageBox.information(self, "下载成功", f"图集已保存到:\n{img_dir}")
                    self.status_label.setText("下载完成")
                except Exception as e:
                    QMessageBox.warning(self, "下载失败", f"错误: {str(e)}")
                    self.status_label.setText("下载失败")
            else:
                QMessageBox.warning(self, "下载失败", "无法获取图集下载地址")

    def fetch_live_info(self) -> None:
        """Fetch live stream information."""
        url = self.live_url_input.text()
        if not url.strip():
            QMessageBox.warning(self, "警告", "请输入直播间链接")
            return

        self._start_worker(
            WorkerThread(self.crawler.fetch_live_info, url),
            self.on_live_info_fetched,
        )

    def on_live_info_fetched(self, data: dict) -> None:
        """Handle fetched live stream information."""
        self.live_info.setText(json.dumps(data, ensure_ascii=False, indent=2))

    def fetch_comments(self) -> None:
        """Fetch video comments."""
        url = self.comment_video_input.text()
        if not url.strip():
            QMessageBox.warning(self, "警告", "请输入视频链接")
            return

        count = self.comment_count_spin.value()

        from core.algorithm import AwemeIdFetcher
        aweme_id = AwemeIdFetcher.get_aweme_id(url)
        if not aweme_id:
            QMessageBox.warning(self, "警告", "无法提取视频ID")
            return

        self._start_worker(
            WorkerThread(self.crawler.fetch_video_comments, aweme_id, count),
            self.on_comments_fetched,
        )

    def on_comments_fetched(self, data: dict) -> None:
        """Handle fetched comments data."""
        comments = data.get("comments", [])
        self.comments_table.setRowCount(len(comments))

        for i, comment in enumerate(comments):
            user = comment.get("user", {})
            nickname = user.get("nickname", "")
            text = comment.get("text", "")
            digg_count = comment.get("digg_count", 0)
            create_time = comment.get("create_time", 0)
            if create_time:
                time_str = time.strftime("%Y-%m-%d %H:%M", time.localtime(create_time))
            else:
                time_str = ""

            self.comments_table.setItem(i, 0, QTableWidgetItem(nickname))
            self.comments_table.setItem(i, 1, QTableWidgetItem(text))
            self.comments_table.setItem(i, 2, QTableWidgetItem(str(digg_count)))
            self.comments_table.setItem(i, 3, QTableWidgetItem(time_str))

    def fetch_hot_list(self) -> None:
        """Fetch Douyin hot list."""
        self._start_worker(
            WorkerThread(self.crawler.fetch_hot_list),
            self.on_hot_list_fetched,
        )

    def on_hot_list_fetched(self, data: dict) -> None:
        """Handle fetched hot list data."""
        word_list = data.get("word_list", [])
        self.hot_table.setRowCount(len(word_list))

        for i, item in enumerate(word_list):
            rank = i + 1
            word = item.get("word", "")
            hot_value = item.get("hot_value", 0)
            sentence_id = item.get("sentence_id", "")

            self.hot_table.setItem(i, 0, QTableWidgetItem(str(rank)))
            self.hot_table.setItem(i, 1, QTableWidgetItem(word))
            self.hot_table.setItem(i, 2, QTableWidgetItem(str(hot_value)))

            link_btn = QPushButton("查看")
            link_btn.setMaximumWidth(50)
            if sentence_id:
                link_btn.clicked.connect(
                    lambda checked, sid=sentence_id: self.open_hot_link(sid)
                )
            self.hot_table.setCellWidget(i, 3, link_btn)

    def open_hot_link(self, sentence_id: str) -> None:
        """Open hot list item link in browser."""
        import webbrowser
        webbrowser.open(f"https://www.douyin.com/hot/{sentence_id}")

    def browse_download_dir(self) -> None:
        """Browse and select download directory."""
        dir_path = QFileDialog.getExistingDirectory(self, "选择下载目录")
        if dir_path:
            self.download_dir_input.setText(dir_path)

    def save_config(self) -> None:
        """Save configuration."""
        cookie = self.cookie_input.toPlainText().strip()
        download_dir = self.download_dir_input.text().strip()

        if not cookie:
            QMessageBox.warning(self, "警告", "Cookie不能为空")
            return

        if not download_dir:
            QMessageBox.warning(self, "警告", "下载目录不能为空")
            return

        self.config.set("TokenManager.douyin.headers.Cookie", cookie)
        self.config.set("settings.download_dir", download_dir)

        QMessageBox.information(self, "成功", "配置已保存")

    def on_error(self, error_msg: str) -> None:
        """Handle error messages."""
        QMessageBox.critical(self, "错误", f"操作失败:\n{error_msg}")
        self.status_label.setText(f"错误: {error_msg}")
