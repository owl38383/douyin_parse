"""Main GUI application for Douyin video tools."""

from __future__ import annotations

import asyncio
import datetime
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

from PySide6.QtCore import Qt, QThread, QTimer, Signal, QUrl, QSize
from PySide6.QtGui import QPixmap, QIcon
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.algorithm import AwemeIdFetcher, SecUserIdFetcher, WebCastIdFetcher
from core.config import Config
from core.crawler import (
    BugPkShortVideoCrawler,
    CxzjaShortVideoCrawler,
    CxzjaVideoAggregationCrawler,
    DouyinAPICrawler,
)
from core.media_download import AggregatedMediaDownloader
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


class AggregateTableColumns:
    SELECT = 0
    COVER = 1
    PLATFORM = 2
    MEDIA_ID = 3
    TITLE = 4
    AUTHOR = 5
    MEDIA_TYPE = 6
    STATUS = 7
    ACTION = 8


# Content type labels
CONTENT_TYPE_POST = "作品"
CONTENT_TYPE_LIKE = "喜欢"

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
DISPLAY_QUALITY_COLUMNS = 2
PARSE_CACHE_TTL_SECONDS = 300
THUMBNAIL_WIDTH = 120
THUMBNAIL_HEIGHT = 80
DOWNLOAD_QUALITY_OPTIONS = [
    ("原画（上传原片·体积最大）", "original"),
    ("最高画质（默认）", "highest"),
    ("1440p（2K）", "1440p"),
    ("1080p", "1080p"),
    ("720p", "720p"),
    ("540p", "540p"),
    ("480p", "480p"),
    ("360p", "360p"),
    ("最低画质（省流量）", "lowest"),
]


def build_video_filename(title: object, fallback_id: object, suffix: str = "") -> str:
    """Build a Windows-safe MP4 filename: download time + title + quality."""
    name = str(title or "").strip()
    name = re.sub(r'[<>:"/\\\\|?*\x00-\x1f]', "_", name).rstrip(". ")
    if not name:
        name = str(fallback_id or "video")
    if name.upper() in {
        "CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4", "COM5",
        "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2", "LPT3", "LPT4", "LPT5",
        "LPT6", "LPT7", "LPT8", "LPT9",
    }:
        name = f"_{name}"
    downloaded_at = datetime.datetime.now().strftime("%Y%m%d")
    return f"{downloaded_at}_{name[:120]}{suffix}.mp4"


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
    progress = Signal(int, int, str)
    item_ready = Signal(object)

    def __init__(self, func: Any, *args: Any, **kwargs: Any) -> None:
        super().__init__()
        self.func = func
        self.args = args
        self.kwargs = kwargs
        self.cancel_event = threading.Event()

    def request_stop(self) -> None:
        """Request cancellation between network operations."""
        self.cancel_event.set()

    def run(self) -> None:
        try:
            kwargs = dict(self.kwargs)
            if "progress_callback" in inspect.signature(self.func).parameters:
                kwargs.setdefault(
                    "progress_callback",
                    lambda current, total, message: self.progress.emit(
                        current, total, message
                    ),
                )
            if "item_callback" in inspect.signature(self.func).parameters:
                kwargs.setdefault("item_callback", self.item_ready.emit)
            if "cancel_event" in inspect.signature(self.func).parameters:
                kwargs.setdefault("cancel_event", self.cancel_event)
            result = self.func(*self.args, **kwargs)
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
        parser: VideoParser,
        download_tasks: list[dict],
        save_dir: str,
    ) -> None:
        super().__init__()
        self.parser = parser
        self.download_tasks = download_tasks
        self.save_dir = save_dir

    def run(self) -> None:
        downloaded = 0
        failed = 0
        total = len(self.download_tasks)

        for i, task in enumerate(self.download_tasks):
            aweme_id = str(task["aweme_id"])
            quality = task["quality"]
            try:
                self.progress.emit(i + 1, total, f"正在下载 {aweme_id}...")
                self.status_update.emit(aweme_id, quality.get("ratio", ""), "下载中...")
                self.parser.download_video(
                    quality["url"],
                    self.save_dir,
                    str(task["filename"]),
                    backup_urls=quality.get("backup_urls", []),
                    progress_callback=lambda downloaded_size, total_size: self.file_progress.emit(
                        aweme_id, quality.get("ratio", ""), downloaded_size, total_size
                    ),
                )
                self.status_update.emit(aweme_id, quality.get("ratio", ""), "成功")
                downloaded += 1
            except Exception as e:
                print(f"下载失败 {aweme_id}: {e}")
                self.status_update.emit(aweme_id, quality.get("ratio", ""), "失败")
                failed += 1

        self.finished_signal.emit(downloaded, failed, self.save_dir)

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


class AggregateDownloadWorker(QThread):
    """Download parsed aggregation results without blocking the GUI."""

    progress = Signal(int, int, str)
    file_progress = Signal(str, int, int)
    status_update = Signal(str, str)
    completed = Signal(int, int, str)

    def __init__(
        self, downloader: AggregatedMediaDownloader, tasks: list[dict], save_dir: str
    ) -> None:
        super().__init__()
        self.downloader = downloader
        self.tasks = tasks
        self.save_dir = save_dir

    def run(self) -> None:
        succeeded = 0
        failed = 0
        for index, task in enumerate(self.tasks, start=1):
            task_id = str(task["task_id"])
            self.status_update.emit(task_id, "下载中…")
            try:
                _, files, errors = self.downloader.download(
                    task["media"], self.save_dir,
                    lambda current, total, message: self.progress.emit(
                        index, len(self.tasks), f"{index}/{len(self.tasks)}：{message}"
                    ),
                    lambda stem, downloaded, total: self.file_progress.emit(
                        task_id, downloaded, total
                    ),
                )
                if not files:
                    raise RuntimeError("没有文件下载成功")
                if errors:
                    self.status_update.emit(task_id, f"部分成功（{len(errors)} 个失败）")
                    failed += 1
                else:
                    self.status_update.emit(task_id, "下载成功")
                    succeeded += 1
            except Exception as error:
                self.status_update.emit(task_id, f"下载失败：{error}")
                failed += 1
            self.progress.emit(index, len(self.tasks), f"已完成 {index}/{len(self.tasks)}")
        self.completed.emit(succeeded, failed, self.save_dir)


