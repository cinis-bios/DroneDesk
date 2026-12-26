"""The compact media player next to the drone.

One QMediaPlayer for local files lives here for the whole run, so switching the window between its modes
(mini / expanded / collapsed / hidden) never stops the music. External players (Yandex Music, Spotify,
browsers) are shown and controlled through Windows media sessions (dronedesk/media/sessions.py).

It shows what plays now and where it plays from; it is not a video player and it does not choose folders (the
folders are in the settings, the soundtrack comes with the program).

Threading: everything here runs on the GUI thread. Voice tools call in through PlayerHub.call(), which hands the
function to this thread and waits for its answer."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import zlib
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QActionGroup, QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtMultimedia import QAudioBufferOutput, QAudioFormat, QAudioOutput, QMediaMetaData, QMediaPlayer
from PySide6.QtWidgets import (QApplication, QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel, QLayout, QListWidget, QListWidgetItem, QMenu,
                               QMessageBox, QPushButton, QSizePolicy, QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from . import design, placement
from .dialogs import EmptyHint, menu_style
from .player_parts import GREYS, ICON_FONT, Cover, grey, shade, tint_greys, Glide, IconButton, Karaoke, LyricsView, Morph, Snow, SungLine, TabLine, Words, clock as _fmt
from .utility_motion import SETTLE, PageSwap, Track, duration, reveal
from ..config import PLAYER_SIZES, MediaConfig, data_dir, percent
from ..i18n import T, localize
from ..media import library, lyrics, sessions
from ..media.beat import BeatDetector
from ..media.queue import PlayQueue
from ..media.playlists import PlaylistError, PlaylistStore, error_message
from ..media.theme import SHOW, accent_for, cover_colours

log = logging.getLogger("dronedesk.player")

MODES = ("mini", "expanded", "collapsed", "hidden")
WIDTHS = {"mini": 460, "expanded": 540, "collapsed": 384}
WIDTH = WIDTHS["mini"]
LYRICS = 3  # the tab with the words
TELL_AFTER_MS = 2500  # a song that has played this long was chosen, not passed on the way to another
ASKED_ALONE = ("spotify", "yandex")  # a browser's "song" may be any video: its name goes out only when the user presses the button
SUB, LENGTH, NOW = Qt.UserRole + 1, Qt.UserRole + 2, Qt.UserRole + 3  # of a line in the lists: under the title, on the right, is it on
G = {  # Segoe Fluent Icons / MDL2 code points
    "play": "", "pause": "", "prev": "", "next": "", "shuffle": "",
    "repeat": "", "repeat1": "", "list": "", "video": "", "down": "", "up": "",
    "playing": chr(0xF5B0), "check": chr(0xE73E), "lyrics": chr(0xE7F0),
    "more": "", "volume": "", "music": "", "full": "", "folder": "",
}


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
    heard = Signal(object)  # the music programs that sound now, asked only while the player itself plays

    def __init__(self) -> None:
        super().__init__()
        self._busy = False
        self._thumb_for, self._thumb_reads = "", 0

    def poll(self, listen: bool = False) -> None:
        if self._busy:
            return
        self._busy = True

        def work() -> None:
            try:
                found, current = sessions.snapshot(with_thumbnails=False)
                for s in found:  # a cover only when the track changed (reading it costs a round trip)
                    if s.status != sessions.PLAYING:
                        continue
                    if f"{s.app_id}|{s.title}" != self._thumb_for:
                        self._thumb_for, self._thumb_reads = f"{s.app_id}|{s.title}", 0
                    if self._thumb_reads < 3:  # many programs tell the new title first and the new cover a little later
                        self._thumb_reads += 1
                        found, _ = sessions.snapshot(with_thumbnails=True)
                    break
                self.updated.emit(found, current)
                if listen:
                    self.heard.emit(sessions.sounding())
            finally:
                self._busy = False

        threading.Thread(target=work, name="dronedesk-media-sessions", daemon=True).start()


class Lines(QStyledItemDelegate):
    """A line of two rows: its number (or a triangle for the one that plays), the title over the artist, the length."""

    HEIGHT, scale = 50, 1.0

    def __init__(self, parent, numbered: bool) -> None:
        super().__init__(parent)
        self.numbered, self.accent = numbered, grey("TEXT")
        self.bars: list[float] | None = None  # the music of the song that plays, as four bars; None = it stands still
        self.gone = 0.0  # how many lines away from its place the mark of the song that plays still is
        self.travel = Track(parent, 0.0, self._travelled)

    def _travelled(self, value: float) -> None:
        self.gone = value
        self.parent().viewport().update()

    def go_on(self, lines: int) -> None:
        """Another song plays: the mark goes over to it, when the two are near each other."""
        if lines and abs(lines) <= 4:
            self.travel.snap(float(-lines))
            self.travel.to(0.0, 380, movement=True, curve=SETTLE)

    def sizeHint(self, _option, _index) -> QSize:  # noqa: N802
        return QSize(0, self.HEIGHT)

    def paint(self, p: QPainter, option, index) -> None:
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r, now = QRectF(option.rect), bool(index.data(NOW))
        box = r.adjusted(1, 1.5, -1, -1.5)
        tint = QColor(self.accent)
        if now or option.state & (QStyle.State_MouseOver | QStyle.State_HasFocus):
            tint.setAlpha(62 if now else 24)
            p.setBrush(tint)
            edge = QColor(self.accent)
            edge.setAlpha(120)
            p.setPen(QPen(edge, 1) if now or option.state & QStyle.State_HasFocus else Qt.NoPen)
            p.drawRoundedRect(box.translated(0, self.gone * self.HEIGHT) if now else box, 7, 7)
        elif index.row() + 1 < index.model().rowCount():
            p.setPen(QPen(grey("EDGE_SOFT"), 1))
            p.drawLine(r.bottomLeft(), r.bottomRight())
        k = self.scale
        mark = QRectF(box.left(), box.top(), 44 * k, box.height())
        if now and self.numbered and self.bars is not None:
            p.setPen(Qt.NoPen)
            p.setBrush(self.accent)
            for i, level in enumerate(self.bars):
                high = (3 + 13 * level) * k
                p.drawRoundedRect(QRectF(mark.center().x() + (i * 5 - 9) * k, mark.center().y() + 8 * k - high, 3 * k, high), 1.5 * k, 1.5 * k)
        elif now:
            font = QFont(ICON_FONT)
            font.setPixelSize(round(13 * k))
            p.setFont(font)
            p.setPen(self.accent)
            p.drawText(mark, Qt.AlignCenter, G["playing"] if self.numbered else G["check"])
        elif self.numbered:
            p.setFont(option.font)
            p.setPen(grey("DIM"))
            p.drawText(mark, Qt.AlignCenter, str(index.row() + 1))
        length = index.data(LENGTH) or ""
        font = QFont(option.font)
        p.setFont(font)
        p.setPen(grey("TEXT"))
        p.drawText(box.adjusted(0, 0, -12 * k, 0), Qt.AlignRight | Qt.AlignVCenter, length)
        words = box.adjusted(48 * k, 5 * k, -18 * k - (p.fontMetrics().horizontalAdvance(length) if length else 0), -5 * k)
        under = index.data(SUB) or ""
        small = QFont(font)
        small.setPixelSize(round(12 * k))
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        p.drawText(words, Qt.AlignLeft | (Qt.AlignTop if under else Qt.AlignVCenter),
                   p.fontMetrics().elidedText(index.data(Qt.DisplayRole), Qt.ElideRight, int(words.width())))
        p.setFont(small)
        p.setPen(grey("DIM"))
        p.drawText(words, Qt.AlignLeft | Qt.AlignBottom, p.fontMetrics().elidedText(under, Qt.ElideRight, int(words.width())))
        p.restore()


class Lengths(QObject):
    """How long the songs of the open list are. The files are opened one after another, silently, and each only once."""

    found = Signal(str, float, str)

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.known: dict[str, float] = {}
        self._wanted: list[str] = []
        self._at = ""
        self._reader: QMediaPlayer | None = None

    def want(self, paths: list[str]) -> None:
        self._wanted = [path for path in paths if path not in self.known]
        if self._wanted and not self._at:
            self._next()

    def _next(self) -> None:
        if self._reader is None:
            self._reader = QMediaPlayer(self)
            self._reader.mediaStatusChanged.connect(self._status)
        self._at = self._wanted.pop(0) if self._wanted else ""
        self._reader.setSource(QUrl.fromLocalFile(self._at) if self._at else QUrl())

    def _status(self, status) -> None:
        if not self._at or status not in (QMediaPlayer.LoadedMedia, QMediaPlayer.InvalidMedia):
            return
        path, self._at = self._at, ""
        self.known[path] = self._reader.duration() / 1000 if status == QMediaPlayer.LoadedMedia else 0.0
        tags = self._reader.metaData()
        self.found.emit(path, self.known[path], tags.stringValue(QMediaMetaData.ContributingArtist) or tags.stringValue(QMediaMetaData.AlbumArtist))
        QTimer.singleShot(0, self, lambda: self._next() if not self._at else None)

    def stop(self) -> None:
        self._wanted, self._at = [], ""
        if self._reader is not None:
            self._reader.setSource(QUrl())


class MediaPlayer(QWidget):
    """The window and the local player in one: see the module docstring."""

    dance = Signal(bool, float)  # music is playing; the beat pulse 0..1 (0 when the source has no audio to read)
    track_changed = Signal(str)  # the title that plays now, once per change, while the drone listens along
    placed = Signal()  # it stands elsewhere or has another size
    song_started = Signal(object)  # a song of the soundtrack really plays (a library.Track), once per song
    _dance_title = ""
    _bare = False
    message = Signal(str)  # a short line for the bubble ("Нет файлов в папке")
    settings_changed = Signal()
    _lyrics_found = Signal(object, object, str)  # the song they are of, the words or None, why there are none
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
        self.setWindowTitle(T("DroneDesk — плеер", "DroneDesk — player"))
        from .dialogs import ink_of
        self._accent = QColor(ink_of(accent_for("uzi")))
        self._accent_anim = Track(self, self._accent, self._set_accent)
        self._character = "uzi"
        self._look = ""  # what the player wears: an album of the show, "cover" = the colours of the song's cover, "" = the drone's own
        self._tones = (QColor(self._accent), QColor(self._accent))  # the light of the last look
        self._snow, self._spots, self._moment, self._frame = Snow(), [], 0.0, 0
        self._glow = Snow()  # the drone's own light while no cover gives one
        self._before = QPixmap()  # the ground of the look before, while it gives way
        self._change = Track(self, 1.0, lambda _: self.update())
        self._cover_of: tuple = (None, None)  # (the cover, its colours)
        self._dress_soon = QTimer(self, singleShot=True, interval=220, timeout=self._dress)  # a file's cover comes a moment after it
        self._app_volume: dict[str, int] = {}  # what the other programs' own sliders stand at
        self._volume_soon = QTimer(self, singleShot=True, interval=60, timeout=self._move_app_volume)
        self._volume_for = ("", 0)
        self._wash = Track(self, 0.0, lambda _: self.update())  # how much of the album's light is there
        self._ground, self._ground_key = QPixmap(), None
        self._sheet = ""
        self._scale = 1.0  # the size from the settings
        self.karaoke: Karaoke | None = None
        self._image: QImage | None = None  # the cover that is shown
        self._own_image: QImage | None = None  # the cover of the player's own song, also while another program is shown
        self._told: library.Track | None = None  # the song `song_started` was last sent for
        self._from_mini = False
        self._portrait: tuple | None = None  # (picture, size, form, scale): how it looked open, just before it collapsed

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
        self.prev_mode = config.mode if config.mode in ("mini", "expanded") else "mini"
        self.mode = "mini"
        self._duck = 1.0
        self._external_ducked = False
        self._drag: QPoint | None = None
        self._dragged = False
        self._last_hover = time.time()
        self._resume_pos = 0
        self.ost: library.Album | None = None  # the whole soundtrack as one list, when it is installed
        self._external_thumb_key = ""
        self._shuffle_busy = False
        self.beat = BeatDetector()
        self.history = None  # media.history.PlayHistory, set by the application ("what was that song?")
        self.moods = None  # media.moods.MoodIndex, set by the application ("включи что-нибудь спокойное")
        self._way = 0  # to which side the song changes: 1 the next, -1 the one before
        self._levels, self._sound, self._tops = [0.0] * 24, [0.0] * 24, [1e-6] * 24  # the same in 24 parts, for the big bars
        self._bands, self._peaks = [0.0] * 4, [1e-6] * 4  # how loud four parts of the sound are, and were at most lately
        self._found: lyrics.Lyrics | None = None  # the words of the song that plays
        self._lyrics_of = self._lyrics_wanted = None  # the song whose words are shown; the one they are looked for
        self._lyrics_found.connect(self._lyrics_came)
        self._lyrics_wait = QTimer(self, singleShot=True, interval=350, timeout=self._load_lyrics)  # the tags come a moment after the song
        self._external_at = 0.0  # when the place in another program's song was read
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
        self.morph = Morph(self)
        self.motion = QTimer(self, interval=40, timeout=self._on_motion)  # runs only while music plays and can be seen
        self.set_volume(config.volume)

        self.poller = _SessionPoller()
        self.poller.updated.connect(self._on_sessions)
        self.poller.heard.connect(self._on_heard)
        self._others: set[str] = set()  # the programs that played at the last look
        self._sounds: dict[str, int] = {}  # the programs that were heard: how many looks ago they fell silent
        self._began = -1e9  # when the player's own music was started
        self._source_before = ""  # the program the user had chosen before the own music took its place
        self.poll_timer = QTimer(self, interval=1500, timeout=self._poll)
        if config.show_external:
            self.poll_timer.start()
            QTimer.singleShot(500, self._poll)
        self.tick = QTimer(self, interval=80, timeout=self._on_tick)
        self.tick.start()
        self.save_timer = QTimer(self, interval=5000, timeout=self.save_state)
        self.save_timer.start()

        self._scale, self._plain = 1.0, self._plain_sizes()
        self._resize(config.size)
        self.rescan(initial=True)
        self.set_mode(config.mode if config.mode in MODES else "mini", remember=False)

    # =============================================================== UI build

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        # collapsed: the cover, what plays, play, and back to the whole player
        self.pill = QWidget()
        pl = QHBoxLayout(self.pill)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(12)
        self.pill_cover = Cover(44)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.pill_title, self.pill_sub = Words(), Words()
        self.pill_title.setObjectName("pillTitle")
        self.pill_sub.setObjectName("sub")
        for label in (self.pill_title, self.pill_sub):
            label.setFixedWidth(178)
            words.addWidget(label)
        self.pill_play = IconButton(G["play"], T("Пауза / играть", "Play or pause"), 40, big=True)
        split = QFrame()
        split.setObjectName("line")
        split.setFixedSize(1, 28)
        self.pill_up = IconButton(G["down"], T("Развернуть", "Expand"), 30)
        pl.addWidget(self.pill_cover)
        pl.addLayout(words, 1)
        for w in (self.pill_play, split, self.pill_up):
            pl.addWidget(w, 0, Qt.AlignVCenter)
        self.pill_up.clicked.connect(lambda: self.set_mode(self.prev_mode))
        self.pill_play.clicked.connect(self.toggle)
        root.addWidget(self.pill)

        # main row
        self.main = QWidget()
        ml = QHBoxLayout(self.main)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(16)
        self.cover = Cover(96)
        ml.addWidget(self.cover, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(4)
        self.title = Words("DroneDesk")
        self.title.setObjectName("title")
        self.badge = QLabel("")
        self.badge.setObjectName("badge")
        self.more = IconButton(G["more"], T("Источник и настройки", "Source and settings"), 26)
        self.more.clicked.connect(self._menu)
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.title, 1)
        top.addWidget(self.badge, 0, Qt.AlignVCenter)
        top.addWidget(self.more)
        col.addLayout(top)
        self.sub = Words()
        self.sub.setObjectName("sub")
        self.sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        col.addWidget(self.sub)
        col.addSpacing(4)
        self.progress = Glide(tell=self._time_at)
        self.progress.setRange(0, 1000)
        self.progress.setAccessibleName(T("Позиция в треке", "Track position"))
        self._progress_motion = Track(self.progress, 0., lambda value: self.progress.setValue(round(value)) if not self.progress.isSliderDown() else None)
        self.progress.sliderPressed.connect(lambda: self._progress_motion.snap(self.progress.value()))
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
        buttons.setSpacing(8)
        self.b_shuffle = IconButton(G["shuffle"], T("Перемешать", "Shuffle"), kick="right")
        self.b_prev = IconButton(G["prev"], T("Предыдущий", "Previous"), kick="left")
        self.b_play = IconButton(G["play"], T("Пауза / играть", "Play or pause"), 46, big=True)
        self.b_next = IconButton(G["next"], T("Следующий", "Next"), kick="right")
        self.b_repeat = IconButton(G["repeat"], T("Повтор: выкл / всё / один", "Repeat: off / all / one"), kick="spin")
        self.b_list = IconButton(G["list"], T("Плейлист", "Playlist"))
        self.b_lyrics = IconButton(G["lyrics"], T("Текст песни", "Lyrics"))
        self.b_collapse = IconButton(G["down"], T("Свернуть в кнопку", "Collapse player"))
        for w in (self.b_shuffle, self.b_prev, self.b_play, self.b_next, self.b_repeat):
            buttons.addWidget(w)
        buttons.addStretch(1)
        for w in (self.b_lyrics, self.b_list, self.b_collapse):
            buttons.addWidget(w)
        self.b_shuffle.clicked.connect(self._toggle_shuffle)
        self.b_prev.clicked.connect(self.previous)
        self.b_play.clicked.connect(self.toggle)
        self.b_next.clicked.connect(self.next)
        self.b_repeat.clicked.connect(self.cycle_repeat)
        self.b_list.clicked.connect(self._list_button)
        self.b_lyrics.clicked.connect(self._lyrics_button)
        self.b_collapse.clicked.connect(lambda: self.set_mode("collapsed"))
        col.addLayout(buttons)
        ml.addLayout(col, 1)
        root.addWidget(self.main)
        self.sung = SungLine()
        self.sung.clicked.connect(self._lyrics_button)
        self.sung.hide()
        root.addWidget(self.sung)

        # expanded: the queue, the library, the sources; under them the Windows sessions and the volume
        self.extra = QWidget()
        el = QVBoxLayout(self.extra)
        el.setContentsMargins(0, 4, 0, 0)
        el.setSpacing(0)
        el.addWidget(self._rule())
        tabs = QHBoxLayout()
        tabs.setContentsMargins(6, 0, 0, 0)
        tabs.setSpacing(14)
        self.tabs = QButtonGroup(self)
        self.lists = QStackedWidget()
        self.lists.setFixedHeight(5 * Lines.HEIGHT + 14)
        self.playlist, self.library_list, self.source_list = QListWidget(), QListWidget(), QListWidget()
        for i, (words, view, about) in enumerate((
                (T("Очередь", "Queue"), self.playlist, T("Очередь воспроизведения", "Play queue")),
                (T("Медиатека", "Library"), self.library_list, T("Альбомы и плейлисты", "Albums and playlists")),
                (T("Источники", "Sources"), self.source_list, T("Откуда играет музыка", "Where the music comes from")))):
            tab = QPushButton(words)
            tab.setCheckable(True)
            tab.setProperty("tab", True)
            tab.setCursor(Qt.PointingHandCursor)
            tab.setMinimumWidth(40 + 8 * len(words))
            self.tabs.addButton(tab, i)
            tabs.addWidget(tab)
            view.setItemDelegate(Lines(view, numbered=view is self.playlist))
            view.setMouseTracking(True)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            view.setVerticalScrollMode(QListWidget.ScrollPerPixel)
            view.setAccessibleName(about)
            self.lists.addWidget(view)
        self.lyrics = LyricsView()
        self.lyrics.seek.connect(self._seek_to)
        self.lyrics.find.connect(lambda: self._load_lyrics(ask=True))
        self.lyrics.larger.connect(self.open_karaoke)
        tab = QPushButton(T("Текст", "Lyrics"))
        tab.setCheckable(True)
        tab.setProperty("tab", True)
        tab.setCursor(Qt.PointingHandCursor)
        self.tabs.addButton(tab, LYRICS)
        tabs.addWidget(tab)
        self.lists.addWidget(self.lyrics)
        tabs.addStretch(1)
        self.tab_line = TabLine()
        self.tabs.idClicked.connect(self.open_tab)
        for signal in (self.playlist.itemActivated, self.playlist.itemClicked):
            signal.connect(lambda item: self.play_index(item.data(Qt.UserRole)))
        for signal in (self.library_list.itemActivated, self.library_list.itemClicked):
            signal.connect(lambda item: item.data(Qt.UserRole)())
        for signal in (self.source_list.itemActivated, self.source_list.itemClicked):
            signal.connect(lambda item: self.set_source(item.data(Qt.UserRole)))
        self._empty_queue = EmptyHint(self.playlist, T("Очередь пуста.", "The queue is empty."),
                                      (T("Открыть библиотеку", "Open library"), lambda: self.open_tab(1)))
        self._empty_library = EmptyHint(self.library_list, T("Музыки пока нет.", "No music yet."))
        el.addLayout(tabs)
        el.addWidget(self.tab_line)
        el.addSpacing(7)
        el.addWidget(self.lists)
        el.addWidget(self._rule())
        vol = QHBoxLayout()
        vol.setContentsMargins(4, 8, 4, 2)
        self.windows_link = QPushButton(T("Сеансы Windows", "Windows media sessions"))
        self.windows_link.setProperty("link", True)
        self.windows_link.setCursor(Qt.PointingHandCursor)
        self.windows_link.clicked.connect(lambda: self.open_tab(2))
        vol.addWidget(self.windows_link)
        vol.addStretch(1)
        self.b_vol = IconButton(G["volume"], T("Громкость плеера (не Windows)", "Player volume"), 26)
        self.vol = Glide()
        self.vol.setRange(0, 100)
        self.vol.setFixedWidth(120)
        self.vol.setAccessibleName(T("Громкость плеера", "Player volume"))
        self.vol.valueChanged.connect(self._volume_slid)
        vol.addWidget(self.b_vol)
        vol.addWidget(self.vol)
        vol.addSpacing(6)
        self.volume_text = QLabel()
        self.volume_text.setObjectName("time")
        self.volume_text.setFixedWidth(36)
        vol.addWidget(self.volume_text)
        el.addLayout(vol)
        self.lengths = Lengths(self)
        self.lengths.found.connect(self._length_found)
        self.tabs.button(0).setChecked(True)
        root.addWidget(self.extra)
        self.tab_line.button = self.tabs.button(0)
        self._restyle()
        PageSwap.of(self.lists).ground = self._under_lists

    # ---------------------------------------------------------------- the size from the settings

    TALL = 560  # the large player at 100 %, with a little room: it is never made larger than the screen

    def _plain_sizes(self) -> list:
        """What has a size in pixels of its own, as it is at 100 %: [(what sets it, the size)]."""
        out = []
        for layout in self.findChildren(QLayout):
            if layout is self.layout():
                continue  # its margins go with the mode (set_mode)
            m = layout.contentsMargins()
            if any(edges := (m.left(), m.top(), m.right(), m.bottom())):
                out.append((lambda *v, a=layout: a.setContentsMargins(*v), edges))
            if layout.spacing() > 0:
                out.append((layout.setSpacing, (layout.spacing(),)))
            for i in range(layout.count()):
                space = layout.itemAt(i).spacerItem()
                if space is not None and not space.expandingDirections():
                    out.append((lambda w, h, a=space, b=layout: (a.changeSize(w, h), b.invalidate()),
                                (space.sizeHint().width(), space.sizeHint().height())))
        for part in self.findChildren(QWidget):
            if part is self.tab_line:
                continue
            for low, high, fix, least in ((part.minimumWidth(), part.maximumWidth(), part.setFixedWidth, part.setMinimumWidth),
                                          (part.minimumHeight(), part.maximumHeight(), part.setFixedHeight, part.setMinimumHeight)):
                if low > 1:  # 1: a thin line
                    out.append((fix if low == high else least, (low,)))
        return out

    def _scaled_sheet(self) -> str:
        k = self._scale
        return self._sheet if k == 1.0 else re.sub(r"(\d+)px", lambda m: f"{max(1, round(int(m[1]) * k))}px" if int(m[1]) > 1 else m[0], self._sheet)

    def set_size(self, size: int) -> None:
        """A new size from the settings, at once."""
        if not self._resize(size):
            return
        self.morph.stop()
        self._margins()
        if self.mode != "hidden":
            self.setFixedWidth(round(WIDTHS[self.mode] * self._scale))
            self._fit()
            self.tab_line.go(self.tabs.checkedButton(), animate=False)
        self.update()

    def _resize(self, size: int) -> bool:
        screen = QApplication.screenAt(self.avatar.frameGeometry().center()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        k = min(percent(size, *PLAYER_SIZES) / 100, area.height() / self.TALL, area.width() * 0.9 / WIDTHS["expanded"])
        if k == self._scale:
            return False
        self._scale = k
        for put, sizes in self._plain:
            put(*(round(v * k) for v in sizes))
        for view in (self.playlist, self.library_list, self.source_list):
            lines = view.itemDelegate()
            lines.scale, lines.HEIGHT = k, round(Lines.HEIGHT * k)
            view.scheduleDelayedItemsLayout()
        self.lists.setFixedHeight(5 * round(Lines.HEIGHT * k) + 14)
        self.lyrics.set_size(round(19 * k))
        for part in (self.progress, self.vol, self.sung):
            part.scale = k
        for line in (self.progress, self.vol):
            line.EDGE = round(Glide.EDGE * k)
        self.setStyleSheet(self._scaled_sheet())
        return True

    def _margins(self) -> None:
        plain = (28, 10, 20, 10) if self.mode == "collapsed" else (20, 18, 18, 16)
        self.layout().setContentsMargins(*(round(v * self._scale) for v in plain))

    @staticmethod
    def _rule() -> QFrame:
        rule = QFrame()
        rule.setObjectName("line")
        rule.setFixedHeight(1)
        return rule

    # ---------------------------------------------------------------- the three lists

    def open_tab(self, index: int) -> None:
        before, swap = self.lists.currentIndex(), PageSwap.of(self.lists)
        if index != before:
            swap.remember()
        self.tabs.button(index).setChecked(True)
        self.lists.setCurrentIndex(index)
        self.tab_line.go(self.tabs.button(index), animate=index != before)
        if index == 1:
            self._fill_library()
        self._refresh()
        if index != before:
            swap.play(dx=1 if index > before else -1)

    def _fill_library(self) -> None:
        """The soundtrack, the albums and the saved playlists: a click plays one."""
        view = self.library_list
        view.clear()

        def add(name: str, under: str, count: int, now: bool, play) -> None:
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, play)
            item.setData(SUB, under)
            item.setData(LENGTH, str(count))
            item.setData(NOW, now)
            item.setToolTip(name)
            view.addItem(item)

        on = self.album.folder if self.album is not None else ""
        played = self.history.recent() if self.history is not None else []
        if played:
            add(T("Недавно играло", "Recently played"), T("Последние песни, новые сверху", "The last songs, newest first"),
                len(played), False, lambda: QTimer.singleShot(0, self, self._show_recent))
        for album in library.own(self.albums):
            add(album.name, album.artist or T("Альбом", "Album"),
                len(album.tracks), album.folder == on, lambda a=album: self._from_library(lambda: self.play_album(a)))
        for saved in self.playlists.items:
            add(saved.name, T("Плейлист", "Playlist"), len(saved.paths), on == f"playlist:{saved.id}",
                lambda i=saved.id: self._from_library(lambda: self._play_saved(i)))
        self._empty_library.refresh()

    def _show_recent(self) -> None:
        """The library list shows what played lately (docs/IDEAS_PLAN.md item 13); the first row leads back. A song of
        the user's own files plays again on a click."""
        view = self.library_list
        view.clear()
        back = QListWidgetItem(T("← Медиатека", "← Library"))
        back.setData(Qt.UserRole, lambda: QTimer.singleShot(0, self, self._fill_library))
        back.setData(SUB, "")
        back.setData(LENGTH, "")
        back.setData(NOW, False)
        view.addItem(back)
        for played in (self.history.recent() if self.history is not None else []):
            item = QListWidgetItem(played.title)
            when = time.strftime("%H:%M", time.localtime(played.at))
            item.setData(SUB, " · ".join(x for x in (played.artist, when) if x))
            item.setData(LENGTH, "")
            item.setData(NOW, False)
            item.setToolTip(played.label())
            path = played.path if played.where == "local" and played.path and os.path.isfile(played.path) else ""
            item.setData(Qt.UserRole, (lambda p=path, t=played: self._from_library(lambda: self._play_one(p, t))) if path
                         else (lambda: None))
            view.addItem(item)

    def play_mood(self, mood: str) -> int:
        """A list of the calmest or most energetic third of the user's own songs (never the soundtrack that comes with
        the program); the number of songs, 0 when there is not enough measured yet."""
        if self.moods is None:
            return 0
        tracks = [t for album in library.own(self.albums) for t in album.tracks]
        picked = self.moods.pick(mood, tracks)
        if not picked:
            return 0
        name = T("Спокойное", "Calm") if mood == "calm" else T("Энергичное", "Energetic")
        self.play_album(library.Album(name, f"mood:{mood}", "", picked))
        self.show_player()
        return len(picked)

    def measure_moods(self) -> None:
        """Start measuring the user's own songs for the mood lists (in the background, at Idle priority)."""
        if self.moods is not None:
            self.moods.start([t.path for album in library.own(self.albums) for t in album.tracks if not t.builtin])

    def _play_one(self, path: str, played) -> None:
        track = library.Track(path, played.title, artist=played.artist)
        self.play_album(library.Album(played.title, os.path.dirname(path), played.artist, [track]))

    def _from_library(self, play) -> None:
        play()
        QTimer.singleShot(0, self, lambda: self.open_tab(0))  # not inside the click: the list is made again

    def _show_sources(self) -> None:
        """Where the music may come from, and what Windows says plays there now."""
        rows = [("auto", T("Автоматически", "Automatic"), T("Показывает то, что играет", "Follows what is playing")),
                ("local", T("Мои файлы", "My files"), T("Ваши папки с музыкой", "Your music folders"))]
        for key, name in (("yandex", T("Яндекс Музыка", "Yandex Music")), ("spotify", "Spotify"), ("browser", T("Браузер", "Browser"))):
            there = next((s for s in self.sessions if sessions.matches(s, key)), None)
            rows.append((key, name, T("Сейчас не открыт", "Not open now") if there is None else
                         " · ".join(x for x in (there.title, there.artist) if x) or T("Открыт, ничего не играет", "Open, nothing is playing")))
        for s in self.sessions:  # any other program Windows knows a player in
            if not any(sessions.matches(s, key) for key, *_ in rows):
                rows.append((s.app_id.lower(), s.name, " · ".join(x for x in (s.title, s.artist) if x)))
        if [self.source_list.item(i).text() for i in range(self.source_list.count())] != [name for _k, name, _u in rows]:
            self.source_list.clear()
            for key, name, _under in rows:
                item = QListWidgetItem(name)
                item.setData(Qt.UserRole, key)
                self.source_list.addItem(item)
        for i, (key, _name, under) in enumerate(rows):
            item = self.source_list.item(i)
            for role, value in ((SUB, under), (NOW, self.cfg.source == key)):
                if item.data(role) != value:
                    item.setData(role, value)

    def _mark_queue(self) -> None:
        """The line that plays now, the artists the files told, and the lengths."""
        if self.album is None:
            return
        now = next((i for i, t in enumerate(self.album.tracks) if t is self.track), -1)
        was = next((i for i in range(self.playlist.count()) if self.playlist.item(i).data(NOW)), -1)
        if now >= 0 and was >= 0 and now != was and self.mode == "expanded":
            self.playlist.itemDelegate().go_on(now - was)
        for i, t in enumerate(self.album.tracks):
            item = self.playlist.item(i)
            length = self.lengths.known.get(t.path, 0)
            for role, value in ((Qt.DisplayRole, t.title), (SUB, t.artist or self.album.artist or (library.SOUNDTRACK_ARTIST if t.builtin else t.album)), (NOW, t is self.track),
                                (LENGTH, _fmt(length) if length else "")):
                if item is not None and item.data(role) != value:
                    item.setData(role, value)
        if self.mode == "expanded" and self.isVisible():
            self.lengths.want([t.path for t in self.album.tracks])

    def _length_found(self, path: str, seconds: float, artist: str) -> None:
        if self.album is None or not seconds:
            return
        for i, t in enumerate(self.album.tracks):
            if t.path == path and self.playlist.item(i) is not None:
                t.artist = t.artist or artist
                self.playlist.item(i).setData(LENGTH, _fmt(seconds))
                self.playlist.item(i).setData(SUB, t.artist or self.album.artist or (library.SOUNDTRACK_ARTIST if t.builtin else t.album))

    def _restyle(self) -> None:
        a, light = self._accent.name(), self._accent.lighter(135).name()
        r, g, b = self._accent.red(), self._accent.green(), self._accent.blue()
        self._sheet = f"""
            QLabel {{ color: {GREYS['TEXT']}; font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 13px; }}
            QLabel#title {{ font-size: 20px; font-weight: 600; }}
            QLabel#pillTitle {{ font-size: 16px; font-weight: 600; }}
            QLabel#sub {{ color: {GREYS['DIM']}; font-size: 14px; }}
            QLabel#time {{ color: {GREYS['DIM']}; font-size: 13px; }}
            QLabel#badge {{ color: {light}; background: rgba({r},{g},{b},72); border-radius: 12px; padding: 4px 11px; font-size: 12px; }}
            QFrame#line {{ background: {GREYS['EDGE']}; border: none; }}
            QPushButton {{ background: transparent; border: none; color: {GREYS['DIM']}; font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 14px; }}
            QLabel#lyricsTitle {{ font-size: 17px; font-weight: 600; }}
            QPushButton[tab="true"] {{ padding: 10px 10px 8px 10px; border-radius: 6px; }}
            QPushButton[tab="true"]:hover, QPushButton[tab="true"]:focus {{ color: {GREYS['TEXT']}; }}
            QPushButton[tab="true"]:focus {{ background: {GREYS['SURFACE']}; }}
            QPushButton[tab="true"]:checked {{ color: {GREYS['TEXT']}; font-weight: 600; }}
            QPushButton[fill="true"] {{ background: rgba({r},{g},{b},72); border: 1px solid {a}; border-radius: 8px; color: {GREYS['TEXT']}; padding: 7px 16px; }}
            QPushButton[fill="true"]:hover, QPushButton[fill="true"]:focus {{ background: rgba({r},{g},{b},120); }}
            QPushButton[link="true"] {{ color: {light}; text-decoration: underline; padding: 3px; }}
            QPushButton[link="true"]:hover, QPushButton[link="true"]:focus {{ color: {GREYS['TEXT']}; }}
            QListWidget {{ background: transparent; border: none; color: {GREYS['TEXT']}; font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 14px; outline: none; }}
            QScrollBar:vertical {{ width: 6px; background: transparent; }}
            QScrollBar::handle:vertical {{ background: {GREYS['BUTTON_EDGE']}; border-radius: 3px; min-height: 28px; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
        """
        self.setStyleSheet(self._scaled_sheet())
        for view in (self.playlist, self.library_list, self.source_list):
            view.itemDelegate().accent = QColor(self._accent)
            view.viewport().update()
        for w in (self.progress, self.vol, self.tab_line, self.lyrics, self.sung):
            w.accent = QColor(self._accent)
            w.update()
        for w in self.findChildren(IconButton):
            w.accent = QColor(self._accent)
            w.update()
        for cover in (self.cover, self.pill_cover):
            cover.recolour(self._accent)
        if self.karaoke is not None:
            self._dress_karaoke()
        self.lyrics.second_accent = QColor(self._tones[1])
        self.update()

    def _dress_karaoke(self) -> None:
        self.karaoke.dress(self._accent, self._tones[1], float(bool(self._look)), self._look in SHOW, self._sheet)

    def set_character(self, character_id: str, animate: bool = True) -> None:
        self._character = character_id
        self._dress(animate)

    def _album_look(self) -> str:
        """Whose colours the player may wear now: an album of the show, the cover of any other song, or ""."""
        if not self.cfg.show_look:
            return ""
        t = self.track
        if self._showing_local() and t is not None and t.builtin:
            name = Path(t.path).parent.name
            return name if name in SHOW else ""
        return "cover" if self._colours() is not None else ""

    def _colours(self) -> tuple[str, str] | None:
        """The colours of the cover that is shown; counted once for each."""
        if self._cover_of[0] is not self._image:
            try:
                found = cover_colours(self._image) if self._image is not None and not self._image.isNull() else None
            except Exception as error:  # noqa: BLE001 - a strange picture: the drone's colour then
                log.info("no colours from a cover: %s", type(error).__name__)
                found = None
            self._cover_of = (self._image, found)
        return self._cover_of[1]

    def _dress(self, animate: bool = True) -> None:
        """The colours and the light of the song that plays (the soundtrack of the show has snow too), or the drone's colour."""
        before, look = (self._look, self._tones), self._album_look()
        self._look = look
        if look:
            self._tones = tuple(QColor(c) for c in (SHOW[look] if look in SHOW else self._colours()))
        target = QColor(self._tones[0] if look else accent_for(self._character, self.cfg.nori_accent))
        if animate and before[0] and look and before[1] != self._tones and self.isVisible():  # from one light to another
            self._before = self._ground_picture()
            self._change.snap(0.0)
            self._change.to(1.0, 600)
        self._spots = []
        wash = float(bool(self._look))
        self._wash.to(wash, 420) if animate else self._wash.snap(wash)
        if (before[0] in SHOW) != (look in SHOW):  # into or out of the night panel: at once, not at the colour's first step
            self._set_accent(getattr(self, "_raw", target))
        if target == self._accent_anim.target:
            return
        if animate:
            self._accent_anim.to(target, 260)
        else:
            self._accent_anim.snap(target)

    def _set_accent(self, color) -> None:
        from .dialogs import ink_of
        self._raw = QColor(color)
        night = self._look in SHOW  # the show's albums: the dark panel and their bright colours, as before the redesign
        tint_greys(self._raw, night)  # the panel's greys follow the same hue, so the light and the panel mix
        self._accent = QColor(self._raw if night else ink_of(self._raw.name()))  # darkened only to read on the grey panel
        self._restyle()

    def _ground_picture(self) -> QPixmap:
        return QPixmap(self._ground)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self._bare:  # only what is inside, for the picture of the change of shape
            self._drone_light(p)
            if self._wash.value > 0:
                self._light(p)
                self._fall(p)
            return
        # the beat moves the cover and a button 25 times a second, and what is under them is painted again: from a picture
        ratio = self.devicePixelRatioF()
        key = (self.width(), self.height(), ratio, self.mode, self.extra.y(), self._accent.rgba(), self._look, self._tones[0].rgba(), self._tones[1].rgba(), self._wash.value)
        if key != self._ground_key:
            self._ground_key, self._ground = key, QPixmap(self.size() * ratio)
            self._ground.setDevicePixelRatio(ratio)
            self._ground.fill(Qt.transparent)
            q = QPainter(self._ground)
            q.setRenderHint(QPainter.Antialiasing)
            self._paint_ground(q)
            q.end()
        p.drawPixmap(0, 0, self._ground)
        if self._change.value < 1.0 and not self._before.isNull() and self._before.size() == self._ground.size():
            p.setOpacity(1.0 - self._change.value)
            p.drawPixmap(0, 0, self._before)
            p.setOpacity(1.0)
        self._fall(p)

    def _fall(self, p: QPainter) -> None:
        """The specks of the show's covers."""
        if self._look in SHOW and self._wash.value > 0:
            if not self._spots:
                self._spots = self._flakes()
            p.save()
            p.setClipRect(QRectF(self.rect()).adjusted(8, 8, -8, -8))
            Snow.fall(p, self._spots, self._wash.value)
            p.restore()

    def _flakes(self) -> list:
        return self._snow.spots(self.width(), self.height(), self._tones[0], self._moment)

    def _under_lists(self) -> QPixmap:
        """What stands behind the lists, for the moment when one page gives way to another."""
        ratio, at = self.devicePixelRatioF(), self.lists.mapTo(self, QPoint(0, 0))
        picture = QPixmap(self.lists.size() * ratio)
        picture.setDevicePixelRatio(ratio)
        picture.fill(grey("BG"))
        p = QPainter(picture)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(-at)
        p.drawPixmap(0, 0, self._ground)
        self._fall(p)
        p.end()
        return picture

    def _paint_ground(self, p: QPainter) -> None:
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        radius = r.height() / 2 if self.mode == "collapsed" else 18 * self._scale
        # the panel itself: lighter at the top, deeper at the bottom, never one flat grey
        base = QLinearGradient(r.topLeft(), r.bottomLeft())
        base.setColorAt(0.0, grey("RAISED"))
        base.setColorAt(0.55, grey("BG"))
        base.setColorAt(1.0, grey("DEEP"))
        p.setPen(Qt.NoPen)
        p.setBrush(base)
        p.drawRoundedRect(r, radius, radius)
        self._drone_light(p)
        if self._wash.value > 0:
            self._light(p)
        # the rim: the light's own colour where it comes from, melting into the panel's edge away from it
        hue = QColor(getattr(self, "_raw", self._accent))
        first = shade(hue, 0.55, 0.52)
        second = shade(QColor(self._tones[1]), 0.45, 0.58) if self._look else grey("EDGE")
        way = QLinearGradient(r.topRight(), r.bottomLeft())
        way.setColorAt(0.0, first)
        way.setColorAt(0.3, first)
        way.setColorAt(1.0, second)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(way, 1.6))
        p.drawRoundedRect(r, radius, radius)
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))  # a thin highlight just inside, like the selected card
        inner = r.adjusted(2, 2, -2, -2)
        p.drawRoundedRect(inner, max(0.0, radius - 2), max(0.0, radius - 2))

    def _drone_light(self, p: QPainter) -> None:
        """The drone's colour glowing from the top corner while no cover lends the player its light."""
        strength = 1.0 - self._wash.value
        if strength <= 0:
            return
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        radius = r.height() / 2 if self.mode == "collapsed" else 18 * self._scale
        shape = QPainterPath()
        shape.addRoundedRect(r, radius, radius)
        p.save()
        p.setClipPath(shape)
        own = QColor(accent_for(self._character, self.cfg.nori_accent))
        partner = shade(own, 0.5, 0.74, -0.07)  # a neighbour on the colour wheel, never the opposite
        self._glow.light(p, self.size(), self.devicePixelRatioF(), own, partner, strength * 0.85)
        p.restore()

    def _light(self, p: QPainter) -> None:
        """The song's light behind everything the window shows."""
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        radius = r.height() / 2 if self.mode == "collapsed" else 18 * self._scale
        shape = QPainterPath()
        shape.addRoundedRect(r, radius, radius)
        p.save()
        p.setClipPath(shape)
        self._snow.light(p, self.size(), self.devicePixelRatioF(), *self._tones, self._wash.value)
        p.restore()

    # ================================================================ modes

    def set_mode(self, mode: str, remember: bool = True) -> None:
        if mode not in MODES:
            return
        if self.karaoke is not None:  # a wish about the small player: the big one makes room for it
            k, self.karaoke = self.karaoke, None
            k.leave()
        turns = mode != self.mode and duration(Morph.SPAN, True) and not (mode == "hidden" and not self.isVisible())
        if mode == "collapsed" and self.mode != "collapsed":  # for portrait(): how it looks open, as it becomes a button
            # shown open, grabbed; not shown yet (it starts as a button) or hidden, drawn open for a moment, unseen
            self._portrait = (*self.portrait(), self.mode if self.mode in ("mini", "expanded") else self.prev_mode, self._scale)
        before = None
        if turns:
            self.morph.stop()
            before = (self._inside(), self.geometry(), self._corner()) if self.isVisible() else (QPixmap(), None, 18.0)
        if mode in ("mini", "expanded"):
            self.prev_mode = mode
        self.mode = mode
        if remember:
            self.cfg.mode = mode
            self.save_settings()
        collapsed = mode == "collapsed"
        self.pill.setVisible(collapsed)
        self.main.setVisible(not collapsed)
        self.extra.setVisible(mode == "expanded")
        self.sung.setVisible(mode == "mini" and self._sings())
        self._margins()
        if mode == "hidden":
            self.hide()
            self._sync_motion()
            if before is not None:  # it draws together and is gone
                gone = before[1].adjusted(18, 18, -18, 0)
                self.morph.play(before, (QPixmap(), gone, before[2]), self._accent)
            return
        self.setFixedWidth(round(WIDTHS[mode] * self._scale))
        self._fit()
        self.show()
        if not turns:
            reveal(self.lists if mode == "expanded" else self.pill_title if collapsed else self.title)
        self._last_hover = time.time()
        self._refresh()
        self.tab_line.go(self.tabs.checkedButton(), animate=False)
        if before is not None:
            start = before[1] if before[1] is not None else self.geometry().adjusted(18, 24, -18, 0)
            self.morph.play((before[0], start, before[2]), (self._inside(), self.geometry(), self._corner()), self._accent)

    def _fit(self) -> None:
        self.setMinimumHeight(0)
        self.setMaximumHeight(16777215)
        self.adjustSize()
        self.setFixedHeight(self.sizeHint().height())
        self.follow_avatar()

    def _inside(self) -> QPixmap:
        self._bare = True
        try:
            return self.grab()
        finally:
            self._bare = False

    def _corner(self) -> float:
        return (self.height() - 8) / 2 if self.mode == "collapsed" else 18.0 * self._scale

    def portrait(self) -> tuple[QPixmap, tuple[int, int]]:
        """The player as it looks open (small or large) and its size then, for the picture on the settings' Player page.
        Grabbed when it shows that form; hidden, it is drawn for a moment in that form while still hidden and put back as it
        was (nothing on the screen moves); collapsed into its button, the picture taken as it became one (set_mode), in
        its size now; the button itself only if there is none."""
        form = self.mode if self.mode in ("mini", "expanded") else self.prev_mode
        if self.isVisible() and self.mode == form:
            return self.grab(), (self.width(), self.height())
        if self.isVisible():
            if self._portrait is not None and self._portrait[2] == form:
                picture, (w, h), _form, scale = self._portrait
                k = self._scale / scale  # resized since: the same picture, in the new size
                return picture, (max(1, round(w * k)), max(1, round(h * k)))
            return self.grab(), (self.width(), self.height())
        hidden = {part: part.isHidden() for part in (self.pill, self.main, self.extra, self.sung)}
        mode, least, most, size = self.mode, self.minimumSize(), self.maximumSize(), self.size()
        self.blockSignals(True)  # nobody is told it moved: it did not
        try:
            self.mode = form
            self.pill.setVisible(False)
            self.main.setVisible(True)
            self.extra.setVisible(form == "expanded")
            self.sung.setVisible(form == "mini" and self._sings())
            self._margins()
            self.setFixedWidth(round(WIDTHS[form] * self._scale))
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            self.adjustSize()
            self.setFixedHeight(self.sizeHint().height())
            self.tab_line.go(self.tabs.checkedButton(), animate=False)
            return self.grab(), (self.width(), self.height())
        finally:
            for part, was in hidden.items():
                part.setHidden(was)
            self.mode = mode
            self._margins()
            self.setMinimumSize(least)
            self.setMaximumSize(most)
            self.resize(size)
            self.blockSignals(False)

    def show_player(self) -> None:
        if self.karaoke is not None:
            return  # it is seen as large as it can be
        self.set_mode(self.prev_mode if self.mode in ("hidden", "collapsed") else self.mode)

    def follow_avatar(self) -> None:
        """Left of the drone, bottoms aligned, or right of her at the screen's left side; kept on the drone's own screen (DPI and monitors come from Qt)."""
        manual = self.cfg.placement == "manual" and self.cfg.x is not None and self.cfg.y is not None
        if manual:
            pos = QPoint(self.cfg.x, self.cfg.y)
        screen = QApplication.screenAt(self.avatar.frameGeometry().center()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        if not manual:
            a = self.avatar.frameGeometry()
            # beside the desk: the room a tail takes under it is part of her window, not of where she stands
            pos = QPoint(*placement.beside_her((a.left(), a.top(), a.right(), a.bottom()), getattr(self.avatar, "below", 0),
                                               (self.width(), self.height()), (area.left(), area.top(), area.right(), area.bottom())))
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

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self.placed.emit()

    def _menu(self, at: QPoint | None = None) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(menu_style())
        src = menu.addMenu(T("Источник", "Source"))
        group = QActionGroup(menu)
        for key, label in (("auto", T("Авто (что играет)", "Automatic")), ("local", T("Мои файлы", "My files")), ("yandex", T("Яндекс Музыка", "Yandex Music")),
                           ("spotify", "Spotify"), ("browser", T("Браузер", "Browser"))):
            act = src.addAction(label)
            act.setCheckable(True)
            act.setChecked(self.cfg.source == key)
            group.addAction(act)
            act.triggered.connect(lambda _c=False, k=key: self.set_source(k))
        menu.addAction(T("Текст на весь экран", "Full-screen lyrics"), self.open_karaoke)
        menu.addAction(T("Обновить медиатеку", "Refresh library"), self.rescan)
        self._fill_playlist_menu(menu.addMenu(T("Плейлисты", "Playlists")))
        menu.addSeparator()
        for label, attr, fn in ((T("Поверх всех окон", "Always on top"), "always_on_top", self.set_on_top),
                                (T("Следовать за аватаркой", "Follow companion"), None, None),
                                (T("Автоскрытие", "Auto-hide"), "auto_hide", None),
                                (T("Танцы под музыку", "Dance to music"), "dance", None)):
            act = menu.addAction(label)
            act.setCheckable(True)
            if attr is None:
                act.setChecked(self.cfg.placement == "follow")
                act.triggered.connect(self._toggle_follow)
            else:
                act.setChecked(bool(getattr(self.cfg, attr)))
                act.triggered.connect(fn if fn else (lambda c, a=attr: (setattr(self.cfg, a, c), self.save_settings())))
        menu.addSeparator()
        menu.addAction(T("Свернуть в кнопку", "Collapse player"), lambda: self.set_mode("collapsed"))
        menu.addAction(T("Скрыть плеер (музыка играет)", "Hide player and keep playing"), lambda: self.set_mode("hidden"))
        menu.popup(at or self.more.mapToGlobal(QPoint(0, self.more.height())))

    def _toggle_follow(self, on: bool) -> None:
        self.cfg.placement = "follow" if on else "manual"
        if not on:
            self.cfg.x, self.cfg.y = self.x(), self.y()
        self.save_settings()
        self.follow_avatar()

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
        dialog = PlaylistEditor(self, item.name if item else "", paths, library.own(self.albums))
        try:
            if dialog.exec() == QDialog.Accepted:
                name, selected = dialog.name.text(), dialog.paths()

                def save():
                    return (self.playlists.update(item.id, name=name, paths=selected) if item else
                            self.playlists.create(name, selected))

                def done(saved):
                    if self.album and self.album.folder == f"playlist:{saved.id}":
                        self.album.name = saved.name  # current playback keeps its queue snapshot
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

        threading.Thread(target=work, name="dronedesk-playlist", daemon=True).start()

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

    # ============================================================== library

    def folders(self) -> list[str]:
        return list(self.cfg.folders) or library.default_folders()

    def rescan(self, initial: bool = False) -> None:
        folders = self.folders()
        self.library_ready.clear()

        def work() -> None:
            # the soundtrack that comes with the program first, then the user's folders; music only
            found = library.builtin_albums() + library.scan(folders, include_video=False)
            hub_call(lambda: self._library_ready(found, initial))

        threading.Thread(target=work, name="dronedesk-media-scan", daemon=True).start()

    def _library_ready(self, albums: list[library.Album], initial: bool) -> None:
        self.albums = albums
        self.ost = library.soundtrack(albums)
        self.library_ready.set()
        if initial:
            QTimer.singleShot(20_000, self, self._keep_soundtrack_words)
        log.info("media library: %d albums, %d tracks", len(albums), sum(len(a.tracks) for a in albums))
        if self.on_library is not None:
            try:
                self.on_library(albums)
            except Exception:  # noqa: BLE001 - the names are a hint for recognition; the player works without them
                log.exception("library listener failed")
        if initial and self.cfg.resume:
            self._restore_state()
        elif self.album is None:
            self._load_own()
        self._refresh()

    def _load_own(self) -> None:
        """The user's first album, silent, when there is nothing else to show. The soundtrack waits to be asked for."""
        mine = library.own(self.albums)
        if mine:
            self._load_album(mine[0], 0, play=False)

    def find_album(self, spoken: str) -> library.Album | None:
        return library.find_album(self.albums, spoken)

    # ============================================================ local play

    def _load_album(self, album: library.Album, start: int = 0, play: bool = True, position_ms: int = 0) -> None:
        self.album = album
        self.queue.load(len(album.tracks), start)
        self.playlist.clear()
        for i, t in enumerate(album.tracks):
            item = QListWidgetItem(t.title)
            item.setData(Qt.UserRole, i)
            item.setToolTip(t.title)
            self.playlist.addItem(item)
        self._empty_queue.refresh()
        self._open(self.queue.current, play, position_ms)

    def _open(self, index: int | None, play: bool = True, position_ms: int = 0) -> None:
        if self.album is None or index is None:
            return
        if self.track is not None and not self._way and self.track in self.album.tracks:
            self._way = 1 if index > self.album.tracks.index(self.track) else -1
        self.track = self.album.tracks[index]
        self.playlist.setCurrentRow(index)
        self._resume_pos = position_ms
        cover = self.track.cover or self.album.cover  # the song's own album first: the whole soundtrack has four
        self._own_image = QImage(cover) if cover else None
        self._show_cover(self._own_image)
        self.player.setSource(QUrl.fromLocalFile(self.track.path))
        if play:
            self.last_used = "local"
            self.player.play()
        self._refresh()

    def _show_cover(self, image: QImage | None) -> None:
        self._image = image
        if self.karaoke is not None:
            self.karaoke.set_image(image, self._way)
        self.cover.set_image(image, self._way)
        self.pill_cover.set_image(image, self._way)

    def play_album(self, album: library.Album, start: int = 0) -> None:
        self._pause_external()
        if self.cfg.source not in ("auto", "local"):
            self._source_before, self.cfg.source = self.cfg.source, "local"
        self._load_album(album, start, play=True)

    def play_index(self, index) -> None:
        if self.album is None or index is None:
            return
        self._pause_external()
        self.queue.jump(int(index))
        self._open(int(index))

    def play_library(self) -> bool:
        if self.album is None:
            self._load_own()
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
                if library.secret(self.album):
                    self._put_away()
            else:
                self._way = 1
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
            fixed = self.track.builtin  # the soundtrack's titles and albums are the program's list, whatever the tag says
            if title and not fixed:
                self.track.title = title
            if artist:
                self.track.artist = artist
            if album and not fixed:
                self.track.album = album
        image = md.value(QMediaMetaData.CoverArtImage) or md.value(QMediaMetaData.ThumbnailImage)
        if isinstance(image, QImage) and not image.isNull():
            self._own_image = image
            if self._showing_local():
                self._show_cover(image)
        self._refresh()

    def _on_position(self, ms: int) -> None:
        if self._showing_local():
            self._show_progress(ms / 1000, self.player.duration() / 1000)
            self._want_lyrics()

    def _show_progress(self, pos: float, end: float) -> None:
        if not self.progress.isSliderDown():
            value = int(1000 * pos / end) if end > 0 else 0
            if self.progress.isVisible() and 0 < value - self.progress.value() < 35:
                self._progress_motion.to(value, 140, movement=True)
            else:
                self._progress_motion.snap(value)
        self.t_pos.setText(_fmt(pos))
        self.t_end.setText(_fmt(end))
        if self.karaoke is not None:
            k = self.karaoke
            k.t_pos.setText(_fmt(pos))
            k.t_end.setText(_fmt(end))
            if not k.progress.isSliderDown():
                k.progress.setValue(int(1000 * pos / end) if end > 0 else 0)
        self.pill_play.set_ring(pos / end if end > 0 else -1.0)

    def _time_at(self, value: int) -> str:
        ext = None if self._showing_local() else self._chosen_external()
        end = self.player.duration() / 1000 if self._showing_local() else ext.duration if ext is not None else 0.0
        return _fmt(end * value / 1000) if end > 0 else ""

    def _seek_from_slider(self, value: int | None = None) -> None:
        ext = None if self._showing_local() else self._chosen_external()
        end = self.player.duration() / 1000 if self._showing_local() else ext.duration if ext is not None else 0.0
        self._seek_to(end * (self.progress.value() if value is None else value) / 1000)

    def _seek_to(self, second: float) -> None:
        if self._showing_local():
            self.player.setPosition(int(second * 1000))
        else:
            ext = self._chosen_external()
            if ext is None or not ext.can_seek or ext.duration <= 0:
                return
            app, at = ext.app_id, second
            ext.position, self._external_at = second, time.monotonic()
            threading.Thread(target=lambda: sessions.control(app, "seek", at), daemon=True).start()

    def _on_buffer(self, buffer) -> None:
        try:
            import numpy as np

            data = np.frombuffer(memoryview(buffer.constData()), dtype=np.float32)
            if data.size:
                self.beat.feed(float(np.mean(data * data)), time.monotonic())
                if self.motion.isActive() and (self.mode == "expanded" or self.karaoke is not None) and data.size >= 256:
                    part = data[-1024:]
                    sound = np.abs(np.fft.rfft(part * np.hanning(part.size)))
                    hertz = 22050 / part.size
                    for i, (low, high) in enumerate(((40, 160), (160, 600), (600, 2400), (2400, 9000))):
                        band = float(sound[int(low / hertz):int(high / hertz) + 1].mean())
                        self._peaks[i] = max(band, self._peaks[i] * 0.985, 1e-6)
                        self._bands[i] = band / self._peaks[i]
                    edges = np.unique((np.geomspace(50, 9000, 25) / hertz).astype(int))
                    parts = np.add.reduceat(sound, edges[:-1]) / np.diff(edges)
                    parts = np.interp(np.linspace(0, parts.size - 1, 24), np.arange(parts.size), parts)
                    for i, part in enumerate(parts):
                        self._tops[i] = max(float(part), self._tops[i] * 0.99, 1e-6)
                        self._sound[i] = (float(part) / self._tops[i]) ** 1.3 * 0.92
        except Exception:  # noqa: BLE001
            pass

    # ========================================================= movement to the music

    def _sync_motion(self) -> None:
        """The beat and the bars cost something only while there is music to see."""
        ext = None if self.local_playing() else self._chosen_external()
        plays = self.local_playing() or ext is not None and ext.status == sessions.PLAYING
        seen = self.isVisible() or self.karaoke is not None
        on = seen and plays and bool(duration(200, True))
        self.progress.flow(on)
        if on != self.motion.isActive():
            self.motion.start() if on else self.motion.stop()
            if not on:
                for part in (self.cover, self.pill_cover, self.b_play, self.pill_play):
                    part.set_pulse(0.0)
                for view in self._views():
                    view.set_levels(None)
                self.playlist.itemDelegate().bars = None
                self.playlist.viewport().update()

    def _fade_levels(self) -> None:
        """The bars jump up with the sound and sink slowly."""
        self._levels = [max(new, was * 0.84) for new, was in zip(self._sound, self._levels)]

    def _on_motion(self) -> None:
        if not duration(200, True):
            self._sync_motion()
            return
        local = self.local_playing()  # only its own sound can be seen into
        pulse = self.beat.pulse(time.monotonic()) if local else 0.0
        self._frame += 1
        self._moment += self.motion.interval() / 1000
        self._fade_levels()
        levels = self._levels if local else None
        if self.karaoke is not None:
            k = self.karaoke
            silent = k.lyrics.words is None and not k.lyrics.said[2]  # no words: the sound itself stands in the middle
            k.lyrics.set_levels(levels if silent else None)
            k.step(self._moment, pulse, None if silent else levels)
            return
        self.progress.drift(self._moment * 5)
        if self._look in SHOW and self._frame % 2 == 0:
            before, self._spots = self._spots, self._flakes()
            self.update(Snow.region(before, self._spots))
        if self.mode == "expanded" and self.lists.currentWidget() is self.lyrics:
            self.lyrics.set_levels(levels if self.lyrics.words is None and not self.lyrics.said[2] else None)
        if not local:
            return
        for part in ((self.pill_cover, self.pill_play) if self.mode == "collapsed" else (self.cover, self.b_play)):
            part.set_pulse(pulse)
        if self.mode == "expanded" and self.lists.currentWidget() is self.playlist:
            lines = self.playlist.itemDelegate()
            old = lines.bars or [0.0] * 4
            lines.bars = [max(new, was * 0.8) for new, was in zip(self._bands, old)]
            item = self.playlist.item(self.queue.current) if self.queue.current is not None else None
            if item is not None:
                box = self.playlist.visualItemRect(item)
                self.playlist.viewport().update(box.x(), box.y(), 50, box.height())

    # ========================================================= the words of the song

    def _song(self) -> tuple[str, str, float, str] | None:
        """(title, artist, seconds, file) of what is shown."""
        if self._showing_local():
            if self.track is None or self.player.duration() <= 0:
                return None
            t = self.track
            artist = library.SOUNDTRACK_ARTIST if t.builtin else t.artist or (self.album.artist if self.album else "")
            return t.title, artist, self.player.duration() / 1000, t.path
        ext = self._chosen_external()
        return (ext.title, ext.artist, ext.duration, "") if ext is not None and ext.title else None

    def _views(self) -> list[LyricsView]:
        return [self.lyrics] if self.karaoke is None else [self.lyrics, self.karaoke.lyrics]

    def _tell(self, title: str, note: str, button: str = "") -> None:
        for view in self._views():
            view.tell(title, note, button)

    def _sings(self) -> bool:
        """The words of this very song are here, with their times."""
        return self._found is not None and self._found.timed and self._lyrics_of == self._lyrics_wanted

    def _asks_alone(self) -> bool:
        if not self.cfg.lyrics_online:
            return False
        if self._showing_local():
            return self.track is not None and not self.track.video
        ext = self._chosen_external()
        return ext is not None and ext.source in ASKED_ALONE

    def _want_lyrics(self) -> None:
        """The words are looked for only where they can be seen: the small player's line, the open tab, the whole screen."""
        if self.karaoke is None and not (self.isVisible() and (
                self.mode == "mini" or self.mode == "expanded" and self.lists.currentWidget() is self.lyrics)):
            return
        song = self._song()
        key = (*song, self._asks_alone()) if song is not None else ()
        if key != self._lyrics_wanted:
            self._lyrics_wanted = key
            self.sung.say("")
            if song is None:
                self._lyrics_of, self._found = (), None
                self._tell(T("Сейчас ничего не играет", "Nothing is playing"), T("Включите песню, и здесь появится её текст.", "Play a song and its words will be here."))
                self._show_sung()
            else:
                self._lyrics_wait.start()

    def _show_sung(self) -> None:
        """The small player grows by one line while there are words, and only then."""
        on = self.mode == "mini" and self._sings()
        if on == self.sung.isVisibleTo(self):
            return
        if not self.isVisible() or self.mode != "mini":
            self.sung.setVisible(on)
            return
        turns = bool(duration(Morph.SPAN, True))
        if turns:
            self.morph.stop()
            before = (self._inside(), self.geometry(), self._corner())
        self.sung.setVisible(on)
        self._fit()
        if turns:
            self.morph.play(before, (self._inside(), self.geometry(), self._corner()), self._accent)

    def _list_button(self) -> None:
        if self.mode == "mini" and self.lists.currentIndex() == LYRICS:
            self.open_tab(0)
        self.set_mode("mini" if self.mode == "expanded" else "expanded")

    def _lyrics_button(self) -> None:
        """Opens the words, and puts them away again to where the user came from."""
        if self.mode == "expanded" and self.lists.currentIndex() == LYRICS:
            if self._from_mini:
                self.set_mode("mini")
            else:
                self.open_tab(0)
            return
        self._from_mini = self.mode != "expanded"
        self.open_tab(LYRICS)
        if self._from_mini:
            self.set_mode("expanded")

    def open_karaoke(self) -> None:
        """The words on the whole screen the player is on."""
        if self.karaoke is not None:
            self.karaoke.activateWindow()
            return
        start = None
        if self.isVisible() and self.mode != "hidden":
            small = self.pill_cover if self.mode == "collapsed" else self.cover
            start = QRect(small.mapToGlobal(QPoint(0, 0)), small.size())
        screen = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
        k = self.karaoke = Karaoke(G)
        k.lyrics.seek.connect(self._seek_to)
        k.lyrics.find.connect(lambda: self._load_lyrics(ask=True))
        k.prev.clicked.connect(self.previous)
        k.play.clicked.connect(self.toggle)
        k.next.clicked.connect(self.next)
        k.shuffle.clicked.connect(self._toggle_shuffle)
        k.repeat.clicked.connect(lambda: self.cycle_repeat())
        k.progress.tell = self._time_at
        k.progress.sliderReleased.connect(lambda: self._seek_from_slider(k.progress.value()))
        k.closed.connect(self._karaoke_closed)
        k.set_image(self._image)
        self._dress_karaoke()
        k.show_on(screen, start)
        self.morph.stop()
        self.hide()  # two players with the same song are one too many
        if self.lyrics.words is not None and self._lyrics_of == self._lyrics_wanted:
            k.lyrics.show_words(self.lyrics.words)
        else:
            k.lyrics.tell(*self.lyrics.said)
        self._refresh()
        self._tell_lyrics()

    def _karaoke_closed(self) -> None:
        if self.karaoke is not None:
            self.karaoke = None
            if self.mode != "hidden" and not self._player_closed:
                self.set_mode(self.mode, remember=False)  # the small player is back as it was
            self._refresh()

    def _load_lyrics(self, ask: bool = False) -> None:
        """`ask`: the user pressed "Find online". The files are read and the question is asked on a thread of its own."""
        key = self._lyrics_wanted
        if not key:
            return
        title, artist, seconds, path, always = key
        folder = data_dir() / "lyrics"
        if ask:
            self._tell(T("Ищу текст…", "Looking for the lyrics…"), "")

        def work() -> None:
            found, why = lyrics.near(folder, title, artist, seconds, path), "ask"
            if found is None and (ask or always):
                try:
                    found, why = lyrics.online(folder, title, artist, seconds, again=ask), "missing"
                except (OSError, ValueError) as error:
                    log.info("lyrics: %s", type(error).__name__)
                    why = "offline"
            try:
                self._lyrics_found.emit(key, found, why)
            except RuntimeError:  # the player was closed meanwhile
                pass

        threading.Thread(target=work, name="dronedesk-lyrics", daemon=True).start()

    def _lyrics_came(self, key, found, why: str) -> None:
        if key != self._lyrics_wanted:
            return  # another song plays by now
        self._lyrics_of, self._found = key, found
        self._show_sung()
        if found is not None and found.lines:
            for view in self._views():
                view.show_words(found)
            self._tell_lyrics()
            return
        beside = T("Можно положить рядом с песней файл .lrc с тем же именем.", "An .lrc file with the same name next to the song works too.")
        if found is not None:
            self._tell(T("Инструментальная", "Instrumental"), T("В этой песне нет слов.", "This one has no words."))
        elif why == "missing":
            self._tell(T("Текст этой песни не нашёлся", "No lyrics found for this song"), beside if key[3] else "")
        elif why == "offline":
            self._tell(T("Не получилось связаться с lrclib.net", "Couldn't reach lrclib.net"), T("Проверьте интернет.", "Check the internet connection."), T("Ещё раз", "Try again"))
        elif self.cfg.lyrics_online:
            self._tell(T("Текста пока нет", "No lyrics yet"),
                       T("Видео из браузера сама не ищу. По кнопке на lrclib.net уйдут только название и исполнитель.",
                         "I don't look up browser videos on my own. The button sends only the title and the artist to lrclib.net."),
                       T("Найти в интернете", "Find online"))
        else:
            self._tell(T("Текста пока нет", "No lyrics yet"),
                             T("Сайту lrclib.net уйдут только название и исполнитель. Искать всегда: Настройки → Плеер.",
                               "Only the title and the artist are sent to lrclib.net. To always search: Settings → Player."), T("Найти в интернете", "Find online"))

    def _tell_lyrics(self) -> None:
        """Where the song is now; another program says it only now and then, so the time since is added."""
        if not self._sings():
            return
        shown = [view for view in self._views() if view.isVisible()]
        if not shown and not self.sung.isVisible():
            return
        if self._showing_local():
            second = self.player.position() / 1000 + 0.15  # a little ahead: the eye needs a moment
        elif (ext := self._chosen_external()) is not None:
            second = ext.position + 0.15 + (time.monotonic() - self._external_at if ext.status == sessions.PLAYING else 0.0)
        else:
            return
        for view in shown:
            view.set_second(second)
        line = self._found.at(second)
        self.sung.say(self._found.lines[line][1] if line >= 0 else "")

    def _keep_soundtrack_words(self) -> None:
        """The soundtrack's songs with words, fetched once while nobody waits for them: later they need no internet."""
        songs = [(t.title, library.SOUNDTRACK_ARTIST, t.path) for t in (self.ost.tracks if self.ost else ()) if t.words]
        if songs and self.cfg.lyrics_online and not self._player_closed:
            threading.Thread(target=lambda: lyrics.fetch(data_dir() / "lyrics", songs, stop=lambda: self._player_closed),
                             name="dronedesk-lyrics-ahead", daemon=True).start()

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

    def other_began(self) -> None:
        """Another program plays now: one thing at a time. The soundtrack goes back to its hiding place."""
        self.player.pause()
        if library.secret(self.album):
            self._put_away()
        else:
            self.save_state()
        if self._source_before:
            self.cfg.source, self._source_before = self._source_before, ""
        if self.last_used == "local":
            self.last_used = self.last_external
        self._refresh()

    def _put_away(self) -> None:
        """Nothing of the soundtrack stays on the screen: not its name, its cover, its colours, nor its list of songs."""
        self.player.stop()
        self.player.setSource(QUrl())
        self.album = self.track = self._own_image = None
        self._resume_pos = 0
        self.queue.load(0, 0)
        self.playlist.clear()
        self._empty_queue.refresh()
        self._load_own()
        self._refresh()

    def _on_heard(self, names) -> None:
        """Some programs play without telling Windows about it; their sound is heard all the same."""
        new = set(names) - set(self._sounds)
        self._sounds = {n: 0 if n in names else quiet + 1 for n, quiet in {**dict.fromkeys(names, 0), **self._sounds}.items()
                        if n in names or quiet < 3}  # between two songs it is silent for a moment
        if new and self.local_playing() and time.monotonic() - self._began > 4.0:
            log.info("%s is heard: the own music pauses", ", ".join(sorted(new)))
            self.other_began()

    def _pause_external(self) -> None:
        self._began = time.monotonic()
        self._sounds.clear()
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
        self._way = 1
        if self._showing_local():
            self._open(self.queue.next(), play=True)
        else:
            self._external_action("next")

    def previous(self) -> None:
        if self._showing_local():
            if self.player.position() > 4000:
                self.player.setPosition(0)
            else:
                self._way = -1
                self._open(self.queue.previous(), play=True)
        else:
            self._way = -1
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

        threading.Thread(target=work, name="dronedesk-media-shuffle", daemon=True).start()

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
        if self.volume_text.text() != f"{int(value)}%" and not self.vol.isSliderDown():
            reveal(self.volume_text)
        self.volume_text.setText(f"{int(value)}%")
        if self.vol.value() != int(value):
            self.vol.setValue(int(value))
        self._apply_volume()

    def _volume_slid(self, value: int) -> None:
        """The slider moves what is shown: the player's own sound, or the other program's slider in the Windows mixer."""
        ext = None if self._showing_local() else self._chosen_external()
        if ext is None:
            self.set_volume(value)
            return
        self._app_volume[ext.app_id] = value
        self.volume_text.setText(f"{value}%")
        self._volume_for = (ext.app_id, value)
        self._volume_soon.start()

    def _move_app_volume(self) -> None:
        app, value = self._volume_for
        if app and not self._external_ducked:
            threading.Thread(target=lambda: sessions.app_volume(app, value), name="dronedesk-app-volume", daemon=True).start()

    def _read_app_volume(self, app: str) -> None:
        """Once when a program appears, and again when the large player is opened."""
        def work() -> None:
            found = sessions.app_volume(app)
            if found is not None and not self._external_ducked and not self._player_closed:
                hub_call(lambda: (self._app_volume.__setitem__(app, found), self._show_volume()))

        self._app_volume.setdefault(app, -1)
        threading.Thread(target=work, name="dronedesk-app-volume", daemon=True).start()

    def _show_volume(self) -> None:
        ext = None if self._showing_local() else self._chosen_external()
        value = self.cfg.volume if ext is None else self._app_volume.get(ext.app_id, -1)
        self.vol.setEnabled(value >= 0)
        if self.vol.isSliderDown() or self._volume_soon.isActive():
            return
        self.vol.blockSignals(True)
        self.vol.setValue(max(0, value))
        self.vol.blockSignals(False)
        self.volume_text.setText(f"{value}%" if value >= 0 else "")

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
            self.poller.poll(self.local_playing())

    def _on_sessions(self, found, current: str) -> None:
        old = {s.app_id: s for s in self.sessions}
        for s in found:  # keep the cover read on an earlier poll
            if not s.thumbnail and s.app_id in old and old[s.app_id].title == s.title:
                s.thumbnail = old[s.app_id].thumbnail
            was = old.get(s.app_id)
            if was is not None and was.title == s.title and was.read == s.position and s.status == sessions.PLAYING:
                # many players tell their place only when something changes: until then it is counted here
                s.read, s.position = s.position, was.position + time.monotonic() - self._external_at
            else:
                s.read = s.position
        self._external_at = time.monotonic()
        self.sessions, self.current_app = found, current
        playing = next((s for s in found if s.status == sessions.PLAYING), None)
        now = {s.app_id for s in found if s.status == sessions.PLAYING}
        new = now - self._others
        if new and time.monotonic() - self._began < 4.0:
            now -= new  # it is being paused at this moment for the own music; if it plays on, it is new at a later look
        elif new and (self.local_playing() or library.secret(self.album)):
            self.other_began()
        self._others = now
        if playing is not None:
            self.last_external = playing.app_id
            if not self.local_playing():
                self.last_used = playing.app_id
        self._refresh()

    def _on_tick(self) -> None:
        self._tell_lyrics()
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
        if self.history is not None:  # what plays, for "what was that song?" (never the soundtrack that comes with her)
            if local and self.track is not None:
                self.history.note(self.track.title, self.track.artist, "local", self.track.path, builtin=self.track.builtin)
            elif external:
                self.history.note(ext.title or "", ext.artist or "", ext.name)
            else:
                self.history.note("")
            self.history.tick()
        if on:  # which title she is listening to: the avatar notices a new one
            title = (self.track.title if local and self.track is not None else ext.title if external else "") or ""
            if title and title != self._dance_title:
                self._dance_title = title
                self.track_changed.emit(title)
        else:
            self._dance_title = ""
        t = self.track
        if local and t is not None and t.builtin and t is not self._told and self.player.position() >= TELL_AFTER_MS:
            self._told = t
            self.song_started.emit(t)
        # auto-hide to the small button
        reading = self.mode == "expanded" and self.lists.currentWidget() is self.lyrics and self.motion.isActive() and self._sings()
        if reading or self.karaoke is not None:  # the words are read without touching the mouse
            self._last_hover = time.time()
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
        old_title = self.title.full
        local = self._showing_local()
        if local:
            t = self.track
            playing = self.local_playing()
            if self._external_thumb_key or self._image is not self._own_image:  # back from another program
                self._external_thumb_key = ""
                self._show_cover(self._own_image)
            title = t.title if t else T("Нет музыки", "No music")
            if t is None:
                sub = T("Папки с музыкой задаются в настройках", "Music folders are set in the settings")
            else:
                sub = " · ".join(x for x in (t.artist or (library.SOUNDTRACK_ARTIST if t.builtin else ""), t.album or (self.album.name if self.album else "")) if x)
            # where it plays from, as for the other sources: the program's own soundtrack or the user's folder
            self.badge.setText("" if t is None else T("Саундтрек", "Soundtrack") if t.builtin else T("Мои файлы", "My files"))
            self.b_shuffle.setEnabled(True)
            self.b_repeat.setEnabled(True)
            self.b_shuffle.active = self.queue.shuffle
            self.b_repeat.active = self.queue.repeat != "off"
            self.b_repeat.set_glyph(G["repeat1"] if self.queue.repeat == "one" else G["repeat"])
        else:
            ext = self._chosen_external()
            playing = ext is not None and ext.status == sessions.PLAYING
            title = (ext.title if ext else "") or T("Ничего не играет", "Nothing playing")
            sub = " · ".join(x for x in ((ext.artist, ext.album) if ext else ()) if x)
            self.badge.setText(ext.name if ext else "")
            self.b_shuffle.setEnabled(ext is not None and ext.can_shuffle and not self._shuffle_busy)
            self.b_shuffle.active = ext.shuffle if ext is not None else False
            self.b_repeat.setEnabled(False)
            self.b_repeat.active = False
            self.b_repeat.set_glyph(G["repeat"])
            if ext is not None:
                key = f"{ext.app_id}|{ext.title}|{zlib.crc32(ext.thumbnail)}"
                if key != self._external_thumb_key:
                    self._external_thumb_key = key
                    img = QImage.fromData(ext.thumbnail) if ext.thumbnail else None
                    self._show_cover(img)
                if ext.app_id not in self._app_volume:
                    self._read_app_volume(ext.app_id)
                self._show_progress(ext.position, ext.duration)
            else:
                self._show_cover(None)
                self._external_thumb_key = ""
                self._show_progress(0, 0)
        nothing = self.track is None if local else ext is None  # nothing loaded: the controls look as dead as they are
        for button in (self.b_prev, self.b_next):
            button.setEnabled(not nothing)
        if nothing:
            self.b_shuffle.setEnabled(False)
            self.b_repeat.setEnabled(False)
        self.progress.setEnabled((self.player.duration() > 0) if local else
                                 (ext is not None and ext.can_seek and ext.duration > 0))
        self._show_volume()
        glyph = G["pause"] if playing else G["play"]
        self.b_play.set_glyph(glyph)
        self.pill_play.set_glyph(glyph)
        self.badge.setVisible(bool(self.badge.text()))
        self.layout().activate()
        look = self._album_look()
        if look != self._look or look == "cover" and self._colours() != tuple(c.name() for c in self._tones):
            if look in SHOW:
                self._dress()
            elif not self._dress_soon.isActive():
                self._dress_soon.start()
        way = self._way if title != old_title else 0
        if look in SHOW and title != old_title:
            for part in (self.pill_cover, self.pill_title) if self.mode == "collapsed" else (self.cover, self.title):
                part.glitch.play(self._accent_anim.target, self._tones[1])
        elif title != old_title:
            (self.pill_cover if self.mode == "collapsed" else self.cover).shine_once()
        for words, text in ((self.title, title), (self.sub, sub), (self.pill_title, title), (self.pill_sub, sub)):
            words.say(text, way)
        if self.karaoke is not None:
            k = self.karaoke
            k.title.say(title, way)
            k.sub.say(sub, way)
            k.play.set_glyph(glyph)
            k.progress.setEnabled(self.progress.isEnabled())
            for big, small in ((k.shuffle, self.b_shuffle), (k.repeat, self.b_repeat)):
                big.setEnabled(small.isEnabled())
                big.active = small.active
                big.set_glyph(small.glyph)
            if playing != k.playing:
                k.set_playing(playing)
            if look in SHOW and title != old_title:
                for part in (k.cover, k.title):
                    part.glitch.play(self._accent_anim.target, self._tones[1])
            elif way:
                k.cover.shine_once()
        if way or local:
            self._way = 0
        self.b_list.active = self.mode == "expanded" and self.lists.currentIndex() != LYRICS
        self.b_lyrics.active = self.mode == "expanded" and not self.b_list.active
        self.b_list.update()
        self.b_lyrics.update()
        self._mark_queue()
        if self.lists.currentWidget() is self.source_list:
            self._show_sources()
        self._want_lyrics()
        self._sync_motion()

    # ============================================================ persistence

    def _state_path(self) -> Path:
        return data_dir() / "media_state.json"

    def save_state(self) -> None:
        if self.track is None or self.album is None or library.secret(self.album):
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
        album = next((a for a in library.own(self.albums) if os.path.normcase(a.folder) == os.path.normcase(folder)), None)
        if isinstance(folder, str) and folder.startswith("playlist:"):
            saved = self.playlists.get(folder.removeprefix("playlist:"))
            if saved:
                resolved, _missing = saved.resolve(self.albums)
                album = resolved if resolved.tracks else None
        if album is None:
            self._load_own()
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
        self.motion.stop()
        self._lyrics_wait.stop()
        self.morph.stop()
        if self.karaoke is not None:
            self.karaoke.close()
        self.save_timer.stop()
        self.player.setSource(QUrl())
        self.lengths.stop()
        self.hide()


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
