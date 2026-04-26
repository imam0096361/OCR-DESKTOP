from __future__ import annotations

import os
import shutil
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .config import DEFAULT_OUTPUT_ROOT, save_config
from .database import Database
from .models import AppConfig, ProviderSettings
from .watcher import ProcessingWorker


class MainWindow(QMainWindow):
    def __init__(self, config: AppConfig, db: Database, worker: ProcessingWorker) -> None:
        super().__init__()
        self.config = config
        self.db = db
        self.worker = worker
        self.selected_document_id: int | None = None
        self.selected_document_source_path: str | None = None

        self.setWindowTitle("OCR Workstation")
        self.resize(1500, 960)
        self.setMinimumSize(1320, 820)

        self._apply_theme()
        self._build_shell()

        self.worker.status_message.connect(self.statusBar().showMessage)
        self.worker.log_message.connect(self.append_log)
        self.worker.document_processed.connect(lambda _: self.refresh_all())
        self.worker.queue_changed.connect(self.refresh_queue_table)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.refresh_all)
        self.refresh_timer.start(2000)
        self.refresh_all()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.worker.stop()
        self.worker.wait(5000)
        super().closeEvent(event)

    def _apply_theme(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow {
                background: #f5f1e8;
                color: #1f2b2c;
            }
            QWidget {
                color: #243132;
                font-family: "Segoe UI", "Arial";
                font-size: 13px;
            }
            QStatusBar {
                background: #e9e2d4;
                border-top: 1px solid #d7cdb9;
                color: #516164;
            }
            QFrame#HeroSection {
                background: qlineargradient(
                    x1: 0, y1: 0, x2: 1, y2: 1,
                    stop: 0 #1e3636,
                    stop: 0.55 #244846,
                    stop: 1 #315b57
                );
                border: 1px solid #3f6964;
                border-radius: 28px;
            }
            QLabel#HeroKicker {
                color: #c7ded6;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 1.4px;
                text-transform: uppercase;
            }
            QLabel#HeroTitle {
                color: #f7f3eb;
                font-family: "Bahnschrift SemiBold", "Segoe UI Variable Display", "Segoe UI";
                font-size: 31px;
                font-weight: 700;
            }
            QLabel#HeroSubtitle {
                color: #d8e7e1;
                font-size: 14px;
                line-height: 1.5;
            }
            QLabel#StatusPill {
                background: rgba(247, 243, 235, 0.12);
                color: #f8f4ec;
                border: 1px solid rgba(247, 243, 235, 0.22);
                border-radius: 16px;
                padding: 6px 12px;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 0.4px;
            }
            QFrame#MetricTile {
                background: rgba(245, 241, 232, 0.08);
                border: 1px solid rgba(245, 241, 232, 0.16);
                border-radius: 18px;
            }
            QLabel#MetricValue {
                color: #fdfaf3;
                font-family: "Bahnschrift SemiBold", "Segoe UI Variable Display", "Segoe UI";
                font-size: 30px;
                font-weight: 700;
            }
            QLabel#MetricLabel {
                color: #c3d8d1;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 1px;
                text-transform: uppercase;
            }
            QTabWidget::pane {
                border: 0;
                background: transparent;
            }
            QTabBar:tab {
                background: transparent;
                color: #5a6a6d;
                border: 0;
                border-radius: 18px;
                padding: 14px 18px;
                margin: 6px 12px 6px 0;
                text-align: left;
                min-width: 152px;
                font-weight: 600;
            }
            QTabBar:tab:selected {
                background: #efe5d4;
                color: #17383b;
                border-left: 4px solid #c46f3b;
                padding-left: 14px;
            }
            QTabBar:tab:hover:!selected {
                background: rgba(36, 72, 70, 0.07);
                color: #2a4547;
            }
            QFrame[panel="true"] {
                background: #fbf8f2;
                border: 1px solid #dfd5c2;
                border-radius: 22px;
            }
            QLabel[sectionKicker="true"] {
                color: #8a694f;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 1.2px;
                text-transform: uppercase;
            }
            QLabel[sectionTitle="true"] {
                color: #17383b;
                font-family: "Bahnschrift SemiBold", "Segoe UI Variable Display", "Segoe UI";
                font-size: 20px;
                font-weight: 700;
            }
            QLabel[sectionHint="true"] {
                color: #6d7879;
                font-size: 12px;
            }
            QPushButton {
                background: #e9e0cf;
                color: #1f3334;
                border: 1px solid #d8ccb6;
                border-radius: 15px;
                padding: 10px 16px;
                font-weight: 700;
            }
            QPushButton:hover {
                background: #e4d7c1;
            }
            QPushButton:pressed {
                background: #d9ccb6;
            }
            QPushButton[variant="primary"] {
                background: #c46f3b;
                color: #fff7ef;
                border: 1px solid #b26030;
            }
            QPushButton[variant="primary"]:hover {
                background: #b86434;
            }
            QPushButton[variant="ghost"] {
                background: transparent;
                color: #496163;
                border: 1px solid #d9cfbc;
            }
            QPushButton[variant="ghost"]:hover {
                background: #f1ebdf;
            }
            QLabel[badge="true"] {
                background: #edf3ef;
                color: #295254;
                border: 1px solid #d6e1db;
                border-radius: 13px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 700;
            }
            QListWidget, QTextEdit, QLineEdit, QTableWidget {
                background: #fffdf8;
                border: 1px solid #ded4c1;
                border-radius: 16px;
                selection-background-color: #d8ebe7;
                selection-color: #193538;
            }
            QListWidget, QTextEdit {
                padding: 8px;
            }
            QLineEdit {
                padding: 10px 14px;
                font-size: 13px;
            }
            QLineEdit:focus, QTextEdit:focus, QListWidget:focus, QTableWidget:focus {
                border: 1px solid #4a7b77;
            }
            QTableWidget {
                gridline-color: transparent;
                outline: 0;
            }
            QHeaderView::section {
                background: #f4eee2;
                color: #677678;
                border: 0;
                border-bottom: 1px solid #e2d9c7;
                padding: 10px 12px;
                font-weight: 700;
                font-size: 11px;
                text-transform: uppercase;
            }
            QTableWidget::item {
                padding: 10px 8px;
                border-bottom: 1px solid #f0e8d9;
            }
            QTableWidget::item:selected {
                background: #dcedea;
                color: #183436;
            }
            QGroupBox {
                background: #fffaf4;
                border: 1px solid #ddd2bf;
                border-radius: 18px;
                margin-top: 14px;
                padding-top: 18px;
                font-weight: 700;
                color: #1d3738;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 14px;
                top: 2px;
                padding: 0 6px;
                color: #7f6048;
            }
            QCheckBox {
                spacing: 8px;
            }
            QCheckBox::indicator {
                width: 16px;
                height: 16px;
                border-radius: 5px;
                border: 1px solid #c5baa4;
                background: #fffdf8;
            }
            QCheckBox::indicator:checked {
                background: #1f5b59;
                border: 1px solid #1f5b59;
            }
            QMessageBox {
                background: #fbf8f2;
            }
            """
        )

    def _build_shell(self) -> None:
        shell = QWidget()
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(24, 22, 24, 18)
        shell_layout.setSpacing(18)

        shell_layout.addWidget(self._build_hero())

        self.tabs = QTabWidget()
        self.tabs.setTabPosition(QTabWidget.West)
        self.tabs.setDocumentMode(True)
        self.tabs.setElideMode(Qt.ElideNone)

        self.queue_tab = self._build_queue_tab()
        self.processed_tab = self._build_processed_tab()
        self.search_tab = self._build_search_tab()
        self.settings_tab = self._build_settings_tab()

        self.tabs.addTab(self.queue_tab, "Intake")
        self.tabs.addTab(self.processed_tab, "Archive")
        self.tabs.addTab(self.search_tab, "Search")
        self.tabs.addTab(self.settings_tab, "Control")

        shell_layout.addWidget(self.tabs, 1)
        self.setCentralWidget(shell)

    def _build_hero(self) -> QWidget:
        hero = QFrame()
        hero.setObjectName("HeroSection")
        layout = QHBoxLayout(hero)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(24)

        text_col = QVBoxLayout()
        text_col.setSpacing(8)

        kicker = QLabel("OCR WORKSTATION")
        kicker.setObjectName("HeroKicker")
        title = QLabel("A clearer desk for messy documents.")
        title.setObjectName("HeroTitle")
        subtitle = QLabel(
            "Watch folders, batch OCR, article cleanup, and searchable archives in one quieter workspace."
        )
        subtitle.setObjectName("HeroSubtitle")
        subtitle.setWordWrap(True)

        status_row = QHBoxLayout()
        status_row.setSpacing(10)
        self.status_pill = QLabel("Idle")
        self.status_pill.setObjectName("StatusPill")
        self.scan_summary = QLabel("Waiting for a folder scan")
        self.scan_summary.setObjectName("HeroSubtitle")
        status_row.addWidget(self.status_pill, 0, Qt.AlignLeft)
        status_row.addWidget(self.scan_summary, 1)

        text_col.addWidget(kicker)
        text_col.addWidget(title)
        text_col.addWidget(subtitle)
        text_col.addLayout(status_row)
        text_col.addStretch(1)

        metrics_col = QHBoxLayout()
        metrics_col.setSpacing(14)
        self.metric_pending = self._build_metric_tile("Queued", "0")
        self.metric_processed = self._build_metric_tile("Processed", "0")
        self.metric_watch = self._build_metric_tile("Watch Folders", "0")
        metrics_col.addWidget(self.metric_pending["frame"])
        metrics_col.addWidget(self.metric_processed["frame"])
        metrics_col.addWidget(self.metric_watch["frame"])

        layout.addLayout(text_col, 3)
        layout.addLayout(metrics_col, 2)
        return hero

    def _build_metric_tile(self, label: str, value: str) -> dict[str, QWidget]:
        frame = QFrame()
        frame.setObjectName("MetricTile")
        frame.setMinimumWidth(160)
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(18, 16, 18, 16)
        frame_layout.setSpacing(4)

        value_label = QLabel(value)
        value_label.setObjectName("MetricValue")
        title_label = QLabel(label)
        title_label.setObjectName("MetricLabel")

        frame_layout.addWidget(value_label)
        frame_layout.addWidget(title_label)
        return {"frame": frame, "value": value_label}

    def _build_section_panel(self, kicker: str, title: str, hint: str = "") -> tuple[QFrame, QVBoxLayout]:
        frame = QFrame()
        frame.setProperty("panel", True)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(22, 20, 22, 22)
        layout.setSpacing(14)

        kicker_label = QLabel(kicker)
        kicker_label.setProperty("sectionKicker", True)
        title_label = QLabel(title)
        title_label.setProperty("sectionTitle", True)
        layout.addWidget(kicker_label)
        layout.addWidget(title_label)

        if hint:
            hint_label = QLabel(hint)
            hint_label.setProperty("sectionHint", True)
            hint_label.setWordWrap(True)
            layout.addWidget(hint_label)

        return frame, layout

    def _make_button(self, text: str, variant: str = "secondary") -> QPushButton:
        button = QPushButton(text)
        button.setProperty("variant", variant)
        return button

    def _configure_table(
        self,
        table: QTableWidget,
        *,
        selection_mode: QAbstractItemView.SelectionMode = QAbstractItemView.SingleSelection,
    ) -> None:
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(selection_mode)
        table.setAlternatingRowColors(False)
        table.setShowGrid(False)
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setStretchLastSection(True)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.setWordWrap(False)

    def _build_queue_tab(self) -> QWidget:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)

        split = QSplitter(Qt.Horizontal)

        left_frame, left_layout = self._build_section_panel(
            "Watch Mode",
            "Folders and controls",
            "Keep intake simple: folders on the left, live queue and activity on the right.",
        )
        actions = QHBoxLayout()
        add_button = self._make_button("Add Folder", "primary")
        add_button.clicked.connect(self.add_watch_folder)
        remove_button = self._make_button("Remove", "ghost")
        remove_button.clicked.connect(self.remove_watch_folder)
        scan_button = self._make_button("Scan Now", "secondary")
        scan_button.clicked.connect(self.worker.request_scan)
        pause_button = self._make_button("Pause", "ghost")
        pause_button.clicked.connect(self.worker.pause)
        resume_button = self._make_button("Resume", "ghost")
        resume_button.clicked.connect(self.worker.resume)
        for button in (add_button, remove_button, scan_button, pause_button, resume_button):
            actions.addWidget(button)
        actions.addStretch(1)
        left_layout.addLayout(actions)

        badge_row = QHBoxLayout()
        self.watch_badge = QLabel("0 active")
        self.watch_badge.setProperty("badge", True)
        badge_row.addWidget(self.watch_badge, 0, Qt.AlignLeft)
        badge_row.addStretch(1)
        left_layout.addLayout(badge_row)

        self.watch_folder_list = QListWidget()
        self.watch_folder_list.addItems(self.config.watch_folders)
        left_layout.addWidget(self.watch_folder_list, 1)
        split.addWidget(left_frame)

        right_wrap = QWidget()
        right_layout = QVBoxLayout(right_wrap)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(18)

        queue_frame, queue_layout = self._build_section_panel(
            "Live Queue",
            "Pending work and recent jobs",
            "What is waiting, what just ran, and whether the worker has anything new to do.",
        )
        self.queue_table = QTableWidget(0, 4)
        self.queue_table.setHorizontalHeaderLabels(["Source Path", "Force", "Page", "Status"])
        self._configure_table(self.queue_table)
        self.queue_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        queue_layout.addWidget(self.queue_table)
        right_layout.addWidget(queue_frame, 2)

        log_frame, log_layout = self._build_section_panel(
            "Activity",
            "Persistent operator log",
            "Scan counts, processing events, and visible errors stay here instead of disappearing into the status bar.",
        )
        self.log_output = QTextEdit()
        self.log_output.setReadOnly(True)
        self.log_output.setMinimumHeight(220)
        log_layout.addWidget(self.log_output)
        right_layout.addWidget(log_frame, 1)
        split.addWidget(right_wrap)

        split.setSizes([420, 980])
        layout.addWidget(split, 1)
        return root

    def _build_processed_tab(self) -> QWidget:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)

        command_row = QHBoxLayout()
        self.processed_count_badge = QLabel("0 documents")
        self.processed_count_badge.setProperty("badge", True)
        open_button = self._make_button("Open Output Folder", "secondary")
        open_button.clicked.connect(self.open_selected_output_folder)
        reprocess_button = self._make_button("Reprocess Document", "primary")
        reprocess_button.clicked.connect(self.reprocess_selected_document)
        reprocess_page_button = self._make_button("Reprocess Page", "ghost")
        reprocess_page_button.clicked.connect(self.reprocess_selected_page)
        delete_button = self._make_button("Delete Selected", "ghost")
        delete_button.clicked.connect(self.delete_selected_documents)
        clear_queue_button = self._make_button("Clear Queue", "ghost")
        clear_queue_button.clicked.connect(self.clear_queue)
        reset_button = self._make_button("Reset Archive", "ghost")
        reset_button.clicked.connect(self.reset_archive)
        command_row.addWidget(self.processed_count_badge)
        command_row.addStretch(1)
        command_row.addWidget(open_button)
        command_row.addWidget(reprocess_button)
        command_row.addWidget(reprocess_page_button)
        command_row.addWidget(delete_button)
        command_row.addWidget(clear_queue_button)
        command_row.addWidget(reset_button)
        layout.addLayout(command_row)

        split = QSplitter(Qt.Vertical)

        docs_frame, docs_layout = self._build_section_panel(
            "Archive",
            "Processed documents",
            "Select a document to inspect page-level OCR, confidence, and output paths.",
        )
        self.documents_table = QTableWidget(0, 7)
        self.documents_table.setHorizontalHeaderLabels(["ID", "Name", "Status", "Type", "Pages", "Engine", "Updated"])
        self._configure_table(self.documents_table, selection_mode=QAbstractItemView.ExtendedSelection)
        self.documents_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.documents_table.itemSelectionChanged.connect(self.refresh_pages_table)
        docs_layout.addWidget(self.documents_table)
        split.addWidget(docs_frame)

        pages_frame, pages_layout = self._build_section_panel(
            "Detail",
            "Selected pages",
            "Confidence and page images help you see where OCR needs another pass.",
        )
        self.pages_table = QTableWidget(0, 6)
        self.pages_table.setHorizontalHeaderLabels(["Page", "Status", "Engine", "Confidence", "Image", "Notes"])
        self._configure_table(self.pages_table)
        self.pages_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.pages_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        pages_layout.addWidget(self.pages_table)
        split.addWidget(pages_frame)

        split.setSizes([510, 260])
        layout.addWidget(split, 1)
        return root

    def _build_search_tab(self) -> QWidget:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)

        top_frame, top_layout = self._build_section_panel(
            "Archive Search",
            "Find text across everything",
            "Search OCR text, cleaned article text, filenames, and stored metadata from the local archive.",
        )
        search_row = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Try a headline, byline, topic, place, or keyword")
        search_button = self._make_button("Search", "primary")
        search_button.clicked.connect(self.refresh_search_results)
        search_row.addWidget(self.search_input, 1)
        search_row.addWidget(search_button)
        top_layout.addLayout(search_row)

        self.search_count_badge = QLabel("0 results")
        self.search_count_badge.setProperty("badge", True)
        top_layout.addWidget(self.search_count_badge, 0, Qt.AlignLeft)
        layout.addWidget(top_frame)

        results_frame, results_layout = self._build_section_panel(
            "Results",
            "Matching documents",
            "Search stays local. Results are pulled from the SQLite full-text archive built during processing.",
        )
        self.search_table = QTableWidget(0, 6)
        self.search_table.setHorizontalHeaderLabels(["ID", "Name", "Status", "Pages", "Engine", "Output Folder"])
        self._configure_table(self.search_table)
        self.search_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.search_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        results_layout.addWidget(self.search_table)
        layout.addWidget(results_frame, 1)
        return root

    def _build_settings_tab(self) -> QWidget:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(18)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll_content = QWidget()
        scroll_layout = QVBoxLayout(scroll_content)
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        scroll_layout.setSpacing(18)

        top_frame, top_layout = self._build_section_panel(
            "System Control",
            "Paths, OCR behavior, and provider routing",
            "Tune the workstation without dropping into config files unless you want to.",
        )
        scroll_layout.addWidget(top_frame)

        paths_group = QGroupBox("Paths")
        paths_form = QFormLayout(paths_group)
        self.output_root_input = QLineEdit(self.config.output_root)
        self.tesseract_path_input = QLineEdit(self.config.tesseract_path)
        browse_output = self._make_button("Browse", "ghost")
        browse_output.clicked.connect(self.browse_output_root)
        output_row = QHBoxLayout()
        output_row.setContentsMargins(0, 0, 0, 0)
        output_row.addWidget(self.output_root_input)
        output_row.addWidget(browse_output)
        output_widget = QWidget()
        output_widget.setLayout(output_row)
        paths_form.addRow("Output Root", output_widget)
        paths_form.addRow("Tesseract Path", self.tesseract_path_input)
        top_layout.addWidget(paths_group)

        behavior_group = QGroupBox("Behavior")
        behavior_form = QGridLayout(behavior_group)
        self.watch_interval_input = QLineEdit(str(self.config.watch_interval_seconds))
        self.threshold_input = QLineEdit(str(self.config.fallback_confidence_threshold))
        self.max_image_edge_input = QLineEdit(str(self.config.max_image_edge))
        self.pdf_render_scale_input = QLineEdit(str(self.config.pdf_render_scale))
        self.ocr_mode_input = QComboBox()
        self.ocr_mode_input.addItem("Local then Cloud", "local_then_cloud")
        self.ocr_mode_input.addItem("Cloud Only", "cloud_only")
        self.ocr_mode_input.addItem("Local Only", "local_only")
        mode_index = self.ocr_mode_input.findData(self.config.ocr_mode)
        self.ocr_mode_input.setCurrentIndex(mode_index if mode_index >= 0 else 0)
        self.local_ocr_checkbox = QCheckBox("Enable local OCR")
        self.local_ocr_checkbox.setChecked(self.config.local_ocr_enabled)
        self.cloud_checkbox = QCheckBox("Enable cloud fallback")
        self.cloud_checkbox.setChecked(self.config.cloud_fallback_enabled)
        self.ocr_mode_input.currentIndexChanged.connect(self._apply_ocr_mode_selection)
        self._apply_ocr_mode_selection()
        self.gray_checkbox = QCheckBox("Grayscale preprocess")
        self.gray_checkbox.setChecked(self.config.image_preprocessing_grayscale)
        self.autocontrast_checkbox = QCheckBox("Autocontrast preprocess")
        self.autocontrast_checkbox.setChecked(self.config.image_preprocessing_autocontrast)
        self.threshold_checkbox = QCheckBox("Binary threshold preprocess")
        self.threshold_checkbox.setChecked(self.config.image_preprocessing_threshold)
        behavior_form.addWidget(QLabel("Watch Interval (s)"), 0, 0)
        behavior_form.addWidget(self.watch_interval_input, 0, 1)
        behavior_form.addWidget(QLabel("OCR Mode"), 0, 2)
        behavior_form.addWidget(self.ocr_mode_input, 0, 3)
        behavior_form.addWidget(QLabel("Fallback Confidence"), 1, 0)
        behavior_form.addWidget(self.threshold_input, 1, 1)
        behavior_form.addWidget(QLabel("Max Image Edge (px)"), 1, 2)
        behavior_form.addWidget(self.max_image_edge_input, 1, 3)
        behavior_form.addWidget(QLabel("PDF Render Scale"), 2, 0)
        behavior_form.addWidget(self.pdf_render_scale_input, 2, 1)
        behavior_form.addWidget(self.local_ocr_checkbox, 3, 0)
        behavior_form.addWidget(self.cloud_checkbox, 3, 1)
        behavior_form.addWidget(self.gray_checkbox, 3, 2)
        behavior_form.addWidget(self.autocontrast_checkbox, 3, 3)
        behavior_form.addWidget(self.threshold_checkbox, 4, 0)
        top_layout.addWidget(behavior_group)

        provider_group = QGroupBox("Providers")
        provider_layout = QVBoxLayout(provider_group)
        provider_intro = QLabel(
            "Optional cloud OCR can rescue weak pages. Enable one provider, paste its API key, keep the recommended model unless you have a reason to change it."
        )
        provider_intro.setWordWrap(True)
        provider_layout.addWidget(provider_intro)
        self.provider_fields: dict[str, dict[str, QWidget]] = {}
        providers = [
            ("openai", self.config.openai),
            ("gemini", self.config.gemini),
            ("openrouter", self.config.openrouter),
        ]
        for name, settings in providers:
            card = self._build_provider_card(name, settings)
            provider_layout.addWidget(card)
        top_layout.addWidget(provider_group)

        footer = QHBoxLayout()
        footer.addStretch(1)
        save_button = self._make_button("Save Settings", "primary")
        save_button.clicked.connect(self.save_settings)
        footer.addWidget(save_button)
        top_layout.addLayout(footer)
        scroll_layout.addStretch(1)
        scroll.setWidget(scroll_content)
        layout.addWidget(scroll, 1)

        log_frame, log_layout = self._build_section_panel(
            "Config Log",
            "Settings events",
            "Quick confirmation that save operations were written and the worker was asked to rescan.",
        )
        self.settings_log = QTextEdit()
        self.settings_log.setReadOnly(True)
        log_layout.addWidget(self.settings_log)
        layout.addWidget(log_frame, 0)
        return root

    def _build_provider_card(self, name: str, settings: ProviderSettings) -> QWidget:
        card = QGroupBox(self._provider_label(name))
        layout = QVBoxLayout(card)
        layout.setSpacing(10)

        top_row = QHBoxLayout()
        enabled = QCheckBox("Enable provider")
        enabled.setChecked(settings.enabled)
        recommended_button = self._make_button("Use Recommended", "ghost")
        recommended_button.clicked.connect(lambda: self._fill_recommended_provider(name))
        top_row.addWidget(enabled)
        top_row.addStretch(1)
        top_row.addWidget(recommended_button)
        layout.addLayout(top_row)

        hint = QLabel(
            f"Recommended model: {self._recommended_model(name)}. "
            "Cloud fallback is only used when local OCR is weak or empty."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)

        model = QLineEdit(settings.model or self._recommended_model(name))
        model.setPlaceholderText(self._recommended_model(name))

        api_key = QLineEdit(settings.api_key)
        api_key.setEchoMode(QLineEdit.Password)
        api_key.setPlaceholderText(self._api_key_placeholder(name))
        show_key = QPushButton("Show")
        show_key.setCheckable(True)
        show_key.toggled.connect(lambda checked, field=api_key, button=show_key: self._toggle_api_visibility(field, button, checked))

        key_row = QHBoxLayout()
        key_row.setContentsMargins(0, 0, 0, 0)
        key_row.setSpacing(8)
        key_row.addWidget(api_key, 1)
        key_row.addWidget(show_key)
        key_widget = QWidget()
        key_widget.setLayout(key_row)

        base_url = QLineEdit(settings.base_url)
        base_url.setPlaceholderText(self._default_base_url(name))

        form.addWidget(QLabel("Model"), 0, 0)
        form.addWidget(model, 0, 1)
        form.addWidget(QLabel("API Key"), 1, 0)
        form.addWidget(key_widget, 1, 1)
        form.addWidget(QLabel("Base URL"), 2, 0)
        form.addWidget(base_url, 2, 1)
        layout.addLayout(form)

        self.provider_fields[name] = {
            "enabled": enabled,
            "model": model,
            "api_key": api_key,
            "base_url": base_url,
        }
        return card

    @staticmethod
    def _provider_label(name: str) -> str:
        labels = {
            "openai": "OpenAI",
            "gemini": "Gemini",
            "openrouter": "OpenRouter",
        }
        return labels.get(name, name.title())

    @staticmethod
    def _recommended_model(name: str) -> str:
        recommended = {
            "openai": "gpt-5-mini",
            "gemini": "gemini-2.5-flash",
            "openrouter": "openai/gpt-4.1-mini",
        }
        return recommended.get(name, "")

    @staticmethod
    def _default_base_url(name: str) -> str:
        defaults = {
            "openai": "https://api.openai.com/v1",
            "gemini": "https://generativelanguage.googleapis.com/v1beta",
            "openrouter": "https://openrouter.ai/api/v1",
        }
        return defaults.get(name, "")

    @staticmethod
    def _api_key_placeholder(name: str) -> str:
        placeholders = {
            "openai": "sk-...",
            "gemini": "AIza...",
            "openrouter": "sk-or-...",
        }
        return placeholders.get(name, "Paste API key")

    @staticmethod
    def _toggle_api_visibility(field: QLineEdit, button: QPushButton, checked: bool) -> None:
        field.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password)
        button.setText("Hide" if checked else "Show")

    def _fill_recommended_provider(self, name: str) -> None:
        fields = self.provider_fields.get(name)
        if not fields:
            return
        model = fields["model"]
        base_url = fields["base_url"]
        if isinstance(model, QLineEdit) and not model.text().strip():
            model.setText(self._recommended_model(name))
        if isinstance(base_url, QLineEdit) and not base_url.text().strip():
            base_url.setText(self._default_base_url(name))

    def _apply_ocr_mode_selection(self) -> None:
        mode = self.ocr_mode_input.currentData()
        if mode == "cloud_only":
            self.local_ocr_checkbox.setChecked(False)
            self.cloud_checkbox.setChecked(True)
        elif mode == "local_only":
            self.local_ocr_checkbox.setChecked(True)
            self.cloud_checkbox.setChecked(False)
        else:
            self.local_ocr_checkbox.setChecked(True)
            self.cloud_checkbox.setChecked(True)

    def add_watch_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select watch folder")
        if not folder:
            return
        if folder not in self.config.watch_folders:
            self.config.watch_folders.append(folder)
            self.watch_folder_list.addItem(folder)
            save_config(self.config)
            self.append_log(f"Added watch folder: {folder}")
            self.worker.request_scan()

    def remove_watch_folder(self) -> None:
        current = self.watch_folder_list.currentItem()
        if current is None:
            return
        folder = current.text()
        self.config.watch_folders = [item for item in self.config.watch_folders if item != folder]
        self.watch_folder_list.takeItem(self.watch_folder_list.row(current))
        save_config(self.config)
        self.append_log(f"Removed watch folder: {folder}")

    def browse_output_root(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select output root")
        if folder:
            self.output_root_input.setText(self._normalize_output_root(folder))

    def save_settings(self) -> None:
        previous_output_root = self.config.output_root
        normalized_output_root = self._normalize_output_root(self.output_root_input.text())
        self.config.output_root = normalized_output_root or DEFAULT_OUTPUT_ROOT
        self.output_root_input.setText(self.config.output_root)
        self.config.tesseract_path = self.tesseract_path_input.text().strip()
        self.config.watch_interval_seconds = int(self.watch_interval_input.text().strip() or "15")
        self.config.max_image_edge = max(1200, int(self.max_image_edge_input.text().strip() or "4200"))
        self.config.pdf_render_scale = min(4.0, max(1.0, float(self.pdf_render_scale_input.text().strip() or "2.0")))
        self.config.ocr_mode = str(self.ocr_mode_input.currentData() or "local_then_cloud")
        self.config.fallback_confidence_threshold = float(self.threshold_input.text().strip() or "0.72")
        self.config.local_ocr_enabled = self.local_ocr_checkbox.isChecked()
        self.config.cloud_fallback_enabled = self.cloud_checkbox.isChecked()
        self.config.image_preprocessing_grayscale = self.gray_checkbox.isChecked()
        self.config.image_preprocessing_autocontrast = self.autocontrast_checkbox.isChecked()
        self.config.image_preprocessing_threshold = self.threshold_checkbox.isChecked()
        for name, fields in self.provider_fields.items():
            settings = ProviderSettings(
                enabled=fields["enabled"].isChecked(),  # type: ignore[union-attr]
                model=fields["model"].text().strip(),  # type: ignore[union-attr]
                api_key=fields["api_key"].text().strip(),  # type: ignore[union-attr]
                base_url=fields["base_url"].text().strip(),  # type: ignore[union-attr]
            )
            setattr(self.config, name, settings)
        save_config(self.config)
        if previous_output_root != self.config.output_root:
            if not self._switch_output_root_database(previous_output_root, self.config.output_root):
                return
        self.worker.pipeline.refresh_runtime()
        self.settings_log.append(f"Settings saved. Output root: {self.config.output_root}")
        self.append_log(f"Settings saved. Output root: {self.config.output_root}")
        self.worker.request_scan()

    def append_log(self, message: str) -> None:
        if not hasattr(self, "log_output"):
            return
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_output.append(f"[{stamp}] {message}")
        self.statusBar().showMessage(message)
        self.scan_summary.setText(message)

    def refresh_all(self) -> None:
        self.refresh_queue_table()
        self.refresh_documents_table()
        self.refresh_search_results()
        self._refresh_header_metrics()

    def _refresh_header_metrics(self) -> None:
        pending = len(self.worker.pending_items())
        processed = len(self.db.list_documents(limit=10000))
        watch_count = len(self.config.watch_folders)

        self.metric_pending["value"].setText(str(pending))  # type: ignore[index]
        self.metric_processed["value"].setText(str(processed))  # type: ignore[index]
        self.metric_watch["value"].setText(str(watch_count))  # type: ignore[index]
        self.watch_badge.setText(f"{watch_count} active")

        if pending:
            self.status_pill.setText("Queue active")
        else:
            self.status_pill.setText("Idle")

    def refresh_queue_table(self) -> None:
        pending = self.worker.pending_items()
        jobs = self.db.list_jobs(limit=100)
        self.queue_table.setRowCount(len(pending) + len(jobs))
        for row, (source_path, force, page_number) in enumerate(pending):
            self.queue_table.setItem(row, 0, QTableWidgetItem(source_path))
            self.queue_table.setItem(row, 1, QTableWidgetItem("yes" if force else "no"))
            self.queue_table.setItem(row, 2, QTableWidgetItem("" if page_number is None else str(page_number)))
            self.queue_table.setItem(row, 3, QTableWidgetItem("queued"))
        base_row = len(pending)
        for offset, job in enumerate(jobs):
            row = base_row + offset
            self.queue_table.setItem(row, 0, QTableWidgetItem(job["source_path"]))
            self.queue_table.setItem(row, 1, QTableWidgetItem(""))
            self.queue_table.setItem(row, 2, QTableWidgetItem(""))
            self.queue_table.setItem(row, 3, QTableWidgetItem(job["status"]))

    def refresh_documents_table(self) -> None:
        documents = self.db.list_documents(limit=300)
        self.documents_table.setRowCount(len(documents))
        self.processed_count_badge.setText(f"{len(documents)} documents")
        for row, doc in enumerate(documents):
            values = [
                str(doc["id"]),
                doc["original_name"],
                doc["status"],
                doc["source_type"],
                str(doc["page_count"]),
                doc["engine_used"],
                doc["updated_at"],
            ]
            for column, value in enumerate(values):
                self.documents_table.setItem(row, column, QTableWidgetItem(value))
            item = self.documents_table.item(row, 0)
            if item is not None:
                item.setData(Qt.UserRole, dict(doc))

    def refresh_pages_table(self) -> None:
        selected_documents = self._selected_documents()
        if not selected_documents:
            self.pages_table.setRowCount(0)
            self.selected_document_id = None
            self.selected_document_source_path = None
            return
        doc = selected_documents[0]
        self.selected_document_id = int(doc["id"])
        self.selected_document_source_path = doc["source_path"]
        if len(selected_documents) > 1:
            self.pages_table.setRowCount(0)
            return

        pages = self.db.list_pages(self.selected_document_id)
        self.pages_table.setRowCount(len(pages))
        for row, page in enumerate(pages):
            values = [
                str(page["page_number"]),
                page["status"],
                page["engine_used"],
                f"{page['confidence']:.2f}",
                page["image_path"],
                page["notes"],
            ]
            for column, value in enumerate(values):
                self.pages_table.setItem(row, column, QTableWidgetItem(value))

    def refresh_search_results(self) -> None:
        query = self.search_input.text().strip() if hasattr(self, "search_input") else ""
        documents = self.db.search_documents(query, limit=200)
        self.search_count_badge.setText(f"{len(documents)} results")
        self.search_table.setRowCount(len(documents))
        for row, doc in enumerate(documents):
            values = [
                str(doc["id"]),
                doc["original_name"],
                doc["status"],
                str(doc["page_count"]),
                doc["engine_used"],
                doc["output_folder"],
            ]
            for column, value in enumerate(values):
                self.search_table.setItem(row, column, QTableWidgetItem(value))

    def open_selected_output_folder(self) -> None:
        selected_documents = self._selected_documents()
        if not selected_documents:
            return
        doc = selected_documents[0]
        output_folder = Path(doc["output_folder"])
        if output_folder.exists():
            os.startfile(output_folder)  # type: ignore[attr-defined]

    def reprocess_selected_document(self) -> None:
        selected_documents = self._selected_documents()
        if not selected_documents:
            QMessageBox.information(self, "OCR Workstation", "Select one or more documents first.")
            return
        for doc in selected_documents:
            self.worker.enqueue_path(doc["source_path"], force=True)
        self.append_log(f"Queued {len(selected_documents)} document(s) for reprocessing.")

    def reprocess_selected_page(self) -> None:
        selected_documents = self._selected_documents()
        if not selected_documents:
            QMessageBox.information(self, "OCR Workstation", "Select a document first.")
            return
        if len(selected_documents) > 1:
            QMessageBox.information(self, "OCR Workstation", "Select a single document to reprocess a page.")
            return
        page_row = self.pages_table.currentRow()
        if page_row < 0:
            QMessageBox.information(self, "OCR Workstation", "Select a page first.")
            return
        page_item = self.pages_table.item(page_row, 0)
        page_number = int(page_item.text()) if page_item is not None else 1
        self.worker.enqueue_path(self.selected_document_source_path, force=True, page_number=page_number)

    def delete_selected_documents(self) -> None:
        selected_documents = self._selected_documents()
        if not selected_documents:
            QMessageBox.information(self, "OCR Workstation", "Select one or more documents first.")
            return
        active = self.worker.active_item()
        selected_sources = {str(Path(doc["source_path"]).expanduser().resolve()) for doc in selected_documents}
        if active and str(Path(active[0]).expanduser().resolve()) in selected_sources:
            QMessageBox.warning(
                self,
                "Delete Selected",
                "The selected document is processing right now. Wait until it finishes, then delete it.",
            )
            return
        answer = QMessageBox.question(
            self,
            "Delete Selected",
            f"Delete {len(selected_documents)} selected document(s) from the archive and remove their generated output folders?",
        )
        if answer != QMessageBox.Yes:
            return

        removed = 0
        failures: list[str] = []
        self.worker.remove_queued_paths([doc["source_path"] for doc in selected_documents])
        for doc in selected_documents:
            output_folder = Path(doc["output_folder"])
            error = self._remove_generated_path(output_folder)
            if error:
                failures.append(f"{output_folder}: {error}")
            self.db.delete_document(int(doc["id"]))
            removed += 1

        self._clear_selected_state()
        if failures:
            self.append_log(f"Deleted {removed} document(s), but {len(failures)} output folder(s) could not be removed.")
            QMessageBox.warning(
                self,
                "Delete Selected",
                "Archive rows were deleted, but some generated folders could not be removed. Close any open files/folders and try Reset Archive.\n\n"
                + "\n".join(failures[:5]),
            )
        else:
            self.append_log(f"Deleted {removed} document(s) from the archive and generated output.")
        self.refresh_all()

    def clear_queue(self) -> None:
        removed = self.worker.clear_queue()
        self.db.clear_jobs()
        self.append_log(f"Cleared {removed} queued item(s) and job history.")
        self.refresh_all()

    def reset_archive(self) -> None:
        if self.worker.active_item():
            QMessageBox.warning(
                self,
                "Reset Archive",
                "A document is processing right now. Wait until it finishes, then reset the archive so no new output is written during reset.",
            )
            return
        answer = QMessageBox.question(
            self,
            "Reset Archive",
            "Delete all generated OCR output folders, pages, queued jobs, and archived documents so you can start from scratch?\n\nSettings, watch folders, and API keys will be kept.",
        )
        if answer != QMessageBox.Yes:
            return

        queued = self.worker.clear_queue()
        output_root = Path(self.config.output_root)
        failures: list[str] = []
        removed_paths = 0
        if output_root.exists():
            for child in output_root.iterdir():
                if child.name.startswith("ocr_workstation.sqlite3"):
                    continue
                error = self._remove_generated_path(child)
                if error:
                    failures.append(f"{child}: {error}")
                else:
                    removed_paths += 1

        self.db.reset_archive()
        self._clear_selected_state()
        self.append_log(f"Archive reset: cleared {queued} queued item(s), database rows, and {removed_paths} generated output item(s).")
        self.refresh_all()
        if failures:
            QMessageBox.warning(
                self,
                "Reset Archive",
                "Reset finished, but some generated files/folders could not be removed. Close any open files/folders and run Reset Archive again.\n\n"
                + "\n".join(failures[:8]),
            )

    def _selected_documents(self) -> list[dict]:
        selected_rows = self.documents_table.selectionModel().selectedRows()
        rows = sorted({index.row() for index in selected_rows})
        if not rows and self.documents_table.currentRow() >= 0:
            rows = [self.documents_table.currentRow()]
        documents: list[dict] = []
        for row in rows:
            item = self.documents_table.item(row, 0)
            if item is None:
                continue
            doc = item.data(Qt.UserRole)
            if doc:
                documents.append(doc)
        return documents

    def _clear_selected_state(self) -> None:
        self.selected_document_id = None
        self.selected_document_source_path = None
        self.documents_table.clearSelection()
        self.pages_table.setRowCount(0)

    def _remove_generated_path(self, path: Path) -> str:
        try:
            if not path.exists():
                return ""
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
            return ""
        except OSError as exc:
            return str(exc)

    @staticmethod
    def _normalize_output_root(value: str) -> str:
        cleaned = value.strip().strip('"').strip("'")
        if not cleaned:
            return ""
        if cleaned.startswith("//") or cleaned.startswith("\\\\"):
            return str(Path(cleaned))
        return str(Path(cleaned).expanduser())

    def _switch_output_root_database(self, previous_output_root: str, new_output_root: str) -> bool:
        if self.worker.active_item():
            QMessageBox.warning(
                self,
                "Output Root Busy",
                "A document is processing right now. Wait until it finishes before changing the output root.",
            )
            self.config.output_root = previous_output_root
            self.output_root_input.setText(previous_output_root)
            save_config(self.config)
            return False

        new_db = Database(Path(new_output_root) / "ocr_workstation.sqlite3")
        old_db = self.db
        self.db = new_db
        self.worker.db = new_db
        self.worker.pipeline.db = new_db
        old_db.close()
        self._clear_selected_state()
        self.settings_log.append(f"Switched archive database to {new_output_root}")
        return True