class LiveRecordingWorker(QThread):
    """Record a live stream with ffmpeg without blocking the interface."""

    completed = Signal(str)
    failed = Signal(str)
    converting = Signal()

    def __init__(
        self, stream_url: str, output_path: str, audio_only: bool = False
    ) -> None:
        super().__init__()
        self.stream_url = stream_url
        self.output_path = output_path
        self.audio_only = audio_only
        root, _ = os.path.splitext(output_path)
        self.recording_path = output_path if audio_only else f"{root}.recording.ts"
        self._process: subprocess.Popen[bytes] | None = None
        self._stop_requested = threading.Event()
        self._force_stop_timer: threading.Timer | None = None

    def stop(self) -> None:
        """Ask ffmpeg to finish the recording and write the output file."""
        self._stop_requested.set()
        process = self._process
        if process is not None and process.poll() is None:
            try:
                if process.stdin is not None:
                    process.stdin.write(b"q\n")
                    process.stdin.flush()
            except (OSError, ValueError):
                self._terminate_process()
                return

            self._force_stop_timer = threading.Timer(5.0, self._terminate_process)
            self._force_stop_timer.daemon = True
            self._force_stop_timer.start()

    def _terminate_process(self) -> None:
        """Terminate ffmpeg only when it did not honour the graceful stop."""
        process = self._process
        if process is not None and process.poll() is None:
            process.terminate()

    def run(self) -> None:
        try:
            import imageio_ffmpeg

            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.failed.emit("未找到内嵌录制引擎或系统 ffmpeg。请重新安装应用后重试。")
            return
        try:
            output_args = (
                ["-vn", "-c:a", "libmp3lame", "-b:a", "192k", self.output_path]
                if self.audio_only
                else ["-c", "copy", "-f", "mpegts", self.recording_path]
            )
            self._process = subprocess.Popen(
                [ffmpeg, "-y", "-i", self.stream_url, *output_args],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            )
            if self._stop_requested.is_set():
                self.stop()
            _, stderr = self._process.communicate()
            output_exists = (
                os.path.isfile(self.recording_path)
                and os.path.getsize(self.recording_path) > 0
            )
            recording_finished = self._process.returncode == 0 or (
                self._stop_requested.is_set() and output_exists
            )
            if recording_finished and output_exists:
                self.converting.emit()
            if recording_finished and output_exists and self._finalize_recording(ffmpeg):
                self.completed.emit(self.output_path)
                return
            if recording_finished and output_exists:
                self.failed.emit(
                    f"录制数据已保留在：{self.recording_path}，但无法转换为可播放的 MP4。"
                )
                return
            lines = stderr.decode("utf-8", errors="replace").strip().splitlines()
            self.failed.emit(lines[-1] if lines else "ffmpeg 录制失败")
        except OSError as error:
            self.failed.emit(f"无法启动 ffmpeg：{error}")
        finally:
            if self._force_stop_timer is not None:
                self._force_stop_timer.cancel()
            self._process = None

    def _finalize_recording(self, ffmpeg: str) -> bool:
        """Convert the interruption-safe transport stream to a standard MP4."""
        if self.audio_only:
            return os.path.isfile(self.output_path) and os.path.getsize(self.output_path) > 0
        try:
            result = subprocess.run(
                [
                    ffmpeg, "-y", "-fflags", "+genpts+discardcorrupt", "-i",
                    self.recording_path, "-c:v", "libx264", "-preset", "veryfast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                    "-movflags", "+faststart", self.output_path,
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except OSError:
            return False
        return (
            result.returncode == 0
            and os.path.isfile(self.output_path)
            and os.path.getsize(self.output_path) > 0
        )

class DouyinGUIApp(QMainWindow):
    """Main GUI application for Douyin video tools."""

    APP_VERSION = "3.0.0"
    WINDOW_TITLE = "影速"
    WINDOW_WIDTH = 1200
    WINDOW_HEIGHT = 800
    WINDOW_X = 100
    WINDOW_Y = 100

    def __init__(self) -> None:
        super().__init__()
        self.config = Config()
        self.crawler = DouyinAPICrawler()
        self.short_video_crawler = BugPkShortVideoCrawler()
        self.short_video_fallback_crawler = CxzjaShortVideoCrawler(
            self.config.get("settings.cxzja_token", "")
        )
        self.aggregate_crawler = CxzjaVideoAggregationCrawler(
            self.config.get("settings.cxzja_token", "")
        )
        self.parser = VideoParser(
            cookie=self.config.get("TokenManager.douyin.headers.Cookie", "")
        )
        self.aggregate_downloader = AggregatedMediaDownloader(self.parser.user_agent)
        self.current_thread: WorkerThread | None = None
        self.current_sec_user_id: str | None = None
        self._thumbnail_manager: QNetworkAccessManager | None = None
        self._thumbnail_icons: dict[str, QIcon] = {}
        self._thumbnail_loading_urls: set[str] = set()
        self._profile_avatar_manager: QNetworkAccessManager | None = None
        self.all_selected = False
        self.batch_download_worker: BatchDownloadWorker | None = None
        self.quality_download_workers: list[QualityDownloadWorker] = []
        self.live_recording_workers: dict[str, LiveRecordingWorker] = {}
        self.live_recordings: dict[str, dict[str, Any]] = {}
        self.live_recording_groups: dict[str, QTreeWidgetItem] = {}
        self._updating_live_anchor_id: str | None = None
        self.current_live_anchor_id: str | None = None
        self._pending_recording_anchor_id: str | None = None
        self._close_after_recordings = False
        self.live_stream_url = ""
        self.live_stream_options: list[tuple[str, str]] = []
        self._video_sort_orders: dict[int, Qt.SortOrder] = {}
        self._quality_buttons: dict[tuple[str, str], list[QPushButton]] = {}
        self._video_titles: dict[str, str] = {}
        self._video_qualities: dict[str, list[dict]] = {}
        self._last_video_results: list[dict] = []
        self._parse_result_cache: dict[str, tuple[float, dict]] = {}
        self._parse_stop_requested = False
        self.aggregate_parse_worker: WorkerThread | None = None
        self.aggregate_download_worker: AggregateDownloadWorker | None = None
        self._aggregate_stop_requested = False
        self._aggregate_results: list[dict] = []
        self._aggregate_rate_lock = threading.Lock()
        self._aggregate_next_request_at = 0.0

        # Pagination state
        self.current_page = 1
        self.total_pages = 1
        self.has_more = False
        self.current_cursor = 0
        self.page_size = DEFAULT_PAGE_SIZE
        self.cursor_history: list[int] = []

        self.init_ui()
        self._recover_stale_live_recording_statuses()
        self.load_live_anchor_list()
        self.live_recording_timer = QTimer(self)
        self.live_recording_timer.timeout.connect(self.update_live_recording_durations)
        self.live_recording_timer.start(1000)

    def _recover_stale_live_recording_statuses(self) -> None:
        """Mark tasks left active by an unexpected previous app shutdown."""
        anchors = self.config.get("live_anchor_list", [])
        if not isinstance(anchors, list):
            return
        changed = False
        for anchor in anchors:
            if isinstance(anchor, dict) and anchor.get("recording_status") in (
                "录制中", "正在停止", "转换 MP4"
            ):
                anchor["recording_status"] = "上次录制中断"
                changed = True
        if changed:
            self.config.set("live_anchor_list", anchors)

    def init_ui(self) -> None:
        """Initialize the user interface."""
        self.setWindowTitle(f"{self.WINDOW_TITLE} v{self.APP_VERSION}")
        self.setGeometry(
            self.WINDOW_X, self.WINDOW_Y, self.WINDOW_WIDTH, self.WINDOW_HEIGHT
        )

        central_widget = QWidget()
        central_widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)

        self.tabs = QTabWidget()
        # Allow the window to shrink horizontally even when a tab contains a
        # wide table or profile card.  Tables will then use their own scroll
        # bars rather than locking the main window width.
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        main_layout.addWidget(self.tabs)

        self.tabs.addTab(self.create_video_tab(), "视频下载")
        self.tabs.addTab(self.create_aggregate_tab(), "多平台解析下载")
        self.tabs.addTab(self.create_user_tab(), "用户解析")
        self.tabs.addTab(self.create_live_tab(), "直播解析")
        self.tabs.addTab(self.create_comment_tab(), "评论查看")
        self.tabs.addTab(self.create_hot_tab(), "抖音热榜")
        self.tabs.addTab(self.create_settings_tab(), "设置")

    def closeEvent(self, event: Any) -> None:
        """Finish active recordings before allowing the application to exit."""
        active_recordings = [
            recording for recording in self.live_recordings.values()
            if recording["status"] in ("录制中", "正在停止", "转换 MP4")
        ]
        if not active_recordings:
            event.accept()
            return

        if not self._close_after_recordings:
            choice = QMessageBox.question(
                self,
                "仍有录制任务",
                "关闭软件会先停止正在录制的直播并转换为 MP4。"
                "转换完成前软件会保持打开。是否继续？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if choice != QMessageBox.Yes:
                event.ignore()
                return
            self._close_after_recordings = True
            self.live_record_status.setText("正在停止录制并转换 MP4，完成后自动退出…")
            for recording in active_recordings:
                if recording["status"] == "录制中":
                    recording["status"] = "正在停止"
                    recording["item"].setText(2, "正在停止")
                    self._set_saved_anchor_recording_status(
                        recording.get("saved_anchor_id"), "正在停止"
                    )
                    recording["worker"].stop()
        event.ignore()

    def _finish_close_after_recordings(self) -> None:
        """Close only after every recording worker has written its final state."""
        if self._close_after_recordings and not self.live_recording_workers:
            QTimer.singleShot(0, self.close)

    def create_aggregate_tab(self) -> QWidget:
        """Create the independent Cxzja multi-platform download page."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(5, 5, 5, 5)

        hint = QLabel("支持多个短视频平台的分享链接；每行输入一个链接，可批量解析和下载。")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        input_layout = QHBoxLayout()
        input_layout.addWidget(QLabel("链接:"))
        self.aggregate_url_input = QTextEdit()
        self.aggregate_url_input.setPlaceholderText(
            "输入抖音、小红书、快手、B站、YouTube、TikTok 等平台分享链接，每行一个…"
        )
        self.aggregate_url_input.setMaximumHeight(70)
        input_layout.addWidget(self.aggregate_url_input)
        self.aggregate_parse_btn = QPushButton("解析")
        self.aggregate_parse_btn.setMinimumWidth(90)
        self.aggregate_parse_btn.clicked.connect(self.parse_aggregate_media)
        input_layout.addWidget(self.aggregate_parse_btn)
        layout.addLayout(input_layout)

        self.aggregate_status_label = QLabel("等待输入…")
        layout.addWidget(self.aggregate_status_label)
        self.aggregate_progress = QProgressBar()
        self.aggregate_progress.setFormat("解析/下载进度：%v / %m")
        self.aggregate_progress.setVisible(False)
        layout.addWidget(self.aggregate_progress)
        self.aggregate_file_progress = QProgressBar()
        self.aggregate_file_progress.setFormat("当前文件下载进度：%p%")
        self.aggregate_file_progress.setVisible(False)
        layout.addWidget(self.aggregate_file_progress)

        self.aggregate_table = QTableWidget()
        self.aggregate_table.setColumnCount(9)
        self.aggregate_table.setHorizontalHeaderLabels([
            "选择", "封面", "平台", "作品 ID", "标题", "作者", "类型", "状态", "操作"
        ])
        header = self.aggregate_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(False)
        for column, width in {
            AggregateTableColumns.SELECT: 52, AggregateTableColumns.COVER: 120,
            AggregateTableColumns.PLATFORM: 86, AggregateTableColumns.MEDIA_ID: 150,
            AggregateTableColumns.TITLE: 270, AggregateTableColumns.AUTHOR: 120,
            AggregateTableColumns.MEDIA_TYPE: 66, AggregateTableColumns.STATUS: 180,
            AggregateTableColumns.ACTION: 90,
        }.items():
            self.aggregate_table.setColumnWidth(column, width)
        self.aggregate_table.verticalHeader().setDefaultSectionSize(THUMBNAIL_HEIGHT + 10)
        layout.addWidget(self.aggregate_table)

        bottom_layout = QHBoxLayout()
        self.aggregate_download_btn = QPushButton("下载已勾选")
        self.aggregate_download_btn.clicked.connect(self.download_selected_aggregate_media)
        bottom_layout.addWidget(self.aggregate_download_btn)
        bottom_layout.addStretch()
        layout.addLayout(bottom_layout)
        return widget

    def parse_aggregate_media(self) -> None:
        """Parse every entered share URL through the aggregation endpoint."""
        if self.aggregate_parse_worker and self.aggregate_parse_worker.isRunning():
            self._aggregate_stop_requested = True
            self.aggregate_parse_btn.setEnabled(False)
            self.aggregate_parse_btn.setText("正在停止…")
            self.aggregate_parse_worker.request_stop()
            self.aggregate_status_label.setText("正在停止解析，将保留已完成的结果…")
            return
        links = self._extract_share_links(self.aggregate_url_input.toPlainText())
        if not links:
            QMessageBox.warning(self, "警告", "未识别到有效分享链接")
            return
        self._aggregate_stop_requested = False
        self._aggregate_results = []
        self.aggregate_table.setRowCount(0)
        self.aggregate_progress.setRange(0, len(links))
        self.aggregate_progress.setValue(0)
        self.aggregate_progress.setVisible(True)
        self.aggregate_parse_btn.setText("停止解析")
        self.aggregate_status_label.setText(f"已提取 {len(links)} 个链接，准备解析…")
        requests_info = [{"input_index": index, "source_url": url} for index, url in enumerate(links, start=1)]
        worker = WorkerThread(self.fetch_multiple_aggregate_media, requests_info)
        self.aggregate_parse_worker = worker
        worker.progress.connect(self.on_aggregate_parse_progress)
        worker.item_ready.connect(self.on_aggregate_item_parsed)
        worker.result_ready.connect(self.on_aggregate_parse_finished)
        worker.error.connect(self.on_aggregate_parse_error)
        worker.start()

    @staticmethod
    def _extract_share_links(text: str) -> list[str]:
        """Extract ordered, unique HTTP(S) links from pasted share text."""
        candidates = re.findall(r"https?://[^\s<>\"']+", text, flags=re.IGNORECASE)
        links: list[str] = []
        seen: set[str] = set()
        for candidate in candidates:
            url = candidate.rstrip(".,;:!?，。；：！？)]}）】》\"")
            if url and url not in seen:
                seen.add(url)
                links.append(url)
        return links

    def fetch_multiple_aggregate_media(
        self, requests_info: list[dict], progress_callback: Any = None,
        item_callback: Any = None, cancel_event: threading.Event | None = None,
    ) -> list[dict]:
        results: list[dict] = []
        for current, request_info in enumerate(requests_info, start=1):
            if cancel_event is not None and cancel_event.is_set():
                break
            try:
                if not self._wait_for_aggregate_request_slot(cancel_event):
                    break
                media = asyncio.run(self.aggregate_crawler.fetch_media(str(request_info["source_url"])))
                result = {"request": request_info, "media": media}
            except Exception as error:
                result = {"request": request_info, "media": None, "error": str(error)}
            results.append(result)
            if item_callback:
                item_callback(result)
            if progress_callback:
                progress_callback(current, len(requests_info), f"已解析 {current}/{len(requests_info)}")
        return results

    def _wait_for_aggregate_request_slot(
        self, cancel_event: threading.Event | None,
    ) -> bool:
        """Keep request starts one second apart to stay within 60 per minute."""
        with self._aggregate_rate_lock:
            now = time.monotonic()
            scheduled_at = max(now, self._aggregate_next_request_at)
            self._aggregate_next_request_at = scheduled_at + 1.0
        wait_seconds = scheduled_at - now
        if wait_seconds <= 0:
            return True
        if cancel_event is not None:
            return not cancel_event.wait(wait_seconds)
        time.sleep(wait_seconds)
        return True

    def on_aggregate_parse_progress(self, current: int, total: int, message: str) -> None:
        self.aggregate_progress.setRange(0, max(total, 1))
        self.aggregate_progress.setValue(min(current, total))
        self.aggregate_status_label.setText(message)

    def on_aggregate_item_parsed(self, result: dict) -> None:
        self._aggregate_results.append(result)
        self.render_aggregate_results()

    def on_aggregate_parse_finished(self, results: list[dict]) -> None:
        self._aggregate_results = results
        self.aggregate_progress.setVisible(False)
        self.aggregate_parse_btn.setEnabled(True)
        self.aggregate_parse_btn.setText("解析")
        self.render_aggregate_results()
        self.aggregate_status_label.setText(
            f"{'已停止，' if self._aggregate_stop_requested else ''}共完成 {len(results)} 条解析"
        )

    def on_aggregate_parse_error(self, error: str) -> None:
        self.aggregate_progress.setVisible(False)
        self.aggregate_parse_btn.setEnabled(True)
        self.aggregate_parse_btn.setText("解析")
        self.aggregate_status_label.setText(f"解析失败：{error}")

    def render_aggregate_results(self) -> None:
        self.aggregate_table.setRowCount(len(self._aggregate_results))
        for row, result in enumerate(self._aggregate_results):
            request_info = result["request"]
            media = result.get("media")
            if isinstance(media, dict):
                checkbox = QTableWidgetItem()
                checkbox.setCheckState(Qt.Unchecked)
                self.aggregate_table.setItem(row, AggregateTableColumns.SELECT, checkbox)
                cover_url = str(media.get("cover_url") or "")
                cover_item = QTableWidgetItem("-")
                if cover_url:
                    cover_item.setData(Qt.UserRole, cover_url)
                    self.load_thumbnail(cover_url)
                self.aggregate_table.setItem(row, AggregateTableColumns.COVER, cover_item)
                self.aggregate_table.setItem(row, AggregateTableColumns.PLATFORM, QTableWidgetItem(str(media["platform"])))
                id_item = QTableWidgetItem(str(media["media_id"] or "未提供"))
                id_item.setData(Qt.UserRole, row)
                id_item.setToolTip(f"输入第 {request_info['input_index']} 行\n原链接：{request_info['source_url']}")
                self.aggregate_table.setItem(row, AggregateTableColumns.MEDIA_ID, id_item)
                self.aggregate_table.setItem(row, AggregateTableColumns.TITLE, QTableWidgetItem(str(media["title"])))
                self.aggregate_table.setItem(row, AggregateTableColumns.AUTHOR, QTableWidgetItem(str(media["author"])))
                self.aggregate_table.setItem(row, AggregateTableColumns.MEDIA_TYPE, QTableWidgetItem(str(media["media_type"])))
                self.aggregate_table.setItem(row, AggregateTableColumns.STATUS, QTableWidgetItem("待下载"))
                self.aggregate_table.setCellWidget(row, AggregateTableColumns.ACTION, QPushButton("已解析"))
            else:
                self.aggregate_table.setItem(row, AggregateTableColumns.COVER, QTableWidgetItem("-"))
                self.aggregate_table.setItem(row, AggregateTableColumns.PLATFORM, QTableWidgetItem("-"))
                id_item = QTableWidgetItem(f"输入第 {request_info['input_index']} 行")
                id_item.setData(Qt.UserRole, row)
                self.aggregate_table.setItem(row, AggregateTableColumns.MEDIA_ID, id_item)
                self.aggregate_table.setItem(row, AggregateTableColumns.TITLE, QTableWidgetItem("解析失败"))
                self.aggregate_table.setItem(row, AggregateTableColumns.AUTHOR, QTableWidgetItem("-"))
                self.aggregate_table.setItem(row, AggregateTableColumns.MEDIA_TYPE, QTableWidgetItem("-"))
                status = QTableWidgetItem(str(result.get("error") or "未返回媒体数据"))
                status.setForeground(STATUS_FAILED)
                self.aggregate_table.setItem(row, AggregateTableColumns.STATUS, status)
                retry_button = QPushButton("重试解析")
                retry_button.clicked.connect(lambda checked=False, index=row: self.retry_aggregate_media(index))
                self.aggregate_table.setCellWidget(row, AggregateTableColumns.ACTION, retry_button)

    def retry_aggregate_media(self, row: int) -> None:
        request_info = self._aggregate_results[row]["request"]
        self.aggregate_status_label.setText(f"正在重试输入第 {request_info['input_index']} 行…")
        worker = WorkerThread(self.fetch_multiple_aggregate_media, [request_info])
        self.aggregate_parse_worker = worker
        worker.result_ready.connect(lambda results, index=row: self.on_aggregate_retry_finished(index, results))
        worker.error.connect(self.on_aggregate_parse_error)
        worker.start()

    def on_aggregate_retry_finished(self, row: int, results: list[dict]) -> None:
        self._aggregate_results[row] = results[0] if results else {
            "request": self._aggregate_results[row]["request"], "media": None, "error": "重试未返回数据"
        }
        self.render_aggregate_results()
        self.aggregate_status_label.setText("重试完成")

    def download_selected_aggregate_media(self) -> None:
        if self.aggregate_download_worker and self.aggregate_download_worker.isRunning():
            QMessageBox.information(self, "下载中", "已有多平台下载任务正在运行")
            return
        tasks: list[dict] = []
        for row, result in enumerate(self._aggregate_results):
            selection = self.aggregate_table.item(row, AggregateTableColumns.SELECT)
            media = result.get("media")
            if selection and selection.checkState() == Qt.Checked and isinstance(media, dict):
                tasks.append({"task_id": str(row), "media": media})
        if not tasks:
            QMessageBox.warning(self, "警告", "请先勾选至少一个解析成功的作品")
            return
        save_dir = str(self.config.get("settings.download_dir", "./downloads"))
        self.aggregate_progress.setRange(0, len(tasks))
        self.aggregate_progress.setValue(0)
        self.aggregate_progress.setVisible(True)
        self.aggregate_file_progress.setRange(0, 100)
        self.aggregate_file_progress.setValue(0)
        self.aggregate_file_progress.setVisible(True)
        self.aggregate_download_btn.setEnabled(False)
        worker = AggregateDownloadWorker(self.aggregate_downloader, tasks, save_dir)
        self.aggregate_download_worker = worker
        worker.progress.connect(self.on_aggregate_download_progress)
        worker.file_progress.connect(self.on_aggregate_file_progress)
        worker.status_update.connect(self.on_aggregate_download_status)
        worker.completed.connect(self.on_aggregate_download_finished)
        worker.start()

    def on_aggregate_download_progress(self, current: int, total: int, message: str) -> None:
        self.aggregate_progress.setRange(0, max(total, 1))
        self.aggregate_progress.setValue(current)
        self.aggregate_status_label.setText(message)

    def on_aggregate_download_status(self, task_id: str, status: str) -> None:
        row = int(task_id)
        item = self.aggregate_table.item(row, AggregateTableColumns.STATUS)
        if item:
            item.setText(status)
            item.setForeground(STATUS_SUCCESS if status == "下载成功" else STATUS_FAILED if "失败" in status else STATUS_DOWNLOADING)

    def on_aggregate_file_progress(self, task_id: str, downloaded: int, total: int) -> None:
        if total > 0:
            self.aggregate_file_progress.setRange(0, total)
            self.aggregate_file_progress.setValue(min(downloaded, total))
            self.aggregate_file_progress.setFormat(
                f"当前文件下载进度：{downloaded / 1024 / 1024:.1f} / "
                f"{total / 1024 / 1024:.1f} MB（%p%）"
            )
        else:
            self.aggregate_file_progress.setRange(0, 0)
            self.aggregate_file_progress.setFormat("当前文件下载中…")

    def on_aggregate_download_finished(self, succeeded: int, failed: int, save_dir: str) -> None:
        self.aggregate_progress.setVisible(False)
        self.aggregate_file_progress.setVisible(False)
        self.aggregate_download_btn.setEnabled(True)
        self.aggregate_status_label.setText(f"下载完成：{succeeded} 个成功，{failed} 个失败")
        self.aggregate_download_worker = None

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

        self.parse_btn = QPushButton("解析")
        self.parse_btn.setMinimumWidth(90)
        self.parse_btn.clicked.connect(self.parse_videos)
        input_layout.addWidget(self.parse_btn)
        layout.addLayout(input_layout)

        self.status_label = QLabel("等待输入...")
        layout.addWidget(self.status_label)

        self.parse_progress = QProgressBar()
        self.parse_progress.setTextVisible(True)
        self.parse_progress.setFormat("解析进度：%v / %m")
        self.parse_progress.setVisible(False)
        layout.addWidget(self.parse_progress)

        self.video_table = QTableWidget()
        self.video_table.setColumnCount(11 + DISPLAY_QUALITY_COLUMNS)
        self.video_table.setHorizontalHeaderLabels(
            [
                "选择", "缩略图", "视频ID", "描述", "作者", "发布时间", "时长/图片", "点赞", "评论", "分享", "状态",
                "原画", "最高画质",
            ]
        )
        header = self.video_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(False)
        column_widths = {
            VideoTableColumns.SELECT: 52,
            VideoTableColumns.THUMBNAIL: THUMBNAIL_WIDTH + 12,
            VideoTableColumns.VIDEO_ID: 150,
            VideoTableColumns.DESCRIPTION: 260,
            VideoTableColumns.AUTHOR: 110,
            VideoTableColumns.PUBLISH_TIME: 140,
            VideoTableColumns.DURATION: 76,
            VideoTableColumns.LIKES: 64,
            VideoTableColumns.COMMENTS: 64,
            VideoTableColumns.SHARES: 64,
            VideoTableColumns.STATUS: 76,
        }
        for column, width in column_widths.items():
            self.video_table.setColumnWidth(column, width)
        for column in range(11, 11 + DISPLAY_QUALITY_COLUMNS):
            self.video_table.setColumnWidth(column, 190)
        self.video_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.video_table.setWordWrap(False)
        self.video_table.setTextElideMode(Qt.ElideRight)
        self.video_table.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
        self.video_table.verticalHeader().setVisible(False)
        self.video_table.verticalHeader().setDefaultSectionSize(96)
        self.video_table.setIconSize(QSize(THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT))
        self.video_table.setSelectionBehavior(QTableWidget.SelectRows)
        # Windows 11 draws a blue focus marker in every cell of the active row.
        # Row selection and checkbox clicks still work without table keyboard focus.
        self.video_table.setFocusPolicy(Qt.NoFocus)
        self.video_table.horizontalHeader().setSectionsClickable(True)
        self.video_table.horizontalHeader().sectionClicked.connect(self.on_header_clicked)
        layout.addWidget(self.video_table, stretch=1)

        bottom_layout = QHBoxLayout()
        bottom_layout.addWidget(QLabel("视频保存画质:"))
        self.quality_combo = QComboBox()
        self.quality_combo.setMinimumWidth(235)
        self._populate_download_quality_options()
        self.quality_combo.currentIndexChanged.connect(self.on_download_quality_changed)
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

        profile_card = QWidget()
        profile_card.setObjectName("userProfileCard")
        profile_card.setMinimumWidth(0)
        profile_card.setStyleSheet(
            "#userProfileCard { background: #f8fafc; border: 1px solid #dbe3ee; "
            "border-radius: 8px; }"
        )
        profile_card_layout = QHBoxLayout(profile_card)
        profile_card_layout.setContentsMargins(12, 10, 12, 10)
        profile_card_layout.setSpacing(12)

        self.user_avatar_label = QLabel("头像")
        self.user_avatar_label.setFixedSize(72, 72)
        self.user_avatar_label.setAlignment(Qt.AlignCenter)
        self.user_avatar_label.setStyleSheet(
            "background: #e2e8f0; color: #64748b; border-radius: 36px;"
        )
        profile_card_layout.addWidget(self.user_avatar_label, 0, Qt.AlignTop)

        profile_detail_layout = QVBoxLayout()
        profile_detail_layout.setSpacing(3)
        title_layout = QHBoxLayout()
        self.user_nickname_label = QLabel("尚未查询用户")
        self.user_nickname_label.setStyleSheet("font-size: 16px; font-weight: 600; color: #1e293b;")
        title_layout.addWidget(self.user_nickname_label, 0)
        title_layout.addStretch(1)
        profile_detail_layout.addLayout(title_layout)

        self.user_id_label = QLabel("UID：-")
        self.user_short_id_label = QLabel("短 ID：-")
        self.user_signature_label = QLabel("签名：-")
        self.user_signature_label.setWordWrap(True)
        for label in (self.user_id_label, self.user_short_id_label, self.user_signature_label):
            label.setStyleSheet("color: #475569;")
            profile_detail_layout.addWidget(label)
        profile_card_layout.addLayout(profile_detail_layout, 1)

        stats_layout = QHBoxLayout()
        stats_layout.setSpacing(16)
        self.user_stat_labels: dict[str, QLabel] = {}
        for key, title in (("followers", "粉丝"), ("following", "关注"), ("awemes", "作品"), ("favorited", "获赞")):
            stat_layout = QVBoxLayout()
            value_label = QLabel("-")
            value_label.setAlignment(Qt.AlignCenter)
            value_label.setStyleSheet("font-size: 15px; font-weight: 600; color: #0f172a;")
            title_label = QLabel(title)
            title_label.setAlignment(Qt.AlignCenter)
            title_label.setStyleSheet("color: #64748b;")
            stat_layout.addWidget(value_label)
            stat_layout.addWidget(title_label)
            stats_layout.addLayout(stat_layout)
            self.user_stat_labels[key] = value_label
        profile_card_layout.addLayout(stats_layout, 0)
        profile_splitter = QSplitter(Qt.Horizontal)
        profile_splitter.setChildrenCollapsible(False)
        profile_splitter.addWidget(profile_card)
        profile_splitter.addWidget(QWidget())
        profile_splitter.setStretchFactor(0, 0)
        profile_splitter.setStretchFactor(1, 1)
        profile_splitter.setSizes([900, 1])
        layout1.addWidget(profile_splitter)

        group1.setLayout(layout1)
        group1.setMaximumHeight(175)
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
        self.content_type_combo.addItems([CONTENT_TYPE_POST, CONTENT_TYPE_LIKE])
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
        """Create the live-stream lookup and recording tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)

        group = QGroupBox("直播间")
        layout1 = QVBoxLayout()

        live_layout = QHBoxLayout()
        live_layout.addWidget(QLabel("直播间链接:"))
        self.live_url_input = QLineEdit()
        self.live_url_input.setPlaceholderText("输入直播间链接...")
        live_layout.addWidget(self.live_url_input)

        fetch_live_btn = QPushButton("查询")
        fetch_live_btn.clicked.connect(self.fetch_live_info)
        live_layout.addWidget(fetch_live_btn)

        self.add_live_anchor_btn = QPushButton("添加主播")
        self.add_live_anchor_btn.clicked.connect(self.add_live_anchor)
        live_layout.addWidget(self.add_live_anchor_btn)

        layout1.addLayout(live_layout)

        details = QGridLayout()
        details.setColumnStretch(1, 1)
        self.live_detail_labels: dict[str, QLabel] = {}
        fields = (("status", "直播状态"), ("title", "直播标题"), ("anchor", "主播"),
                  ("room_id", "直播间 ID"), ("viewers", "在线人数"))
        for row, (key, title) in enumerate(fields):
            details.addWidget(QLabel(f"{title}:"), row, 0)
            value = QLabel("-")
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            value.setWordWrap(True)
            details.addWidget(value, row, 1)
            self.live_detail_labels[key] = value
        layout1.addLayout(details)

        stream_layout = QHBoxLayout()
        stream_layout.addWidget(QLabel("录制清晰度:"))
        self.live_quality_combo = QComboBox()
        self.live_quality_combo.setMinimumWidth(130)
        self.live_quality_combo.currentIndexChanged.connect(self.on_live_quality_changed)
        stream_layout.addWidget(self.live_quality_combo)
        stream_layout.addStretch(1)
        layout1.addLayout(stream_layout)

        record_layout = QHBoxLayout()
        self.live_record_status = QLabel("未开始录制")
        record_layout.addWidget(self.live_record_status)
        record_layout.addStretch(1)
        self.start_live_record_btn = QPushButton("开始录制")
        self.start_live_record_btn.setEnabled(False)
        self.start_live_record_btn.clicked.connect(self.start_live_recording)
        self.live_record_mode_combo = QComboBox()
        self.live_record_mode_combo.addItems(["视频 MP4（含音频）", "仅音频 MP3"])
        record_layout.addWidget(self.live_record_mode_combo)
        record_layout.addWidget(self.start_live_record_btn)
        self.stop_live_record_btn = QPushButton("停止所选录制")
        self.stop_live_record_btn.setEnabled(False)
        self.stop_live_record_btn.clicked.connect(self.stop_live_recording)
        record_layout.addWidget(self.stop_live_record_btn)
        layout1.addLayout(record_layout)

        self.live_recordings_tree = QTreeWidget()
        self.live_recordings_tree.setColumnCount(7)
        self.live_recordings_tree.setHeaderLabels(
            ["主播 / 录制任务", "直播标题", "状态", "清晰度", "开始时间", "时长", "保存文件"]
        )
        self.live_recordings_tree.setRootIsDecorated(True)
        self.live_recordings_tree.setAlternatingRowColors(True)
        self.live_recordings_tree.setSelectionMode(QTreeWidget.SingleSelection)
        self.live_recordings_tree.itemSelectionChanged.connect(self.on_live_recording_selection_changed)
        header = self.live_recordings_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        for column in range(2, 7):
            header.setSectionResizeMode(column, QHeaderView.ResizeToContents)

        group.setLayout(layout1)
        # The live-room controls remain available to the recording workflow,
        # but are intentionally not displayed: the page is list-first.
        self.live_controls_group = group

        anchor_group = QGroupBox("主播列表（双击或“更新所选”可刷新最新直播数据）")
        anchor_layout = QHBoxLayout(anchor_group)
        self.live_anchor_list = QTableWidget()
        self.live_anchor_list.setColumnCount(10)
        self.live_anchor_list.setHorizontalHeaderLabels(
            ["主播", "直播状态", "直播标题", "直播间 ID", "在线人数", "可选清晰度", "录制状态", "录制时长", "最后更新", "操作"]
        )
        self.live_anchor_list.setEditTriggers(QTableWidget.NoEditTriggers)
        self.live_anchor_list.setSelectionBehavior(QTableWidget.SelectRows)
        self.live_anchor_list.setSelectionMode(QTableWidget.SingleSelection)
        self.live_anchor_list.setAlternatingRowColors(True)
        self.live_anchor_list.verticalHeader().setVisible(False)
        self.live_anchor_list.setMinimumHeight(180)
        self.live_anchor_list.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.live_anchor_list.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        for column in (0, 1, 3, 4, 6, 7, 8, 9):
            self.live_anchor_list.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeToContents)
        self.live_anchor_list.itemDoubleClicked.connect(self.open_live_anchor)
        self.live_anchor_list.itemSelectionChanged.connect(self.on_live_anchor_selection_changed)
        anchor_layout.addWidget(self.live_anchor_list, 1)
        anchor_actions = QVBoxLayout()
        anchor_actions.addWidget(self.add_live_anchor_btn)
        remove_anchor_btn = QPushButton("删除所选")
        remove_anchor_btn.clicked.connect(self.remove_live_anchor)
        anchor_actions.addWidget(remove_anchor_btn)
        update_anchor_btn = QPushButton("更新所选")
        update_anchor_btn.clicked.connect(self.update_selected_live_anchor)
        anchor_actions.addWidget(update_anchor_btn)
        anchor_actions.addStretch(1)
        anchor_layout.addLayout(anchor_actions)
        layout.addWidget(anchor_group, 1)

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

        self.ms_token_input = QLineEdit()
        self.ms_token_input.setPlaceholderText(
            "可选：从自己浏览器会话复制；留空时自动从 Cookie 读取"
        )
        self.ms_token_input.setText(
            self.config.get("TokenManager.douyin.msToken.value", "")
        )
        self.ms_token_input.setEchoMode(QLineEdit.Password)
        layout1.addRow("msToken:", self.ms_token_input)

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
            self.current_thread.request_stop()
            self.current_thread.wait(3000)

    def _start_worker(
        self,
        worker: WorkerThread,
        on_result: Any,
        on_error: Any = None,
        on_progress: Any = None,
        on_item_ready: Any = None,
    ) -> None:
        """Safely start a worker thread, cleaning up any previous one."""
        self._cleanup_thread()
        self.current_thread = worker
        worker.result_ready.connect(on_result)
        if on_error is None:
            on_error = self.on_error
        worker.error.connect(on_error)
        if on_progress is not None:
            worker.progress.connect(on_progress)
        if on_item_ready is not None:
            worker.item_ready.connect(on_item_ready)
        worker.start()

    def parse_videos(self) -> None:
        """Parse video URLs and fetch video information."""
        if self.current_thread is not None and self.current_thread.isRunning():
            self._parse_stop_requested = True
            self.parse_btn.setEnabled(False)
            self.parse_btn.setText("正在停止…")
            self.current_thread.request_stop()
            self.status_label.setText("正在停止解析，将保留已完成的结果…")
            return

        lines = self._extract_share_links(self.video_url_input.toPlainText())
        if not lines:
            QMessageBox.warning(self, "警告", "未识别到有效的视频链接")
            return

        self.video_table.setRowCount(0)
        self._last_video_results = []
        self._parse_stop_requested = False
        self.parse_btn.setText("停止解析")
        self.parse_progress.setRange(0, len(lines))
        self.parse_progress.setValue(0)
        self.parse_progress.setVisible(True)
        self.status_label.setText(f"已提取 {len(lines)} 个链接，准备解析...")

        video_requests: list[dict[str, object]] = []
        for input_index, line in enumerate(lines, start=1):
            video_requests.append({
                "input_index": input_index,
                "source_url": line,
            })

        if not video_requests:
            self.status_label.setText("无法提取任何视频ID，请检查链接格式")
            return

        self._start_worker(
            WorkerThread(self.fetch_multiple_videos, video_requests),
            self.on_videos_fetched,
            self.on_video_parse_error,
            self.on_video_parse_progress,
            self.on_video_item_parsed,
        )

    def fetch_multiple_videos(
        self,
        video_requests: list[dict[str, object]],
        progress_callback: Any = None,
        item_callback: Any = None,
        cancel_event: threading.Event | None = None,
    ) -> list[dict]:
        """Fetch multiple video data from Douyin API."""
        results = []

        def publish(result: dict) -> None:
            results.append(result)
            if item_callback:
                item_callback(result)

        total = len(video_requests)
        for current, request_info in enumerate(video_requests, start=1):
            if cancel_event is not None and cancel_event.is_set():
                break
            source_url = str(request_info["source_url"])
            input_index = request_info.get("input_index", current)
            cache_key = source_url.strip()
            cached = self._parse_result_cache.get(cache_key)
            if cached and time.time() - cached[0] < PARSE_CACHE_TTL_SECONDS:
                cached_result = {
                    "request": request_info,
                    "data": cached[1]["data"],
                    "source": "本地缓存",
                }
                publish(cached_result)
                if progress_callback:
                    progress_callback(current, total, f"第 {input_index} 条已使用缓存")
                continue
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    if progress_callback:
                        progress_callback(current - 1, total, f"第 {input_index} 条：主接口解析中")
                    data = loop.run_until_complete(
                        self.short_video_crawler.fetch_video(source_url)
                    )
                    if cancel_event is not None and cancel_event.is_set():
                        break
                    original_promoted = self._promote_verified_original(
                        loop, data, source_url,
                        lambda message: progress_callback(current - 1, total, f"第 {input_index} 条：{message}")
                        if progress_callback else None,
                    )
                    parsed_result = {"request": request_info, "data": data, "source": "BugPk"}
                    self._parse_result_cache[cache_key] = (time.time(), parsed_result)
                    publish(parsed_result)
                    if progress_callback:
                        stage = "已验证更大原画" if original_promoted else "主接口完成（最高可用）"
                        progress_callback(current, total, f"第 {input_index} 条：{stage}")
                except Exception as primary_error:
                    try:
                        if progress_callback:
                            progress_callback(current - 1, total, f"第 {input_index} 条：主接口失败，正在调用备用接口")
                        data = loop.run_until_complete(
                            self.short_video_fallback_crawler.fetch_video(source_url)
                        )
                        if cancel_event is not None and cancel_event.is_set():
                            break
                        original_promoted = self._promote_verified_original(
                            loop, data, source_url,
                            lambda message: progress_callback(current - 1, total, f"第 {input_index} 条：{message}")
                            if progress_callback else None,
                        )
                        parsed_result = {
                            "request": request_info, "data": data, "source": "残像备用接口"
                        }
                        self._parse_result_cache[cache_key] = (time.time(), parsed_result)
                        publish(parsed_result)
                        if progress_callback:
                            stage = "备用接口完成，已验证更大原画" if original_promoted else "备用接口完成（最高可用）"
                            progress_callback(current, total, f"第 {input_index} 条：{stage}")
                    except Exception as fallback_error:
                        error = f"主接口：{primary_error}；备用接口：{fallback_error}"
                        print(f"无水印解析失败 {source_url}: {error}")
                        publish({"request": request_info, "data": None, "error": error})
                        if progress_callback:
                            progress_callback(current, total, f"第 {input_index} 条：解析失败，可重试")
                finally:
                    loop.close()
            except Exception as e:
                print(f"无水印解析失败 {source_url}: {e}")
                publish({"request": request_info, "data": None, "error": str(e)})
        return results

    def _promote_verified_original(
        self,
        loop: asyncio.AbstractEventLoop,
        data: dict,
        source_url: str,
        stage_callback: Any = None,
    ) -> bool:
        """Add a verified official original candidate ahead of parsed qualities."""
        if not self.config.get("settings.try_original_quality", True):
            return False
        aweme = data.get("aweme_detail") if isinstance(data, dict) else None
        aweme_id = aweme.get("aweme_id") if isinstance(aweme, dict) else None
        video = aweme.get("video") if isinstance(aweme, dict) else None
        source_aweme_id = AwemeIdFetcher.get_aweme_id(source_url)
        probe_aweme_id = source_aweme_id or aweme_id
        if not isinstance(probe_aweme_id, str) or not probe_aweme_id or not isinstance(video, dict):
            return False
        try:
            if stage_callback:
                stage_callback("正在探测官方原画")
            probe_result = loop.run_until_complete(
                self.crawler.probe_larger_original(probe_aweme_id)
            )
        except Exception as error:
            print(f"原画探测未提升 {probe_aweme_id}: {error}")
            return False
        if not isinstance(probe_result, dict):
            return False
        original = probe_result.get("original")
        if not isinstance(original, dict):
            return False
        bit_rate = video.get("bit_rate")
        if not isinstance(bit_rate, list):
            bit_rate = []
            video["bit_rate"] = bit_rate
        bit_rate.append({
            "bit_rate": original["bit_rate"],
            "gear_name": "verified_original",
            "video_extra": '{"definition":"原画探测"}',
            "play_addr": {
                "url_list": [original["url"]],
                "width": original["width"],
                "height": original["height"],
            },
        })
        return True

    def on_video_parse_progress(self, current: int, total: int, message: str) -> None:
        """Show only whole-batch parser progress."""
        self.parse_progress.setRange(0, max(total, 1))
        self.parse_progress.setValue(min(current, total))
        self.status_label.setText(f"正在解析 {current}/{total} 个视频…")

    def on_video_parse_error(self, error: str) -> None:
        self.parse_progress.setVisible(False)
        self.parse_btn.setEnabled(True)
        self.parse_btn.setText("解析")
        self.on_error(error)

    def on_video_item_parsed(self, result: dict) -> None:
        """Render one parsed row immediately while the remaining links continue."""
        self._last_video_results.append(result)
        self.on_videos_fetched(self._last_video_results, complete=False)

    def on_videos_fetched(self, data_list: list[dict], complete: bool = True) -> None:
        """Handle fetched video data and populate the table."""
        if complete:
            self.parse_progress.setVisible(False)
            self.parse_btn.setEnabled(True)
            self.parse_btn.setText("解析")
        if not data_list:
            self.status_label.setText("解析失败，请检查链接或网络")
            return

        self._last_video_results = data_list
        valid_data: list[tuple[dict, dict, dict[str, object]]] = []
        failed_data: list[tuple[dict[str, object], str]] = []
        for result in data_list:
            if not isinstance(result, dict):
                continue
            data = result.get("data")
            request_info = result.get("request")
            if not isinstance(request_info, dict):
                continue
            if not isinstance(data, dict):
                failed_data.append((request_info, str(result.get("error") or "未返回视频数据")))
                continue
            aweme_detail = data.get("aweme_detail")
            aweme = aweme_detail if isinstance(aweme_detail, dict) else data
            if not isinstance(aweme, dict) or not aweme.get("aweme_id"):
                failed_data.append((request_info, "接口未返回有效视频信息"))
                continue
            valid_data.append((data, aweme, request_info))

        if not valid_data and not failed_data:
            self.status_label.setText("未获取到可显示的解析结果")
            return

        self.video_table.setSortingEnabled(False)
        self.video_table.setRowCount(len(valid_data) + len(failed_data))
        self._quality_buttons.clear()
        self._video_titles.clear()
        self._video_qualities.clear()

        all_qualities: dict[str, int] = {}

        for i, (data, aweme, request_info) in enumerate(valid_data):

            aweme_id = aweme.get("aweme_id", "")
            desc = aweme.get("desc", "")[:DESCRIPTION_MAX_LENGTH]
            self._video_titles[str(aweme_id)] = str(aweme.get("desc") or "")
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
            self._video_qualities[str(aweme_id)] = qualities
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
                self.load_thumbnail(cover_url)
            else:
                self.video_table.setItem(i, VideoTableColumns.THUMBNAIL, QTableWidgetItem("-"))

            input_index = request_info.get("input_index", "?")
            source_url = str(request_info.get("source_url") or "")
            video_id_item = QTableWidgetItem(f"#{input_index} · {aweme_id}")
            video_id_item.setData(Qt.UserRole, str(aweme_id))
            video_id_item.setToolTip(f"输入第 {input_index} 行\n原链接：{source_url}")
            self.video_table.setItem(i, VideoTableColumns.VIDEO_ID, video_id_item)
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

            original_quality = next(
                (quality for quality in qualities if quality.get("gear_name") == "verified_original"),
                None,
            )
            if original_quality:
                self._add_quality_button(
                    i, 11, str(aweme_id), original_quality,
                    self._quality_button_label(original_quality),
                    "已验证为更大的官方原画候选地址",
                )
            else:
                original_item = QTableWidgetItem("未验证原画")
                original_item.setToolTip("未发现比最高可用档更大的官方原画地址")
                self.video_table.setItem(i, 11, original_item)

            if qualities:
                highest_quality = next(
                    (quality for quality in qualities if quality.get("gear_name") != "verified_original"),
                    qualities[0],
                )
                self._add_quality_button(
                    i, 12, str(aweme_id), highest_quality,
                    self._quality_button_label(highest_quality),
                    "当前推荐的最高可用下载地址",
                )

        for failed_offset, (request_info, error_message) in enumerate(failed_data):
            row = len(valid_data) + failed_offset
            input_index = request_info.get("input_index", "?")
            source_url = str(request_info.get("source_url") or "")
            aweme_id = str(request_info.get("aweme_id") or "")

            self.video_table.setItem(row, VideoTableColumns.THUMBNAIL, QTableWidgetItem("-"))
            video_id_item = QTableWidgetItem(f"#{input_index} · {aweme_id or '未识别'}")
            video_id_item.setData(Qt.UserRole, aweme_id)
            video_id_item.setToolTip(f"输入第 {input_index} 行\n原链接：{source_url}")
            self.video_table.setItem(row, VideoTableColumns.VIDEO_ID, video_id_item)
            self.video_table.setItem(row, VideoTableColumns.DESCRIPTION, QTableWidgetItem("解析失败"))
            self.video_table.setItem(row, VideoTableColumns.AUTHOR, QTableWidgetItem("-"))
            self.video_table.setItem(row, VideoTableColumns.PUBLISH_TIME, QTableWidgetItem("-"))
            self.video_table.setItem(row, VideoTableColumns.DURATION, QTableWidgetItem("-"))
            self.video_table.setItem(row, VideoTableColumns.LIKES, QTableWidgetItem("-"))
            self.video_table.setItem(row, VideoTableColumns.COMMENTS, QTableWidgetItem("-"))
            self.video_table.setItem(row, VideoTableColumns.SHARES, QTableWidgetItem("-"))
            status_item = QTableWidgetItem("解析失败")
            status_item.setToolTip(error_message)
            self.video_table.setItem(row, VideoTableColumns.STATUS, status_item)
            retry_button = QPushButton("重试解析")
            retry_button.setToolTip(error_message)
            retry_button.clicked.connect(
                lambda checked=False, request=request_info: self.retry_video_request(request)
            )
            self.video_table.setCellWidget(row, 11, retry_button)

        sorted_qualities = sorted(all_qualities.items(), key=lambda x: x[1], reverse=True)
        if sorted_qualities:
            best_ratio, best_bit_rate = sorted_qualities[0]
            size_mb = best_bit_rate / 8 / 1024 / 1024 if best_bit_rate else 0
            self.quality_info.setText(
                f"当前最高: {best_ratio} ({best_bit_rate // 1000}Kbps, ~{size_mb:.1f}MB/min)"
            )

        self.video_table.setSortingEnabled(True)
        message = f"成功解析 {len(valid_data)} 个视频"
        if failed_data:
            failed_indexes = "、".join(str(item[0].get("input_index", "?")) for item in failed_data)
            message += f"，{len(failed_data)} 条失败可重试（输入第 {failed_indexes} 行）"
        if complete:
            if self._parse_stop_requested:
                self.status_label.setText(f"已停止解析，已展示 {len(data_list)} 条结果")
            else:
                self.status_label.setText(message)

    def retry_video_request(self, request_info: dict[str, object]) -> None:
        """Retry one failed input while preserving all other displayed rows."""
        input_index = request_info.get("input_index", "?")
        self.status_label.setText(f"正在重试输入第 {input_index} 行...")
        self._start_worker(
            WorkerThread(self.fetch_multiple_videos, [request_info]),
            lambda result: self.on_video_retry_fetched(request_info, result),
        )

    def on_video_retry_fetched(
        self, request_info: dict[str, object], retry_results: list[dict]
    ) -> None:
        """Replace the retried record and redraw the complete result list."""
        replacement = retry_results[0] if retry_results else {
            "request": request_info,
            "data": None,
            "error": "重试未返回视频数据",
        }
        input_index = request_info.get("input_index")
        for position, result in enumerate(self._last_video_results):
            saved_request = result.get("request") if isinstance(result, dict) else None
            if isinstance(saved_request, dict) and saved_request.get("input_index") == input_index:
                self._last_video_results[position] = replacement
                break
        else:
            self._last_video_results.append(replacement)
        self.on_videos_fetched(self._last_video_results)
    
    def load_thumbnail(self, url: str) -> None:
        """Load a cover onto the current table rows without retaining stale items."""
        cached_icon = self._thumbnail_icons.get(url)
        if cached_icon is not None:
            self._apply_thumbnail_icon(url, cached_icon)
            return
        if url in self._thumbnail_loading_urls:
            return
        if self._thumbnail_manager is None:
            self._thumbnail_manager = QNetworkAccessManager(self)
        self._thumbnail_loading_urls.add(url)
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
                        icon = QIcon(scaled)
                        self._thumbnail_icons[url] = icon
                        self._apply_thumbnail_icon(url, icon)
            except Exception as e:
                print(f"加载缩略图失败: {e}")
            finally:
                self._thumbnail_loading_urls.discard(url)
                reply.deleteLater()

        reply.finished.connect(on_finished)

    def _apply_thumbnail_icon(self, url: str, icon: QIcon) -> None:
        """Apply a cached cover to matching cells in either download table."""
        targets = [
            (self.video_table, VideoTableColumns.THUMBNAIL),
            (self.aggregate_table, AggregateTableColumns.COVER),
        ]
        for table, column in targets:
            for row in range(table.rowCount()):
                item = table.item(row, column)
                if item is not None and item.data(Qt.UserRole) == url:
                    item.setIcon(icon)
                    item.setText("")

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

    @staticmethod
    def _quality_button_label(quality: dict) -> str:
        """Return the compact label used inside an already named quality column."""
        resolution = str(quality.get("resolution") or quality.get("ratio") or "未知分辨率")
        try:
            bit_rate = int(quality.get("bit_rate") or 0)
        except (TypeError, ValueError):
            bit_rate = 0
        return f"{resolution} ({bit_rate // 1000}Kbps)" if bit_rate else resolution

    @staticmethod
    def _quality_filename_suffix(quality: dict) -> str:
        """Return the resolution and bitrate part of a downloaded video name."""
        resolution = str(quality.get("resolution") or quality.get("ratio") or "未知分辨率")
        try:
            bit_rate = int(quality.get("bit_rate") or 0)
        except (TypeError, ValueError):
            bit_rate = 0
        return f"_{resolution}_{bit_rate // 1000}Kbps" if bit_rate else f"_{resolution}"

    def _add_quality_button(
        self,
        row: int,
        column: int,
        aweme_id: str,
        quality: dict,
        label: str,
        tooltip: str,
    ) -> None:
        """Add one of the two compact quality actions shown in the video list."""
        button = QPushButton(label)
        button.setToolTip(tooltip)
        button.setProperty("default_label", label)
        self._quality_buttons.setdefault(
            (aweme_id, quality.get("ratio", "")), []
        ).append(button)
        button.clicked.connect(
            lambda checked=False, aid=aweme_id, q=quality, btn=button:
            self.download_selected_quality(aid, q, btn)
        )
        self.video_table.setCellWidget(row, column, button)

    def _populate_download_quality_options(self) -> None:
        """Populate and restore the persisted global download-quality setting."""
        configured = str(self.config.get("settings.download_quality", "highest"))
        self.quality_combo.clear()
        selected_index = 0
        for index, (label, value) in enumerate(DOWNLOAD_QUALITY_OPTIONS):
            self.quality_combo.addItem(label, value)
            if value == configured:
                selected_index = index
        self.quality_combo.setCurrentIndex(selected_index)

    def on_download_quality_changed(self) -> None:
        value = self.quality_combo.currentData()
        if isinstance(value, str):
            self.config.set("settings.download_quality", value)

    @staticmethod
    def _quality_short_edge(quality: dict) -> int:
        resolution = str(quality.get("resolution") or "")
        match = re.fullmatch(r"(\d+)×(\d+)", resolution)
        if match:
            return min(int(match.group(1)), int(match.group(2)))
        ratio_match = re.fullmatch(r"(\d{3,4})p", str(quality.get("ratio") or ""))
        return int(ratio_match.group(1)) if ratio_match else 0

    def _select_download_quality(self, qualities: list[dict], preference: str) -> dict:
        """Choose one already-parsed quality for a batch task without re-parsing."""
        if preference == "original":
            return next(
                (item for item in qualities if item.get("gear_name") == "verified_original"),
                qualities[0],
            )
        if preference == "highest":
            return next(
                (item for item in qualities if item.get("gear_name") != "verified_original"),
                qualities[0],
            )
        if preference == "lowest":
            return min(qualities, key=lambda item: int(item.get("bit_rate") or 0))

        match = re.fullmatch(r"(\d{3,4})p", preference)
        if not match:
            return qualities[0]
        target = int(match.group(1))
        return min(
            qualities,
            key=lambda item: (
                abs(self._quality_short_edge(item) - target),
                -int(item.get("bit_rate") or 0),
            ),
        )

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

        title = self._video_titles.get(str(aweme_id), "")
        filename = build_video_filename(
            title, aweme_id, self._quality_filename_suffix(quality)
        )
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

        selected_quality = str(self.quality_combo.currentData() or "highest")
        download_tasks: list[dict] = []
        for row in selected_rows:
            aweme_id_item = self.video_table.item(row, VideoTableColumns.VIDEO_ID)
            aweme_id = aweme_id_item.data(Qt.UserRole) if aweme_id_item else None
            if not isinstance(aweme_id, str) or not aweme_id:
                continue
            qualities = self._video_qualities.get(aweme_id) or []
            if not qualities:
                continue
            quality = self._select_download_quality(qualities, selected_quality)
            download_tasks.append({
                "aweme_id": aweme_id,
                "quality": quality,
                "filename": build_video_filename(
                    self._video_titles.get(aweme_id, ""),
                    aweme_id,
                    self._quality_filename_suffix(quality),
                ),
            })

        if not download_tasks:
            QMessageBox.warning(self, "警告", "所选视频没有可用下载地址，请先重试解析")
            return

        self.download_progress.setVisible(True)
        self.download_progress.setRange(0, len(download_tasks))
        self.download_progress.setValue(0)
        self.status_label.setText("开始下载...")

        self.batch_download_worker = BatchDownloadWorker(
            self.parser, download_tasks, save_dir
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
            if item and item.data(Qt.UserRole) == aweme_id:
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
            if id_item and id_item.data(Qt.UserRole) == aweme_id:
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
            self._clear_user_profile_card("无法提取用户 ID，请检查链接格式")
            return

        self.current_sec_user_id = sec_user_id

        self._start_worker(
            WorkerThread(self.crawler.fetch_user_profile, sec_user_id),
            self.on_profile_fetched,
        )

    def on_profile_fetched(self, data: dict) -> None:
        """Handle fetched user profile data."""
        if not isinstance(data, dict):
            self.current_sec_user_id = ""
            QMessageBox.warning(self, "查询失败", "用户信息接口返回的数据格式不正确")
            return

        status_code = data.get("status_code", 0)
        if status_code not in (0, "0", None):
            self.current_sec_user_id = ""
            status_msg = data.get("status_msg") or data.get("message") or "抖音接口拒绝了本次请求"
            self._clear_user_profile_card("用户信息查询失败")
            QMessageBox.warning(
                self,
                "查询失败",
                f"用户信息未获取成功（状态码：{status_code}）：{status_msg}",
            )
            self.status_label.setText("用户信息查询失败")
            return

        user = data.get("user", {})
        if not isinstance(user, dict) or not user:
            self._clear_user_profile_card("未获取到用户资料")
            self.current_sec_user_id = ""
            QMessageBox.warning(self, "查询失败", "用户信息接口未返回用户资料")
            self.status_label.setText("用户信息查询失败")
            return

        nickname = user.get("nickname", "")
        uid = user.get("uid", "")
        unique_id = user.get("unique_id", "")
        signature = user.get("signature", "")
        follower_count = user.get("follower_count", 0)
        following_count = user.get("following_count", 0)
        aweme_count = user.get("aweme_count", 0)
        total_favorited = user.get("total_favorited", 0)

        self.user_nickname_label.setText(nickname or "未命名用户")
        self.user_id_label.setText(f"UID：{uid or '-'}")
        self.user_short_id_label.setText(f"短 ID：{unique_id or '-'}")
        self.user_signature_label.setText(f"签名：{signature or '暂无签名'}")
        self.user_stat_labels["followers"].setText(str(follower_count))
        self.user_stat_labels["following"].setText(str(following_count))
        self.user_stat_labels["awemes"].setText(str(aweme_count))
        self.user_stat_labels["favorited"].setText(str(total_favorited))
        self._load_user_avatar(user)

        url = self.user_profile_input.currentText()
        self.save_user_history(url, nickname)

    def _clear_user_profile_card(self, message: str) -> None:
        """Show a clear state in the profile card when lookup cannot proceed."""
        self.user_avatar_label.setPixmap(QPixmap())
        self.user_avatar_label.setText("头像")
        self.user_avatar_label.setProperty("avatar_url", "")
        self.user_nickname_label.setText(message)
        self.user_id_label.setText("UID：-")
        self.user_short_id_label.setText("短 ID：-")
        self.user_signature_label.setText("签名：-")
        for label in self.user_stat_labels.values():
            label.setText("-")

    def _load_user_avatar(self, user: dict) -> None:
        """Load the user's avatar without blocking the interface."""
        avatar = user.get("avatar_larger") or user.get("avatar_medium") or user.get("avatar_thumb") or {}
        avatar_urls = avatar.get("url_list", []) if isinstance(avatar, dict) else []
        avatar_url = avatar_urls[0] if isinstance(avatar_urls, list) and avatar_urls else ""
        self.user_avatar_label.setPixmap(QPixmap())
        self.user_avatar_label.setText("头像")
        self.user_avatar_label.setProperty("avatar_url", avatar_url)
        if not avatar_url:
            return

        if self._profile_avatar_manager is None:
            self._profile_avatar_manager = QNetworkAccessManager(self)
        request = QNetworkRequest(QUrl(avatar_url))
        request.setRawHeader(b"User-Agent", b"Mozilla/5.0")
        request.setRawHeader(b"Referer", b"https://www.douyin.com/")
        reply = self._profile_avatar_manager.get(request)

        def on_finished() -> None:
            try:
                if reply.error() == QNetworkReply.NetworkError.NoError and self.user_avatar_label.property("avatar_url") == avatar_url:
                    pixmap = QPixmap()
                    pixmap.loadFromData(reply.readAll())
                    if not pixmap.isNull():
                        self.user_avatar_label.setPixmap(
                            pixmap.scaled(72, 72, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                        )
                        self.user_avatar_label.setText("")
            finally:
                reply.deleteLater()

        reply.finished.connect(on_finished)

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

    def on_user_content_fetched(self, data: dict, cursor: int = 0) -> None:
        """Handle fetched user content data."""
        if not isinstance(data, dict):
            QMessageBox.warning(self, "获取失败", "用户内容接口返回的数据格式不正确")
            return

        status_code = data.get("status_code", 0)
        if status_code not in (0, "0", None):
            status_msg = data.get("status_msg") or data.get("message") or "抖音接口拒绝了本次请求"
            QMessageBox.warning(
                self,
                "获取失败",
                f"用户内容未获取成功（状态码：{status_code}）：{status_msg}",
            )
            self.status_label.setText("用户内容获取失败")
            return

        aweme_list = data.get("aweme_list") or []
        if not isinstance(aweme_list, list):
            QMessageBox.warning(self, "获取失败", "用户内容接口未返回有效的视频列表")
            return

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
        desc = aweme.get("desc", "")

        content_type = VideoParser.get_content_type(data)

        if content_type == "video":
            qualities = VideoParser.extract_video_qualities(data)
            if qualities:
                url = qualities[0]["url"]
                filename = build_video_filename(
                    desc, aweme_id, self._quality_filename_suffix(qualities[0])
                )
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

        self._updating_live_anchor_id = None
        self.current_live_anchor_id = None
        self._fetch_live_info(url.strip())

    def _fetch_live_info(self, url: str) -> None:
        """Fetch one room and optionally associate the result with a saved anchor."""
        webcast_id = WebCastIdFetcher.get_webcast_id(url) or url
        self._start_worker(
            WorkerThread(self.crawler.fetch_live_info, webcast_id),
            self.on_live_info_fetched,
        )

    def load_live_anchor_list(self) -> None:
        """Render saved live anchors from the persistent configuration."""
        self.live_anchor_list.setRowCount(0)
        anchors = self.config.get("live_anchor_list", [])
        if not isinstance(anchors, list):
            return
        for anchor in anchors:
            if not isinstance(anchor, dict) or not anchor.get("url"):
                continue
            row = self.live_anchor_list.rowCount()
            self.live_anchor_list.insertRow(row)
            values = [
                str(anchor.get("name") or "未命名主播"),
                str(anchor.get("live_status") or "待更新"),
                str(anchor.get("title") or ""),
                str(anchor.get("room_id") or ""),
                str(anchor.get("viewers") or ""),
                "、".join(anchor.get("qualities", [])) if isinstance(anchor.get("qualities"), list) else "",
                str(anchor.get("recording_status") or "未录制"),
                str(anchor.get("recording_duration") or "00:00:00"),
                str(anchor.get("updated_at") or ""),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.UserRole, anchor)
                self.live_anchor_list.setItem(row, column, item)
            status = str(anchor.get("recording_status") or "未录制")
            action = QPushButton(
                "停止录制" if status == "录制中" else
                "处理中…" if status in ("正在停止", "转换 MP4") else
                "录制"
            )
            action.setEnabled(status not in ("正在停止", "转换 MP4"))
            anchor_id = str(anchor.get("webcast_id") or anchor.get("url"))
            action.clicked.connect(
                lambda _checked=False, key=anchor_id: self.handle_live_anchor_action(key)
            )
            self.live_anchor_list.setCellWidget(row, 9, action)

    def add_live_anchor(self) -> None:
        """Add a streamer through a link dialog instead of requiring page pasting."""
        source_url, accepted = QInputDialog.getText(
            self, "添加主播", "请输入主播直播间链接或直播间 ID："
        )
        source_url = source_url.strip()
        if not accepted or not source_url:
            return
        webcast_id = WebCastIdFetcher.get_webcast_id(source_url) or source_url
        anchor = {
            "name": "待更新主播",
            "room_id": "",
            "webcast_id": webcast_id,
            "url": source_url,
        }
        anchors = self.config.get("live_anchor_list", [])
        if not isinstance(anchors, list):
            anchors = []
        for saved in anchors:
            if isinstance(saved, dict) and saved.get("webcast_id") == webcast_id:
                QMessageBox.information(self, "已添加", "该主播已在主播列表中。")
                return
        anchors.append(anchor)
        self.config.set("live_anchor_list", anchors)
        self.load_live_anchor_list()
        self.live_anchor_list.selectRow(self.live_anchor_list.rowCount() - 1)
        self.update_selected_live_anchor()

    def remove_live_anchor(self) -> None:
        """Remove the selected anchor from the saved list."""
        item = self.live_anchor_list.item(self.live_anchor_list.currentRow(), 0)
        anchor = item.data(Qt.UserRole) if item is not None else None
        if not isinstance(anchor, dict):
            QMessageBox.information(self, "请选择主播", "请先在主播列表中选择要删除的主播。")
            return
        anchors = self.config.get("live_anchor_list", [])
        if not isinstance(anchors, list):
            return
        saved_id = anchor.get("webcast_id")
        anchors = [
            saved for saved in anchors
            if not isinstance(saved, dict) or saved.get("webcast_id") != saved_id
        ]
        self.config.set("live_anchor_list", anchors)
        self.load_live_anchor_list()

    def open_live_anchor(self, item: QTableWidgetItem) -> None:
        """Double-clicking an anchor refreshes its latest live-room data."""
        self.live_anchor_list.selectRow(item.row())
        self.update_selected_live_anchor()

    def update_selected_live_anchor(self) -> None:
        """Refresh the selected streamer's live status and available qualities."""
        item = self.live_anchor_list.item(self.live_anchor_list.currentRow(), 0)
        anchor = item.data(Qt.UserRole) if item is not None else None
        if not isinstance(anchor, dict) or not anchor.get("url"):
            QMessageBox.warning(self, "无法查询", "该主播记录缺少直播间链接，请删除后重新添加。")
            return
        self.live_url_input.setText(str(anchor["url"]))
        self._updating_live_anchor_id = str(anchor.get("webcast_id") or anchor["url"])
        self.current_live_anchor_id = self._updating_live_anchor_id
        self._fetch_live_info(str(anchor["url"]))

    def handle_live_anchor_action(self, anchor_id: str) -> None:
        """Start or stop recording directly from a row's action button."""
        anchors = self.config.get("live_anchor_list", [])
        anchor = next(
            (
                value for value in anchors
                if isinstance(value, dict) and value.get("webcast_id") == anchor_id
            ),
            None,
        ) if isinstance(anchors, list) else None
        if not isinstance(anchor, dict):
            QMessageBox.warning(self, "操作失败", "未找到该主播的保存信息，请刷新列表后重试。")
            return

        status = anchor.get("recording_status")
        if status == "录制中":
            self._select_live_anchor_row(anchor_id)
            self.stop_live_recording()
            return
        if status in ("正在停止", "转换 MP4"):
            QMessageBox.information(self, "正在处理", "该主播的录制正在停止或转换 MP4，请稍候。")
            return

        self._pending_recording_anchor_id = anchor_id
        self._updating_live_anchor_id = anchor_id
        self.current_live_anchor_id = anchor_id
        self.live_url_input.setText(str(anchor["url"]))
        self._fetch_live_info(str(anchor["url"]))

    def _select_live_anchor_row(self, anchor_id: str) -> None:
        """Select the matching table row so actions always target one anchor."""
        for row in range(self.live_anchor_list.rowCount()):
            item = self.live_anchor_list.item(row, 0)
            saved = item.data(Qt.UserRole) if item is not None else None
            if isinstance(saved, dict) and saved.get("webcast_id") == anchor_id:
                self.live_anchor_list.selectRow(row)
                return

    def _show_recording_options(self) -> bool:
        """Choose source quality and output type before starting a task."""
        if not self.live_stream_options:
            QMessageBox.warning(self, "无法录制", "该直播间没有可用的录制清晰度。")
            return False
        dialog = QDialog(self)
        dialog.setWindowTitle("录制设置")
        form = QFormLayout(dialog)
        quality_combo = QComboBox(dialog)
        for label, stream_url in self.live_stream_options:
            quality_combo.addItem(label, stream_url)
        mode_combo = QComboBox(dialog)
        mode_combo.addItems(["视频 MP4（含音频）", "仅音频 MP3"])
        form.addRow("清晰度：", quality_combo)
        form.addRow("保存类型：", mode_combo)
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=dialog
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.Accepted:
            return False
        self.live_quality_combo.setCurrentIndex(quality_combo.currentIndex())
        self.live_record_mode_combo.setCurrentIndex(mode_combo.currentIndex())
        return True

    def on_live_info_fetched(self, data: dict) -> None:
        """Handle fetched live stream information."""
        room = self._get_live_room(data)
        if room is None:
            self._clear_live_room("未获取到可展示的直播间信息")
            self._set_saved_anchor_live_status("未开播或无法获取")
            QMessageBox.warning(self, "查询失败", "直播间不存在、已下播，或接口未返回直播间信息。")
            return
        owner = room.get("owner") if isinstance(room.get("owner"), dict) else {}
        status = room.get("status")
        self.live_detail_labels["status"].setText("直播中" if status in (1, "1", True) else "未直播或状态未知")
        self.live_detail_labels["title"].setText(str(room.get("title") or room.get("room_title") or "未设置标题"))
        self.live_detail_labels["anchor"].setText(str(owner.get("nickname") or owner.get("display_id") or "未知"))
        self.live_detail_labels["room_id"].setText(str(room.get("id_str") or room.get("id") or room.get("room_id") or "-"))
        self.live_detail_labels["viewers"].setText(str(room.get("user_count_str") or room.get("user_count") or room.get("room_view_stats") or "-"))
        self.live_stream_options = self._get_live_stream_options(room)
        self.live_quality_combo.blockSignals(True)
        self.live_quality_combo.clear()
        for quality, stream_url in self.live_stream_options:
            self.live_quality_combo.addItem(quality, stream_url)
        self.live_quality_combo.blockSignals(False)
        self.on_live_quality_changed()
        self._save_live_anchor_refresh(
            name=self.live_detail_labels["anchor"].text(),
            room_id=self.live_detail_labels["room_id"].text(),
            live_status=self.live_detail_labels["status"].text(),
            title=self.live_detail_labels["title"].text(),
            viewers=self.live_detail_labels["viewers"].text(),
        )
        self.live_record_status.setText(
            "可创建新的录制任务" if self.live_stream_url else "未找到可录制的直播流"
        )
        self.status_label.setText("直播间信息查询完成")
        pending_anchor_id = self._pending_recording_anchor_id
        self._pending_recording_anchor_id = None
        if pending_anchor_id:
            self._select_live_anchor_row(pending_anchor_id)
            if self.live_stream_url and self._show_recording_options():
                self.start_live_recording()

    def _save_live_anchor_refresh(
        self, name: str, room_id: str, live_status: str, title: str, viewers: str
    ) -> None:
        """Persist the newest room data when the query came from the anchor list."""
        if not self._updating_live_anchor_id:
            return
        anchors = self.config.get("live_anchor_list", [])
        if not isinstance(anchors, list):
            return
        for anchor in anchors:
            if isinstance(anchor, dict) and anchor.get("webcast_id") == self._updating_live_anchor_id:
                anchor.update({
                    "name": name, "room_id": room_id, "live_status": live_status,
                    "title": title, "viewers": viewers,
                    "qualities": [label for label, _ in self.live_stream_options],
                    "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                })
                self.config.set("live_anchor_list", anchors)
                self.load_live_anchor_list()
                for index in range(self.live_anchor_list.rowCount()):
                    item = self.live_anchor_list.item(index, 0)
                    saved = item.data(Qt.UserRole)
                    if isinstance(saved, dict) and saved.get("webcast_id") == self._updating_live_anchor_id:
                        self.live_anchor_list.selectRow(index)
                        break
                break
        self._updating_live_anchor_id = None

    def _set_saved_anchor_live_status(self, status: str) -> None:
        """Record an offline/error result for an anchor-list refresh."""
        if not self._updating_live_anchor_id:
            return
        anchors = self.config.get("live_anchor_list", [])
        if isinstance(anchors, list):
            for anchor in anchors:
                if isinstance(anchor, dict) and anchor.get("webcast_id") == self._updating_live_anchor_id:
                    anchor["live_status"] = status
                    self.config.set("live_anchor_list", anchors)
                    self.load_live_anchor_list()
                    break
        self._updating_live_anchor_id = None

    @staticmethod
    def _get_live_room(data: dict) -> dict | None:
        """Find the room object despite variations in live API response nesting."""
        if not isinstance(data, dict):
            return None
        pending: list[object] = [data]
        while pending:
            value = pending.pop(0)
            if isinstance(value, dict):
                if isinstance(value.get("stream_url"), dict):
                    return value
                pending.extend(value.values())
            elif isinstance(value, list):
                pending.extend(value)
        return None

    @staticmethod
    def _get_live_stream_options(room: dict) -> list[tuple[str, str]]:
        """Return labelled HLS/FLV stream choices for the quality selector."""
        stream = room.get("stream_url")
        if not isinstance(stream, dict):
            return []
        options: list[tuple[str, str]] = []
        seen_urls: set[str] = set()

        def add_option(label: str, value: object) -> None:
            if isinstance(value, str) and value.startswith(("http://", "https://")) and value not in seen_urls:
                options.append((label, value))
                seen_urls.add(value)

        for protocol, direct_key, map_key in (
            ("HLS", "hls_pull_url", "hls_pull_url_map"),
            ("FLV", "flv_pull_url", "flv_pull_url_map"),
        ):
            add_option(f"{protocol} 默认", stream.get(direct_key))
            values = stream.get(map_key)
            if isinstance(values, dict):
                for quality, value in values.items():
                    add_option(f"{protocol} {quality}", value)
        return options

    def on_live_quality_changed(self) -> None:
        """Switch the current room to the selected recording quality."""
        stream_url = self.live_quality_combo.currentData()
        self.live_stream_url = stream_url if isinstance(stream_url, str) else ""
        self.start_live_record_btn.setEnabled(bool(self.live_stream_url))

    def _clear_live_room(self, message: str) -> None:
        for label in self.live_detail_labels.values():
            label.setText("-")
        self.live_detail_labels["status"].setText(message)
        self.live_stream_url = ""
        self.live_stream_options = []
        self.live_quality_combo.clear()
        self.start_live_record_btn.setEnabled(False)
        self.add_live_anchor_btn.setEnabled(False)
        self.live_record_status.setText("未开始录制")

    def start_live_recording(self) -> None:
        """Create one independent recording task for the selected live stream."""
        if not self.live_stream_url:
            QMessageBox.warning(self, "无法录制", "请先查询正在直播的直播间。")
            return
        save_dir = self.download_dir_input.text().strip()
        if not save_dir:
            QMessageBox.warning(self, "无法录制", "请先在“设置”中配置下载目录。")
            return
        os.makedirs(save_dir, exist_ok=True)
        room_id = self.live_detail_labels["room_id"].text()
        anchor = self.live_detail_labels["anchor"].text()
        title = self.live_detail_labels["title"].text()
        quality = self.live_quality_combo.currentText() or "默认"
        group_key = f"{anchor}\u0000{room_id}"
        if any(
            recording.get("anchor_key") == group_key
            and recording["status"] in ("录制中", "正在停止", "转换 MP4")
            for recording in self.live_recordings.values()
        ):
            QMessageBox.information(self, "正在录制", "该主播已有录制任务正在进行，请先停止后再开始。")
            return
        safe_room_id = re.sub(r"[^0-9A-Za-z_-]", "_", room_id) or "live"
        audio_only = self.live_record_mode_combo.currentIndex() == 1
        extension = ".mp3" if audio_only else ".mp4"
        filename = f"live_{safe_room_id}_{datetime.datetime.now():%Y%m%d_%H%M%S}{extension}"
        output_path = os.path.join(save_dir, filename)
        worker = LiveRecordingWorker(self.live_stream_url, output_path, audio_only)
        record_id = f"{room_id}_{time.time_ns()}"
        group = self.live_recording_groups.get(group_key)
        if group is None:
            group = QTreeWidgetItem([anchor, title, "录制 0 次", "", "", "", ""])
            group.setData(0, Qt.UserRole, group_key)
            self.live_recordings_tree.addTopLevelItem(group)
            self.live_recording_groups[group_key] = group
        started_at = datetime.datetime.now()
        item = QTreeWidgetItem([
            "录制任务", title, "录制中", quality,
            started_at.strftime("%Y-%m-%d %H:%M:%S"), "00:00:00", output_path,
        ])
        item.setData(0, Qt.UserRole, record_id)
        group.addChild(item)
        group.setExpanded(True)
        self.live_recordings[record_id] = {
            "worker": worker, "item": item, "group": group, "start_time": started_at,
            "status": "录制中", "output_path": output_path, "anchor_key": group_key,
            "saved_anchor_id": self.current_live_anchor_id, "duration": "00:00:00",
        }
        self._set_saved_anchor_recording_status(self.current_live_anchor_id, "录制中")
        self._set_live_anchor_duration(self.current_live_anchor_id, "00:00:00")
        self.live_recording_workers[record_id] = worker
        worker.converting.connect(lambda key=record_id: self.on_live_recording_converting(key))
        worker.completed.connect(lambda path, key=record_id: self.on_live_recording_completed(key, path))
        worker.failed.connect(lambda message, key=record_id: self.on_live_recording_failed(key, message))
        worker.start()
        self.live_recordings_tree.setCurrentItem(item)
        self._update_live_recording_group(group)
        self.live_record_status.setText(f"已开始任务：{anchor} / {filename}")
        self.status_label.setText("正在录制直播")

    def _set_saved_anchor_recording_status(
        self, anchor_id: str | None, status: str
    ) -> None:
        if not anchor_id:
            return
        anchors = self.config.get("live_anchor_list", [])
        if not isinstance(anchors, list):
            return
        for anchor in anchors:
            if isinstance(anchor, dict) and anchor.get("webcast_id") == anchor_id:
                anchor["recording_status"] = status
                self.config.set("live_anchor_list", anchors)
                self.load_live_anchor_list()
                for index in range(self.live_anchor_list.rowCount()):
                    item = self.live_anchor_list.item(index, 0)
                    saved = item.data(Qt.UserRole)
                    if isinstance(saved, dict) and saved.get("webcast_id") == anchor_id:
                        self.live_anchor_list.selectRow(index)
                        break
                return

    def _set_live_anchor_duration(
        self, anchor_id: str | None, duration: str, persist: bool = False
    ) -> None:
        """Update one anchor row's duration without rewriting config every second."""
        if not anchor_id:
            return
        for row in range(self.live_anchor_list.rowCount()):
            item = self.live_anchor_list.item(row, 0)
            saved = item.data(Qt.UserRole) if item is not None else None
            if isinstance(saved, dict) and saved.get("webcast_id") == anchor_id:
                duration_item = self.live_anchor_list.item(row, 7)
                if duration_item is not None:
                    duration_item.setText(duration)
                break
        if not persist:
            return
        anchors = self.config.get("live_anchor_list", [])
        if isinstance(anchors, list):
            for anchor in anchors:
                if isinstance(anchor, dict) and anchor.get("webcast_id") == anchor_id:
                    anchor["recording_duration"] = duration
                    self.config.set("live_anchor_list", anchors)
                    return

    def stop_live_recording(self) -> None:
        """Stop the active recording belonging to the selected anchor."""
        item = self.live_anchor_list.item(self.live_anchor_list.currentRow(), 0)
        anchor = item.data(Qt.UserRole) if item is not None else None
        anchor_id = anchor.get("webcast_id") if isinstance(anchor, dict) else None
        recording = next(
            (
                value for value in self.live_recordings.values()
                if value.get("saved_anchor_id") == anchor_id and value["status"] == "录制中"
            ),
            None,
        )
        if recording is None:
            QMessageBox.information(self, "没有进行中的录制", "所选主播当前没有正在录制的视频。")
            return
        recording["status"] = "正在停止"
        recording["item"].setText(2, "正在停止")
        self._set_saved_anchor_recording_status(anchor_id, "正在停止")
        recording["worker"].stop()
        self.live_record_status.setText("正在停止所选录制并保存文件…")
        self.stop_live_record_btn.setEnabled(False)

    def on_live_recording_converting(self, record_id: str) -> None:
        recording = self.live_recordings.get(record_id)
        if recording is None:
            return
        recording["status"] = "转换 MP4"
        recording["item"].setText(2, "转换 MP4")
        self._set_saved_anchor_recording_status(recording.get("saved_anchor_id"), "转换 MP4")
        self._update_live_recording_group(recording["group"])
        self.live_record_status.setText("正在转换为兼容 MP4，请稍候…")

    def on_live_recording_completed(self, record_id: str, output_path: str) -> None:
        recording = self.live_recordings.get(record_id)
        if recording is None:
            return
        self.live_recording_workers.pop(record_id, None)
        recording["status"] = "已完成"
        recording["item"].setText(2, "已完成")
        recording["item"].setText(6, output_path)
        self._set_live_recording_duration(recording, datetime.datetime.now())
        self._set_live_anchor_duration(
            recording.get("saved_anchor_id"), recording["duration"], persist=True
        )
        self._set_saved_anchor_recording_status(recording.get("saved_anchor_id"), "已完成")
        self._update_live_recording_group(recording["group"])
        self.on_live_recording_selection_changed()
        self.live_record_status.setText(f"录制已保存：{output_path}")
        self.status_label.setText("直播录制完成")
        self._finish_close_after_recordings()

    def on_live_recording_failed(self, record_id: str, message: str) -> None:
        recording = self.live_recordings.get(record_id)
        if recording is None:
            return
        self.live_recording_workers.pop(record_id, None)
        recording["status"] = "录制失败"
        recording["item"].setText(2, "录制失败")
        recording["item"].setToolTip(2, message)
        self._set_live_recording_duration(recording, datetime.datetime.now())
        self._set_live_anchor_duration(
            recording.get("saved_anchor_id"), recording["duration"], persist=True
        )
        self._set_saved_anchor_recording_status(recording.get("saved_anchor_id"), "录制失败")
        self._update_live_recording_group(recording["group"])
        self.on_live_recording_selection_changed()
        self.live_record_status.setText(f"录制失败：{message}")
        self.status_label.setText("直播录制失败")
        self._finish_close_after_recordings()

    def on_live_recording_selection_changed(self) -> None:
        item = self.live_recordings_tree.currentItem()
        record_id = item.data(0, Qt.UserRole) if item is not None else None
        recording = self.live_recordings.get(record_id)
        self.stop_live_record_btn.setEnabled(
            recording is not None and recording["status"] == "录制中"
        )

    def on_live_anchor_selection_changed(self) -> None:
        item = self.live_anchor_list.item(self.live_anchor_list.currentRow(), 0)
        anchor = item.data(Qt.UserRole) if item is not None else None
        anchor_id = anchor.get("webcast_id") if isinstance(anchor, dict) else None
        self.stop_live_record_btn.setEnabled(any(
            recording.get("saved_anchor_id") == anchor_id
            and recording["status"] == "录制中"
            for recording in self.live_recordings.values()
        ))

    def update_live_recording_durations(self) -> None:
        now = datetime.datetime.now()
        for recording in self.live_recordings.values():
            if recording["status"] in ("录制中", "正在停止", "转换 MP4"):
                self._set_live_recording_duration(recording, now)

    def _set_live_recording_duration(self, recording: dict[str, Any], now: datetime.datetime) -> None:
        elapsed = max(0, int((now - recording["start_time"]).total_seconds()))
        duration = time.strftime("%H:%M:%S", time.gmtime(elapsed))
        recording["duration"] = duration
        recording["item"].setText(5, duration)
        self._set_live_anchor_duration(recording.get("saved_anchor_id"), duration)

    @staticmethod
    def _update_live_recording_group(group: QTreeWidgetItem) -> None:
        active = sum(
            group.child(index).text(2) in ("录制中", "正在停止", "转换 MP4")
            for index in range(group.childCount())
        )
        group.setText(2, f"共 {group.childCount()} 次；进行中 {active}")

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
            WorkerThread(self.crawler.fetch_hot_search),
            self.on_hot_list_fetched,
        )

    def on_hot_list_fetched(self, data: dict) -> None:
        """Handle fetched hot list data."""
        word_list = data.get("word_list") or []
        if not isinstance(word_list, list):
            word_list = []
        self.hot_table.setRowCount(len(word_list))

        if not word_list:
            QMessageBox.information(self, "提示", "未获取到热榜数据，请检查 Cookie 或网络")
            return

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
        ms_token = self.ms_token_input.text().strip()
        download_dir = self.download_dir_input.text().strip()

        if not cookie:
            QMessageBox.warning(self, "警告", "Cookie不能为空")
            return

        if not download_dir:
            QMessageBox.warning(self, "警告", "下载目录不能为空")
            return

        self.config.set("TokenManager.douyin.headers.Cookie", cookie)
        self.config.set("TokenManager.douyin.msToken.value", ms_token)
        self.config.set("settings.download_dir", download_dir)
        self.crawler = DouyinAPICrawler()

        QMessageBox.information(self, "成功", "配置已保存")

    def on_error(self, error_msg: str) -> None:
        """Handle error messages."""
        QMessageBox.critical(self, "错误", f"操作失败:\n{error_msg}")
        self.status_label.setText(f"错误: {error_msg}")
