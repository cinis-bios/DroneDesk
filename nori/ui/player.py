"""The compact media player next to the drone.

One QMediaPlayer for local files lives here for the whole run, so switching the window between its modes
(mini / expanded / video / collapsed / hidden) never stops the music. External players (Yandex Music, Spotify,
browsers) are shown and controlled through Windows media sessions (nori/media/sessions.py).

Threading: everything here runs on the GUI thread. Voice tools call in through PlayerHub.call(), which hands the
function to this thread and waits for its answer."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QObject, QPoint, QPointF, QRect, QRectF, Qt, QTimer, QUrl,
                            QVariantAnimation, Signal, Slot)
from PySide6.QtGui import QAction, QActionGroup, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtMultimedia import QAudioBufferOutput, QAudioFormat, QAudioOutput, QMediaMetaData, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMenu,
                               QDialog, QMessageBox, QSlider, QToolButton, QVBoxLayout, QWidget)

from ..config import MediaConfig, data_dir
from ..i18n import T, localize
from ..media import library, sessions
from ..media.beat import BeatDetector
from ..media.queue import PlayQueue
from ..media.playlists import PlaylistError, PlaylistStore, error_message
from ..media.theme import accent_for

log = logging.getLogger("nori.player")

MODES = ("mini", "expanded", "video", "collapsed", "hidden")
WIDTH = 440
ICON_FONT = "Segoe Fluent Icons"
G = {  # Segoe Fluent Icons / MDL2 code points
    "play": "", "pause": "", "prev": "", "next": "", "shuffle": "",
    "repeat": "", "repeat1": "", "list": "", "video": "", "down": "", "up": "",
    "more": "", "volume": "", "music": "", "full": "", "folder": "",
}


def _fmt(seconds: float) -> str:
    seconds = int(max(0, seconds))
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class PlayerHub(QObject):
    """The way in from worker threads: call(fn) runs fn on the GUI thread and returns its result."""

    _invoke = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._invoke.connect(self._run, Qt.QueuedConnection)
        self.player: "MediaPlayer | None" = None

    @Slot(object)
    def _run(self, job) -> None:
        fn, box, done = job
        try:
            box["value"] = fn()
        except Exception as error:  # noqa: BLE001
            box["error"] = error
        done.set()

    def call(self, fn, timeout: float = 6.0):
        if threading.current_thread() is threading.main_thread():
            return fn()
        box: dict = {}
        done = threading.Event()
        self._invoke.emit((fn, box, done))
        if not done.wait(timeout):
            raise TimeoutError("player did not answer")
        if "error" in box:
            raise box["error"]
        return box.get("value")


class _SessionPoller(QObject):
    """Reads the Windows media sessions on a worker thread once a second; the result comes back as a signal."""

    updated = Signal(object, str)

    def __init__(self) -> None:
        super().__init__()
        self._busy = False
        self._thumb_for = ""

    def poll(self) -> None:
        if self._busy:
            return
        self._busy = True

        def work() -> None:
            try:
                found, current = sessions.snapshot(with_thumbnails=False)
                for s in found:  # a cover only when the track changed (reading it costs a round trip)
                    if s.status == sessions.PLAYING and f"{s.app_id}|{s.title}" != self._thumb_for:
                        full, _ = sessions.snapshot(with_thumbnails=True)
                        found = full
                        self._thumb_for = f"{s.app_id}|{s.title}"
                        break
                self.updated.emit(found, current)
            finally:
                self._busy = False

        threading.Thread(target=work, name="nori-media-sessions", daemon=True).start()


class IconButton(QToolButton):
    def __init__(self, glyph: str, tip: str, size: int = 30, big: bool = False) -> None:
        super().__init__()
        self.glyph, self.big, self.active = glyph, big, False
        self.setToolTip(tip)
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setAutoRaise(True)
        self.accent = QColor("#a35cff")

    def set_glyph(self, glyph: str) -> None:
        self.glyph = glyph
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        hover = self.underMouse()
        if self.big:
            glow = QColor(self.accent)
            glow.setAlpha(70 if hover else 45)
            p.setBrush(glow)
            p.setPen(QPen(self.accent, 2))
            p.drawEllipse(r)
        elif hover:
            p.setBrush(QColor(255, 255, 255, 22))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, 8, 8)
        font = QFont(ICON_FONT)
        font.setPixelSize(int(self.height() * (0.42 if self.big else 0.5)))
        p.setFont(font)
        color = QColor(self.accent) if self.active else QColor("#ffffff" if self.big else "#e6e2ff")
        if not self.isEnabled():
            color.setAlpha(90)
        p.setPen(color)
        p.drawText(self.rect(), Qt.AlignCenter, self.glyph)


class Cover(QLabel):
    def __init__(self, size: int) -> None:
        super().__init__()
        self.setFixedSize(size, size)
        self.image: QImage | None = None
        self.accent = QColor("#a35cff")

    def set_image(self, image: QImage | None) -> None:
        self.image = image if image is not None and not image.isNull() else None
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 10, 10)
        p.setClipPath(path)
        if self.image is not None:
            img = self.image.scaled(self.size() * self.devicePixelRatioF(), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawImage(QRectF(self.rect()), img, QRectF(0, 0, img.width(), img.height()))
        else:
            dark = QColor(self.accent).darker(400)
            p.fillRect(self.rect(), dark)
            font = QFont(ICON_FONT)
            font.setPixelSize(self.height() // 3)
            p.setFont(font)
            p.setPen(self.accent)
            p.drawText(self.rect(), Qt.AlignCenter, G["music"])


class MediaPlayer(QWidget):
    """The window and the local player in one: see the module docstring."""

    dance = Signal(bool, float)  # music is playing; the beat pulse 0..1 (0 when the source has no audio to read)
    track_changed = Signal(str)  # the title that plays now, once per change, while the drone listens along
    _dance_title = ""
    message = Signal(str)  # a short line for the bubble ("Нет файлов в папке")
    settings_changed = Signal()
    _playlist_result = Signal(object, object)

    def __init__(self, config: MediaConfig, avatar: QWidget, speaking=lambda: False, save=lambda: None) -> None:
        super().__init__(None)
        self.cfg = config
        self.avatar = avatar
        self.speaking = speaking
        self.save_settings = save
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.NoDropShadowWindowHint
                            | (Qt.WindowStaysOnTopHint if config.always_on_top else Qt.WindowType(0)))
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("DroneDesk — плеер")
        self._accent = QColor(accent_for("uzi"))
        self._accent_anim = QVariantAnimation(self, duration=450, easingCurve=QEasingCurve.InOutCubic)
        self._accent_anim.valueChanged.connect(self._set_accent)

        # -------------------------------------------------------------- state
        self.albums: list[library.Album] = []
        self.album: library.Album | None = None
        self.playlists = PlaylistStore(data_dir() / "playlists.json")
        self._playlist_busy = False
        self._player_closed = False
        self._playlist_result.connect(self._playlist_finished)
        self.queue = PlayQueue(shuffle=config.shuffle, repeat=config.repeat)
        self.track: library.Track | None = None
        self.sessions: list[sessions.SessionInfo] = []
        self.current_app = ""
        self.last_external = ""
        self.last_used = "local"  # "local" or an external app id: what "продолжи" resumes
        self.external: sessions.SessionInfo | None = None
        self.prev_mode = config.mode if config.mode not in ("collapsed", "hidden") else "mini"
        self.mode = "mini"
        self._duck = 1.0
        self._external_ducked = False
        self._drag: QPoint | None = None
        self._dragged = False
        self._last_hover = time.time()
        self._resume_pos = 0
        self._auto_video = False
        self._external_thumb_key = ""
        self._shuffle_busy = False
        self.beat = BeatDetector()
        self.library_ready = threading.Event()  # set when a scan of the folders has finished
        self.on_library = None  # set by the application: (albums) after every scan (the artists become known names)

        # ------------------------------------------------------- local player
        self.audio = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio)
        self.player.positionChanged.connect(self._on_position)
        self.player.durationChanged.connect(lambda _d: self._on_position(self.player.position()))
        self.player.playbackStateChanged.connect(lambda _s: self._refresh())
        self.player.mediaStatusChanged.connect(self._on_status)
        self.player.metaDataChanged.connect(self._on_meta)
        self.player.errorOccurred.connect(lambda _e, text: self._on_error(text))
        try:
            fmt = QAudioFormat()
            fmt.setSampleFormat(QAudioFormat.Float)
            fmt.setChannelCount(1)
            fmt.setSampleRate(22050)
            self.buffers = QAudioBufferOutput(fmt, self)
            self.buffers.audioBufferReceived.connect(self._on_buffer)
            self.player.setAudioBufferOutput(self.buffers)
        except Exception as error:  # noqa: BLE001 - the beat is a nicety
            log.info("no audio buffer output: %s", error)

        self._build()
        self.video = QVideoWidget(self.video_box)
        self.video_box.layout().addWidget(self.video)
        self.player.setVideoOutput(self.video)
        self.set_volume(config.volume)

        self.poller = _SessionPoller()
        self.poller.updated.connect(self._on_sessions)
        self.poll_timer = QTimer(self, interval=1500, timeout=self._poll)
        if config.show_external:
            self.poll_timer.start()
            QTimer.singleShot(500, self._poll)
        self.tick = QTimer(self, interval=80, timeout=self._on_tick)
        self.tick.start()
        self.save_timer = QTimer(self, interval=5000, timeout=self.save_state)
        self.save_timer.start()

        self.rescan(initial=True)
        self.set_mode(config.mode if config.mode in MODES else "mini", remember=False)

    # =============================================================== UI build

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        # collapsed pill
        self.pill = QWidget()
        pl = QHBoxLayout(self.pill)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(6)
        self.pill_icon = IconButton(G["music"], "Развернуть плеер", 28)
        self.pill_play = IconButton(G["play"], "Пауза / играть", 30, big=True)
        self.pill_title = QLabel()
        self.pill_title.setFixedWidth(130)
        self.pill_up = IconButton(G["up"], "Развернуть", 26)
        for w in (self.pill_icon, self.pill_play, self.pill_title, self.pill_up):
            pl.addWidget(w)
        self.pill_icon.clicked.connect(lambda: self.set_mode(self.prev_mode))
        self.pill_up.clicked.connect(lambda: self.set_mode(self.prev_mode))
        self.pill_play.clicked.connect(self.toggle)
        root.addWidget(self.pill)

        # video area
        self.video_box = QWidget()
        vl = QVBoxLayout(self.video_box)
        vl.setContentsMargins(0, 0, 0, 0)
        self.video_box.setFixedHeight(int((WIDTH - 28) * 9 / 16))
        root.addWidget(self.video_box)

        # main row
        self.main = QWidget()
        ml = QHBoxLayout(self.main)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(12)
        self.cover = Cover(92)
        ml.addWidget(self.cover)
        col = QVBoxLayout()
        col.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(4)
        self.title = QLabel("DroneDesk")
        self.title.setObjectName("title")
        self.badge = QLabel("")
        self.badge.setObjectName("badge")
        self.more = IconButton(G["more"], "Источник и настройки", 26)
        self.more.clicked.connect(self._menu)
        top.addWidget(self.title, 1)
        top.addWidget(self.badge)
        top.addWidget(self.more)
        col.addLayout(top)
        self.sub = QLabel("")
        self.sub.setObjectName("sub")
        col.addWidget(self.sub)
        self.progress = QSlider(Qt.Horizontal)
        self.progress.setRange(0, 1000)
        self.progress.sliderReleased.connect(self._seek_from_slider)
        col.addWidget(self.progress)
        times = QHBoxLayout()
        self.t_pos, self.t_end = QLabel("0:00"), QLabel("0:00")
        self.t_pos.setObjectName("time")
        self.t_end.setObjectName("time")
        times.addWidget(self.t_pos)
        times.addStretch(1)
        times.addWidget(self.t_end)
        col.addLayout(times)
        buttons = QHBoxLayout()
        buttons.setSpacing(2)
        self.b_shuffle = IconButton(G["shuffle"], "Перемешать")
        self.b_prev = IconButton(G["prev"], "Предыдущий")
        self.b_play = IconButton(G["play"], "Пауза / играть", 40, big=True)
        self.b_next = IconButton(G["next"], "Следующий")
        self.b_repeat = IconButton(G["repeat"], "Повтор: выкл / всё / один")
        self.b_list = IconButton(G["list"], "Плейлист")
        self.b_video = IconButton(G["video"], "Видео")
        self.b_collapse = IconButton(G["down"], "Свернуть в кнопку")
        for w in (self.b_shuffle, self.b_prev, self.b_play, self.b_next, self.b_repeat):
            buttons.addWidget(w)
        buttons.addStretch(1)
        for w in (self.b_list, self.b_video, self.b_collapse):
            buttons.addWidget(w)
        self.b_shuffle.clicked.connect(self._toggle_shuffle)
        self.b_prev.clicked.connect(self.previous)
        self.b_play.clicked.connect(self.toggle)
        self.b_next.clicked.connect(self.next)
        self.b_repeat.clicked.connect(self.cycle_repeat)
        self.b_list.clicked.connect(lambda: self.set_mode("mini" if self.mode == "expanded" else "expanded"))
        self.b_video.clicked.connect(lambda: self.set_mode("mini" if self.mode == "video" else "video"))
        self.b_collapse.clicked.connect(lambda: self.set_mode("collapsed"))
        col.addLayout(buttons)
        ml.addLayout(col, 1)
        root.addWidget(self.main)

        # expanded: album row, playlist, volume
        self.extra = QWidget()
        el = QVBoxLayout(self.extra)
        el.setContentsMargins(0, 0, 0, 0)
        el.setSpacing(6)
        head = QHBoxLayout()
        self.b_folder = IconButton(G["folder"], T("Альбомы, плейлисты и папки", "Albums, playlists and folders"), 26)
        self.b_folder.clicked.connect(self._album_menu)
        self.album_label = QLabel("")
        self.album_label.setObjectName("sub")
        head.addWidget(self.b_folder)
        head.addWidget(self.album_label, 1)
        el.addLayout(head)
        self.playlist = QListWidget()
        self.playlist.setFixedHeight(170)
        self.playlist.itemActivated.connect(lambda item: self.play_index(item.data(Qt.UserRole)))
        self.playlist.itemClicked.connect(lambda item: self.play_index(item.data(Qt.UserRole)))
        el.addWidget(self.playlist)
        vol = QHBoxLayout()
        self.b_vol = IconButton(G["volume"], "Громкость плеера (не Windows)", 26)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.valueChanged.connect(self.set_volume)
        vol.addWidget(self.b_vol)
        vol.addWidget(self.vol, 1)
        el.addLayout(vol)
        root.addWidget(self.extra)
        self._restyle()

    def _restyle(self) -> None:
        a = self._accent.name()
        self.setStyleSheet(f"""
            QLabel {{ color: #f2f0ff; font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 12px; }}
            QLabel#title {{ font-size: 15px; font-weight: 600; }}
            QLabel#sub {{ color: #a7a2c4; font-size: 12px; }}
            QLabel#time {{ color: #a7a2c4; font-size: 11px; }}
            QLabel#badge {{ color: {a}; font-size: 11px; }}
            QSlider::groove:horizontal {{ height: 4px; background: rgba(255,255,255,40); border-radius: 2px; }}
            QSlider::sub-page:horizontal {{ background: {a}; border-radius: 2px; }}
            QSlider::handle:horizontal {{ background: {a}; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }}
            QListWidget {{ background: transparent; border: none; color: #e6e2ff; font-size: 12px; outline: none; }}
            QListWidget::item {{ padding: 5px 8px; border-radius: 6px; }}
            QListWidget::item:selected {{ background: rgba(255,255,255,26); color: #ffffff; }}
            QListWidget::item:hover {{ background: rgba(255,255,255,14); }}
            QScrollBar:vertical {{ width: 4px; background: transparent; }}
            QScrollBar::handle:vertical {{ background: {a}; border-radius: 2px; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
        """)
        for w in self.findChildren(IconButton):
            w.accent = QColor(self._accent)
            w.update()
        self.cover.accent = QColor(self._accent)
        self.cover.update()
        self.update()

    def set_character(self, character_id: str, animate: bool = True) -> None:
        target = QColor(accent_for(character_id, self.cfg.nori_accent))
        if not animate or not self.isVisible():
            self._set_accent(target)
            return
        self._accent_anim.stop()
        self._accent_anim.setStartValue(QColor(self._accent))
        self._accent_anim.setEndValue(target)
        self._accent_anim.start()

    def _set_accent(self, color) -> None:
        self._accent = QColor(color)
        self._restyle()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        radius = r.height() / 2 if self.mode == "collapsed" else 18
        for i, alpha in ((3, 18), (2, 30), (1, 55)):  # a soft accent glow round the edge
            glow = QColor(self._accent)
            glow.setAlpha(alpha)
            p.setPen(QPen(glow, i * 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, radius, radius)
        p.setPen(QPen(QColor(self._accent).lighter(110), 1.2))
        p.setBrush(QColor(18, 15, 36, 236))
        p.drawRoundedRect(r, radius, radius)

    # ================================================================ modes

    def set_mode(self, mode: str, remember: bool = True) -> None:
        if mode not in MODES:
            return
        if mode in ("mini", "expanded", "video"):
            self.prev_mode = mode
        self.mode = mode
        if remember:
            self.cfg.mode = mode
            self.save_settings()
        collapsed = mode == "collapsed"
        self.pill.setVisible(collapsed)
        self.main.setVisible(not collapsed)
        self.extra.setVisible(mode == "expanded")
        self.video_box.setVisible(mode == "video")
        self.b_list.active = mode == "expanded"
        self.b_video.active = mode == "video"
        layout = self.layout()
        layout.setContentsMargins(*((10, 6, 10, 6) if collapsed else (14, 12, 14, 12)))
        if mode == "hidden":
            self.hide()
            return
        width = 230 if collapsed else WIDTH
        self.setFixedWidth(width)
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self.adjustSize()
        self.setFixedHeight(self.sizeHint().height())
        self.follow_avatar()
        self.show()
        self._last_hover = time.time()
        self._refresh()

    def show_player(self) -> None:
        self.set_mode(self.prev_mode if self.mode in ("hidden", "collapsed") else self.mode)

    def follow_avatar(self) -> None:
        """Left of the drone, bottoms aligned; kept on the drone's own screen (DPI and monitors come from Qt)."""
        if self.cfg.placement == "manual" and self.cfg.x is not None and self.cfg.y is not None:
            pos = QPoint(self.cfg.x, self.cfg.y)
        else:
            a = self.avatar.frameGeometry()
            # beside the desk: the room a tail takes under it is part of her window, not of where she stands
            pos = QPoint(a.left() - self.width() - 4, a.bottom() - getattr(self.avatar, "below", 0) - self.height() - 6)
        screen = QApplication.screenAt(self.avatar.frameGeometry().center()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        x = max(area.left(), min(pos.x(), area.right() - self.width() + 1))
        y = max(area.top(), min(pos.y(), area.bottom() - self.height() + 1))
        self.move(x, y)

    def set_on_top(self, on: bool) -> None:
        self.cfg.always_on_top = on
        visible = self.isVisible()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
        if visible:
            self.show()
        self.save_settings()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._dragged = False
        elif event.button() == Qt.RightButton:
            self._menu(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            target = event.globalPosition().toPoint() - self._drag
            if (target - self.pos()).manhattanLength() > 3:
                self._dragged = True
                self.move(target)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag is not None and self._dragged:
            self.cfg.placement, self.cfg.x, self.cfg.y = "manual", self.x(), self.y()
            self.save_settings()
        elif self._drag is not None and self.mode == "collapsed":
            self.set_mode(self.prev_mode)
        self._drag = None

    def enterEvent(self, _event) -> None:  # noqa: N802
        self._last_hover = time.time()

    def _menu(self, at: QPoint | None = None) -> None:
        menu = QMenu(self)
        src = menu.addMenu("Источник")
        group = QActionGroup(menu)
        for key, label in (("auto", "Авто (что играет)"), ("local", "Мои файлы"), ("yandex", "Яндекс Музыка"),
                           ("spotify", "Spotify"), ("browser", "Браузер")):
            act = src.addAction(label)
            act.setCheckable(True)
            act.setChecked(self.cfg.source == key)
            group.addAction(act)
            act.triggered.connect(lambda _c=False, k=key: self.set_source(k))
        menu.addAction("Выбрать папку с музыкой…", self._pick_folder)
        menu.addAction("Обновить медиатеку", self.rescan)
        self._fill_playlist_menu(menu.addMenu(T("Плейлисты", "Playlists")))
        menu.addSeparator()
        for label, attr, fn in (("Поверх всех окон", "always_on_top", self.set_on_top),
                                ("Следовать за аватаркой", None, None),
                                ("Автоскрытие", "auto_hide", None),
                                ("Танцы под музыку", "dance", None)):
            act = menu.addAction(label)
            act.setCheckable(True)
            if attr is None:
                act.setChecked(self.cfg.placement == "follow")
                act.triggered.connect(self._toggle_follow)
            else:
                act.setChecked(bool(getattr(self.cfg, attr)))
                act.triggered.connect(fn if fn else (lambda c, a=attr: (setattr(self.cfg, a, c), self.save_settings())))
        menu.addSeparator()
        menu.addAction("Свернуть в кнопку", lambda: self.set_mode("collapsed"))
        menu.addAction("Скрыть плеер (музыка играет)", lambda: self.set_mode("hidden"))
        menu.popup(at or self.more.mapToGlobal(QPoint(0, self.more.height())))

    def _toggle_follow(self, on: bool) -> None:
        self.cfg.placement = "follow" if on else "manual"
        if not on:
            self.cfg.x, self.cfg.y = self.x(), self.y()
        self.save_settings()
        self.follow_avatar()

    def _album_menu(self) -> None:
        menu = QMenu(self)
        self._fill_playlist_menu(menu.addMenu(T("Плейлисты", "Playlists")))
        menu.addSeparator()
        if not self.albums:
            menu.addAction("Нет музыки в папках — выбрать папку…", self._pick_folder)
        for album in self.albums[:60]:
            act = menu.addAction(f"{album.label}  ({len(album.tracks)})")
            act.triggered.connect(lambda _c=False, a=album: self.play_album(a))
        menu.addSeparator()
        menu.addAction("Добавить папку…", self._pick_folder)
        menu.popup(self.b_folder.mapToGlobal(QPoint(0, self.b_folder.height())))

    def _fill_playlist_menu(self, menu: QMenu) -> None:
        create = menu.addAction(T("Новый плейлист…", "New playlist…"), lambda: self._edit_playlist())
        create.setEnabled(not self.playlists.load_error and self.library_ready.is_set() and not self._playlist_busy)
        save = menu.addAction(T("Сохранить текущую очередь…", "Save current queue…"),
                              lambda: self._edit_playlist(from_queue=True))
        save.setEnabled(not self.playlists.load_error and self.album is not None and self._showing_local() and not self._playlist_busy)
        if self.playlists.load_error:
            menu.addAction(localize(error_message(PlaylistError("unreadable")))).setEnabled(False)
            return
        menu.addSeparator()
        for item in self.playlists.items:
            sub = menu.addMenu(f"{item.name} ({len(item.paths)})")
            sub.addAction(T("Включить", "Play"), lambda _c=False, ident=item.id: self._play_saved(ident))
            add = sub.addAction(T("Добавить текущую песню", "Add current song"),
                                lambda _c=False, ident=item.id: self._add_current_to_playlist(ident))
            add.setEnabled(self.track is not None and self._showing_local())
            edit = sub.addAction(T("Изменить…", "Edit…"), lambda _c=False, ident=item.id: self._edit_playlist(ident))
            edit.setEnabled(self.library_ready.is_set())
            sub.addAction(T("Удалить плейлист…", "Delete playlist…"),
                          lambda _c=False, ident=item.id: self._delete_playlist(ident))
        if not self.playlists.items:
            menu.addAction(T("Пока нет сохранённых плейлистов", "No saved playlists yet")).setEnabled(False)

    def _edit_playlist(self, ident: str = "", from_queue: bool = False) -> None:
        from .playlist_editor import PlaylistEditor

        item = self.playlists.get(ident) if ident else None
        if ident and item is None:
            return
        paths = item.paths if item else ()
        if from_queue and self.album:
            paths = tuple(self.album.tracks[i].path for i in self.queue.order)
        dialog = PlaylistEditor(self, item.name if item else "", paths, self.albums)
        try:
            if dialog.exec() == QDialog.Accepted:
                name, selected = dialog.name.text(), dialog.paths()

                def save():
                    return (self.playlists.update(item.id, name=name, paths=selected) if item else
                            self.playlists.create(name, selected))

                def done(saved):
                    if self.album and self.album.folder == f"playlist:{saved.id}":
                        self.album.name = saved.name  # current playback keeps its queue snapshot
                        self.album_label.setText(saved.name)
                    self.message.emit(T("Плейлист сохранён.", "Playlist saved."))

                self._playlist_job(save, done)
        finally:
            dialog.deleteLater()

    def _add_current_to_playlist(self, ident: str) -> None:
        item = self.playlists.get(ident)
        if not item or not self.track or not self._showing_local():
            return
        paths = (*item.paths, self.track.path)
        self._playlist_job(lambda: self.playlists.update(ident, paths=paths),
                           lambda _item: self.message.emit(T("Песня добавлена в плейлист.", "Song added to playlist.")))

    def _delete_playlist(self, ident: str) -> None:
        item = self.playlists.get(ident)
        if item is None:
            return
        answer = QMessageBox.question(self, T("Удалить плейлист", "Delete playlist"),
                                      T(f"Удалить «{item.name}»? Медиафайлы останутся на месте.",
                                        f"Delete “{item.name}”? Your media files will be kept."),
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self._playlist_job(lambda: self.playlists.delete(ident), lambda _result: None)

    def _playlist_job(self, fn, done) -> None:
        """At most one UI playlist job; disk work never holds the Qt thread or builds up a queue."""
        if self._player_closed:
            return
        if self._playlist_busy:
            self.message.emit(T("Дождись завершения работы с плейлистом.", "Wait for the playlist operation to finish."))
            return
        self._playlist_busy = True

        def work():
            try:
                result = fn()
            except Exception as error:  # noqa: BLE001 - returned to the Qt thread
                result = error
            try:
                self._playlist_result.emit(done, result)
            except RuntimeError:  # the player was destroyed while the disk operation finished
                pass

        threading.Thread(target=work, name="nori-playlist", daemon=True).start()

    def _playlist_finished(self, done, result) -> None:
        self._playlist_busy = False
        if self._player_closed:
            return
        if isinstance(result, PlaylistError):
            self.message.emit(localize(error_message(result)))
        elif isinstance(result, Exception):
            log.warning("playlist operation failed: %s", type(result).__name__)
            self.message.emit(localize(error_message(PlaylistError("unknown"))))
        else:
            done(result)

    def _play_saved(self, ident: str) -> None:
        item = self.playlists.get(ident)
        if item is None:
            return
        if not self.library_ready.is_set():
            self.message.emit(T("Ещё читаю папки с музыкой.", "Still reading your music folders."))
            return
        albums = list(self.albums)

        def ready(result):
            album, missing = result
            if not album.tracks:
                self.message.emit(T("В плейлисте нет доступных файлов.", "No available files in this playlist."))
                return
            self.play_album(album)
            self.show_player()
            if missing:
                self.message.emit(T(f"Пропущено недоступных файлов: {missing}.", f"Skipped unavailable files: {missing}."))

        self._playlist_job(lambda: item.resolve(albums), ready)

    def _pick_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Папка с музыкой", str(Path.home() / "Music"))
        if folder and folder not in self.cfg.folders:
            self.cfg.folders.append(folder)
            self.save_settings()
            self.rescan()

    # ============================================================== library

    def folders(self) -> list[str]:
        return list(self.cfg.folders) or library.default_folders()

    def rescan(self, initial: bool = False) -> None:
        folders, video = self.folders(), self.cfg.include_video
        self.library_ready.clear()

        def work() -> None:
            found = library.scan(folders, include_video=video)
            hub_call(lambda: self._library_ready(found, initial))

        threading.Thread(target=work, name="nori-media-scan", daemon=True).start()

    def _library_ready(self, albums: list[library.Album], initial: bool) -> None:
        self.albums = albums
        self.library_ready.set()
        log.info("media library: %d albums, %d tracks", len(albums), sum(len(a.tracks) for a in albums))
        if self.on_library is not None:
            try:
                self.on_library(albums)
            except Exception:  # noqa: BLE001 - the names are a hint for recognition; the player works without them
                log.exception("library listener failed")
        if initial and self.cfg.resume:
            self._restore_state()
        elif self.album is None and albums:
            self._load_album(albums[0], 0, play=False)
        self._refresh()

    def find_album(self, spoken: str) -> library.Album | None:
        return library.find_album(self.albums, spoken)

    # ============================================================ local play

    def _load_album(self, album: library.Album, start: int = 0, play: bool = True, position_ms: int = 0) -> None:
        self.album = album
        self.queue.load(len(album.tracks), start)
        self.playlist.clear()
        for i, t in enumerate(album.tracks):
            item = QListWidgetItem(f"{i + 1:02d}   {t.title}" + ("   ▶ видео" if t.video else ""))
            item.setData(Qt.UserRole, i)
            self.playlist.addItem(item)
        self.album_label.setText(album.label)
        self._open(self.queue.current, play, position_ms)

    def _open(self, index: int | None, play: bool = True, position_ms: int = 0) -> None:
        if self.album is None or index is None:
            return
        self.track = self.album.tracks[index]
        self.playlist.setCurrentRow(index)
        self._resume_pos = position_ms
        self.cover.set_image(QImage(self.album.cover) if self.album.cover else None)
        self.player.setSource(QUrl.fromLocalFile(self.track.path))
        if self.track.video and self.mode in ("mini", "expanded"):
            self._auto_video = True
            self.set_mode("video", remember=False)
        elif not self.track.video and self._auto_video and self.mode == "video":
            self._auto_video = False
            self.set_mode("mini", remember=False)
        if play:
            self.last_used = "local"
            self.player.play()
        self._refresh()

    def play_album(self, album: library.Album, start: int = 0) -> None:
        self._pause_external()
        self.cfg.source = "local" if self.cfg.source != "auto" else "auto"
        self._load_album(album, start, play=True)

    def play_index(self, index) -> None:
        if self.album is None or index is None:
            return
        self._pause_external()
        self.queue.jump(int(index))
        self._open(int(index))

    def play_library(self) -> bool:
        if self.album is None and self.albums:
            self._load_album(self.albums[0], 0, play=False)
        if self.album is None:
            return False
        self._pause_external()
        self.last_used = "local"
        self.player.play()
        return True

    def _on_status(self, status) -> None:
        if status == QMediaPlayer.LoadedMedia and self._resume_pos:
            self.player.setPosition(self._resume_pos)
            self._resume_pos = 0
        if status == QMediaPlayer.EndOfMedia:
            nxt = self.queue.next(auto=True)
            if nxt is None:
                self.player.stop()
            else:
                self._open(nxt)

    def _on_error(self, text: str) -> None:
        log.warning("player error on %s: %s", self.track.path if self.track else "?", text)
        self.message.emit("Не получилось открыть этот файл.")

    def _on_meta(self) -> None:
        md = self.player.metaData()
        title = md.stringValue(QMediaMetaData.Title)
        artist = md.stringValue(QMediaMetaData.ContributingArtist) or md.stringValue(QMediaMetaData.AlbumArtist)
        album = md.stringValue(QMediaMetaData.AlbumTitle)
        if self.track is not None:
            if title:
                self.track.title = title
            if artist:
                self.track.artist = artist
            if album:
                self.track.album = album
        image = md.value(QMediaMetaData.CoverArtImage) or md.value(QMediaMetaData.ThumbnailImage)
        if isinstance(image, QImage) and not image.isNull():
            self.cover.set_image(image)
        self._refresh()

    def _on_position(self, ms: int) -> None:
        if self._showing_local():
            self._show_progress(ms / 1000, self.player.duration() / 1000)

    def _show_progress(self, pos: float, end: float) -> None:
        if not self.progress.isSliderDown():
            self.progress.setValue(int(1000 * pos / end) if end > 0 else 0)
        self.t_pos.setText(_fmt(pos))
        self.t_end.setText(_fmt(end))

    def _seek_from_slider(self) -> None:
        frac = self.progress.value() / 1000
        if self._showing_local():
            self.player.setPosition(int(self.player.duration() * frac))
        else:
            ext = self._chosen_external()
            if ext is None or not ext.can_seek or ext.duration <= 0:
                return
            app, at = ext.app_id, ext.duration * frac
            threading.Thread(target=lambda: sessions.control(app, "seek", at), daemon=True).start()

    def _on_buffer(self, buffer) -> None:
        try:
            import numpy as np

            data = np.frombuffer(memoryview(buffer.constData()), dtype=np.float32)
            if data.size:
                self.beat.feed(float(np.mean(data * data)), time.monotonic())
        except Exception:  # noqa: BLE001
            pass

    # ========================================================= sources / control

    def local_playing(self) -> bool:
        return self.player.playbackState() == QMediaPlayer.PlayingState

    def _showing_local(self) -> bool:
        if self.cfg.source == "local":
            return True
        if self.cfg.source != "auto":
            return False  # an absent explicit external source must not quietly control the local queue
        if self.local_playing():
            return True
        ext = self._chosen_external()
        if ext is not None and ext.status == sessions.PLAYING:
            return False
        if self.cfg.source not in ("auto", "local") and ext is not None:
            return False
        return self.last_used == "local" or ext is None

    def _chosen_external(self) -> sessions.SessionInfo | None:
        if not self.cfg.show_external:
            return None
        explicit = self.cfg.source if self.cfg.source not in ("auto", "local") else ""
        found = sessions.choose(self.sessions, explicit, self.last_external, self.current_app)
        if explicit and found is not None and not sessions.matches(found, explicit):
            return None
        return found

    def owns_control(self) -> bool:
        """Local files are what a voice command means: playing now, or the last thing used and nothing else plays."""
        return self.album is not None and self._showing_local()

    def set_source(self, source: str) -> None:
        self.cfg.source = source
        self.save_settings()
        if source not in ("auto", "local"):
            self.player.pause()
        self._refresh()

    def _pause_external(self) -> None:
        for s in self.sessions:
            if s.status == sessions.PLAYING:
                app = s.app_id
                threading.Thread(target=lambda a=app: sessions.control(a, "pause"), daemon=True).start()

    def _external_action(self, action: str) -> bool:
        ext = self._chosen_external()
        if ext is None:
            return False
        if action in ("play", "toggle") and self.local_playing():
            self.player.pause()
        self.last_used = self.last_external = ext.app_id
        app = ext.app_id
        threading.Thread(target=lambda: (sessions.control(app, action), self._poll()), daemon=True).start()
        if action in ("play", "pause", "toggle"):  # show the change at once, the next poll confirms it
            ext.status = {"play": sessions.PLAYING, "pause": sessions.PAUSED}.get(
                action, sessions.PAUSED if ext.status == sessions.PLAYING else sessions.PLAYING)
            self._refresh()
        return True

    def toggle(self) -> None:
        if self._showing_local():
            if self.local_playing():
                self.player.pause()
            else:
                self.play_library()
        else:
            self._external_action("toggle")
        self.save_state()

    def play(self) -> bool:
        if self._showing_local():
            return self.play_library()
        return self._external_action("play")

    def pause(self) -> bool:
        if self.local_playing():
            self.player.pause()
            self.save_state()
            return True
        return self._external_action("pause")

    def next(self) -> None:
        if self._showing_local():
            self._open(self.queue.next(), play=True)
        else:
            self._external_action("next")

    def previous(self) -> None:
        if self._showing_local():
            if self.player.position() > 4000:
                self.player.setPosition(0)
            else:
                self._open(self.queue.previous(), play=True)
        else:
            self._external_action("previous")

    def seek(self, seconds: float, relative: bool = False) -> float:
        pos = self.player.position() / 1000
        target = max(0.0, pos + seconds if relative else seconds)
        end = self.player.duration() / 1000
        if end > 0:
            target = min(target, end - 1)
        self.player.setPosition(int(target * 1000))
        return target

    def set_shuffle(self, on: bool) -> None:
        self.queue.set_shuffle(on)
        self.cfg.shuffle = on
        self.save_settings()
        self._refresh()

    def _toggle_shuffle(self) -> None:
        if self._showing_local():
            self.set_shuffle(not self.queue.shuffle)
            return
        ext = self._chosen_external()
        if ext is None or not ext.can_shuffle or self._shuffle_busy:
            return
        self._shuffle_busy = True
        self.b_shuffle.setEnabled(False)
        app, on = ext.app_id, not ext.shuffle

        def finished(ok):
            self._shuffle_busy = False
            current = self._chosen_external()
            if ok and current is not None and current.app_id == app:
                current.shuffle = on
            elif not ok:
                self.message.emit(T("Этот плеер не даёт менять перемешивание.", "This player doesn't allow changing shuffle."))
            self._refresh()

        def work():
            ok = sessions.set_shuffle(app, on)
            hub_call(lambda: finished(ok))

        threading.Thread(target=work, name="nori-media-shuffle", daemon=True).start()

    def cycle_repeat(self, mode: str | None = None) -> str:
        if mode in ("off", "all", "one"):
            self.queue.repeat = mode
        else:
            self.queue.cycle_repeat()
        self.cfg.repeat = self.queue.repeat
        self.save_settings()
        self._refresh()
        return self.queue.repeat

    def set_volume(self, value) -> None:
        self.cfg.volume = int(value)
        if self.vol.value() != int(value):
            self.vol.setValue(int(value))
        self._apply_volume()

    def _apply_volume(self) -> None:
        self.audio.setVolume(self.cfg.volume / 100 * self._duck)

    def now_playing(self) -> tuple[str, str, str] | None:
        """(title, artist, where) of what plays now, or None."""
        if self.local_playing() and self.track is not None:
            return self.track.title, self.track.artist, "мои файлы"
        ext = self._chosen_external()
        if ext is not None and ext.title and ext.status == sessions.PLAYING:
            return ext.title, ext.artist, ext.name
        if self.track is not None and self._showing_local():
            return self.track.title, self.track.artist, "мои файлы (на паузе)"
        return None

    # ============================================================ polling

    def _poll(self) -> None:
        if self.cfg.show_external:
            self.poller.poll()

    def _on_sessions(self, found, current: str) -> None:
        old = {s.app_id: s for s in self.sessions}
        for s in found:  # keep the cover read on an earlier poll
            if not s.thumbnail and s.app_id in old and old[s.app_id].title == s.title:
                s.thumbnail = old[s.app_id].thumbnail
        self.sessions, self.current_app = found, current
        playing = next((s for s in found if s.status == sessions.PLAYING), None)
        if playing is not None:
            self.last_external = playing.app_id
            if not self.local_playing():
                self.last_used = playing.app_id
        self._refresh()

    def _on_tick(self) -> None:
        # ducking: her voice over the music, never the Windows volume
        target = (self.cfg.duck_level / 100) if (self.cfg.duck and self.speaking()) else 1.0
        if abs(target - self._duck) > 0.01:
            self._duck += (target - self._duck) * (0.35 if target < self._duck else 0.12)
            self._apply_volume()
        if self.cfg.duck_external:
            ext = self._chosen_external()
            want = self.speaking() and ext is not None and ext.status == sessions.PLAYING
            if want and not self._external_ducked:
                self._external_ducked = True
                self._ducker().duck(ext.app_id, self.cfg.duck_level / 100)
            elif not want and self._external_ducked:
                self._external_ducked = False
                self._ducker().restore()
        # the drone listens along
        local = self.local_playing()
        ext = self._chosen_external()
        external = ext is not None and ext.status == sessions.PLAYING
        on = self.cfg.dance and (local or external)
        self.dance.emit(on, self.beat.pulse(time.monotonic()) if local else 0.0)
        if on:  # which title she is listening to: the avatar notices a new one
            title = (self.track.title if local and self.track is not None else ext.title if external else "") or ""
            if title and title != self._dance_title:
                self._dance_title = title
                self.track_changed.emit(title)
        else:
            self._dance_title = ""
        # auto-hide to the small button
        if (self.cfg.auto_hide and self.mode in ("mini", "expanded") and not self.underMouse()
                and time.time() - self._last_hover > self.cfg.auto_hide_s):
            self.set_mode("collapsed", remember=False)
        if self.underMouse():
            self._last_hover = time.time()

    def _ducker(self) -> sessions.ExternalDucker:
        if not hasattr(self, "_ducker_obj"):
            self._ducker_obj = sessions.ExternalDucker()
        return self._ducker_obj

    # ============================================================ display

    def _refresh(self) -> None:
        local = self._showing_local()
        if local:
            t = self.track
            playing = self.local_playing()
            self.title.setText(_elide(self.title, t.title if t else "Нет музыки"))
            if t is None:
                sub = "Выберите папку: … → Выбрать папку"
            else:
                sub = " · ".join(x for x in (t.artist, t.album or (self.album.name if self.album else "")) if x)
            self.sub.setText(_elide(self.sub, sub))
            self.badge.setText("")
            self.b_shuffle.setEnabled(True)
            self.b_repeat.setEnabled(True)
            self.b_shuffle.active = self.queue.shuffle
            self.b_repeat.active = self.queue.repeat != "off"
            self.b_repeat.set_glyph(G["repeat1"] if self.queue.repeat == "one" else G["repeat"])
        else:
            ext = self._chosen_external()
            playing = ext is not None and ext.status == sessions.PLAYING
            self.title.setText(_elide(self.title, (ext.title if ext else "") or "Ничего не играет"))
            self.sub.setText(_elide(self.sub, " · ".join(x for x in ((ext.artist, ext.album) if ext else ()) if x)))
            self.badge.setText(f"{ext.name} · обнаружено" if ext else "")
            self.b_shuffle.setEnabled(ext is not None and ext.can_shuffle and not self._shuffle_busy)
            self.b_shuffle.active = ext.shuffle if ext is not None else False
            self.b_repeat.setEnabled(False)
            self.b_repeat.active = False
            self.b_repeat.set_glyph(G["repeat"])
            if ext is not None:
                key = f"{ext.app_id}|{ext.title}|{len(ext.thumbnail)}"
                if key != self._external_thumb_key:
                    self._external_thumb_key = key
                    img = QImage.fromData(ext.thumbnail) if ext.thumbnail else None
                    self.cover.set_image(img)
                self._show_progress(ext.position, ext.duration)
            else:
                self.cover.set_image(None)
                self._external_thumb_key = ""
                self._show_progress(0, 0)
        self.progress.setEnabled((self.player.duration() > 0) if local else
                                 (ext is not None and ext.can_seek and ext.duration > 0))
        glyph = G["pause"] if playing else G["play"]
        self.b_play.set_glyph(glyph)
        self.pill_play.set_glyph(glyph)
        self.pill_title.setText(_elide(self.pill_title, self.title.text()))
        self.b_video.setEnabled(local)

    # ============================================================ persistence

    def _state_path(self) -> Path:
        return data_dir() / "media_state.json"

    def save_state(self) -> None:
        if self.track is None or self.album is None:
            return
        state = {"album": self.album.folder, "track": self.track.path, "position_ms": int(self.player.position()),
                 "last_used": "local" if self.last_used == "local" else "external"}
        try:
            tmp = self._state_path().with_suffix(".tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self._state_path())
        except OSError as error:
            log.info("saving player state failed: %s", error)

    def _restore_state(self) -> None:
        try:
            state = json.loads(self._state_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        if not isinstance(state, dict):
            state = {}
        folder = state.get("album", "")
        if not isinstance(folder, str):
            folder = ""
        album = next((a for a in self.albums if os.path.normcase(a.folder) == os.path.normcase(folder)), None)
        if isinstance(folder, str) and folder.startswith("playlist:"):
            saved = self.playlists.get(folder.removeprefix("playlist:"))
            if saved:
                resolved, _missing = saved.resolve(self.albums)
                album = resolved if resolved.tracks else None
        if album is None:
            if self.albums:
                self._load_album(self.albums[0], 0, play=False)
            return
        track = state.get("track", "")
        track = track if isinstance(track, str) else ""
        index = next((i for i, t in enumerate(album.tracks) if os.path.normcase(t.path) == os.path.normcase(track)), 0)
        try:
            position = max(0, int(state.get("position_ms", 0)))
        except (TypeError, ValueError, OverflowError):
            position = 0
        self._load_album(album, index, play=False, position_ms=position)
        self.player.pause()  # loads the file so the saved position is applied, without playing

    def close_player(self) -> None:
        self._player_closed = True
        self.save_state()
        self._ducker().restore()
        self.player.stop()
        self.poll_timer.stop()
        self.tick.stop()
        self.save_timer.stop()
        self.player.setSource(QUrl())
        self.hide()


def _elide(label: QLabel, text: str) -> str:
    width = max(60, label.width() - 4)
    return label.fontMetrics().elidedText(text, Qt.ElideRight, width)


_HUB: PlayerHub | None = None


def hub() -> PlayerHub:
    global _HUB
    if _HUB is None:
        _HUB = PlayerHub()
    return _HUB


def hub_call(fn):
    """Run fn on the GUI thread without waiting (from a worker thread)."""
    h = hub()
    box: dict = {}
    h._invoke.emit((fn, box, threading.Event()))
