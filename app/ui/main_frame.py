from __future__ import annotations

import datetime
import os
import random
import re
import subprocess
import sys
import threading
import time
import webbrowser
from typing import Any, Callable

import wx
import wx.adv

from app.accessibility import copy_text_to_clipboard, speaker
from app.app_updater import check_app_updates
from app.auth_service import AuthAndSubscriptionsService
from app.config import DEFAULT_GLOBAL_HOTKEYS, ConfigManager
from app.engine_updater import check_all_engine_updates, install_engine_update
from app.error_logger import error_logger
from app.hotkeys import (
    GLOBAL_HOTKEY_ORDER,
    HotkeyManager,
    TEXT_SAFE_PASS_KEYS,
    format_shortcut_display,
    key_event_to_shortcut,
    shortcut_to_win32,
)
from app.i18n import _, i18n, localize_relative_time
from app.paths import APP_DIR, DOCS_DIR
from app.player import MpvPlayer
from app.theme import apply_theme, set_active_theme_mode
from app.ui.account_dialog import AccountDialog, GuideDialog
from app.ui.details_dialogs import (
    AboutDialog,
    AppUpdateDialog,
    AudioTrackDialog,
    BatchSelectDownloadDialog,
    BookmarksDialog,
    ChaptersDialog,
    ClipDownloadDialog,
    CommentsDialog,
    DescriptionDialog,
    DownloadManager,
    DownloadsDialog,
    DownloadTask,
    EqualizerDialog,
    GoToTimeDialog,
    LicenseDialog,
    LyricsDialog,
    OnlinePlaylistDialog,
    OpenUrlDialog,
    PlaylistPrivacyDialog,
    SearchFiltersDialog,
    SearchHistoryDialog,
    SleepTimerDialog,
    SubtitlesDialog,
    YTM_SEARCH_MODES,
    YtmMoodsDialog,
    format_bytes,
)
from app.ui.settings_dialog import SettingsDialog
from app.ui.tab_pane import (
    CollapsibleActionPanel,
    CollapsibleButton,
    NoFocusVideoSurface,
    SearchListTab,
)
from app.version import APP_VERSION
from app.youtube_service import VideoItem, YouTubeService, format_duration, format_numbered_prefix
from app.ytdlp_updater import check_for_updates, install_update

SEARCH_TYPE_CHOICES = [
    ("video", "main.search_type.video"),
    ("shorts", "main.search_type.shorts"),
    ("channel", "main.search_type.channel"),
    ("playlist", "main.search_type.playlist"),
    ("podcast", "main.search_type.podcast"),
    ("live", "main.search_type.live"),
]


class YouTubeClientTrayIcon(wx.adv.TaskBarIcon):
    """System tray icon enabling background audio playback and quick controls."""

    def __init__(self, frame: "MainFrame") -> None:
        super().__init__()
        self.frame = frame
        try:
            bmp = wx.ArtProvider.GetBitmap(wx.ART_GO_FORWARD, wx.ART_OTHER, (16, 16))
            if bmp.IsOk():
                icon = wx.Icon()
                icon.CopyFromBitmap(bmp)
                self.SetIcon(icon, _("app.title"))
        except Exception:
            pass
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_DCLICK, lambda _e: self.frame._restore_from_tray())

    def CreatePopupMenu(self) -> wx.Menu:
        menu = wx.Menu()
        self._add(menu, _("tray.restore"), self.frame._restore_from_tray)
        menu.AppendSeparator()
        self._add(menu, _("menu.playback.pause"), self.frame._action_toggle_pause)
        self._add(menu, _("menu.playback.next"), lambda: self.frame._play_relative_track(1))
        self._add(menu, _("menu.playback.prev"), lambda: self.frame._play_relative_track(-1))
        self._add(menu, _("menu.playback.stop"), self.frame._action_stop)
        menu.AppendSeparator()
        self._add(menu, _("menu.file.exit"), self.frame._quit_app)
        return menu

    def _add(self, menu: wx.Menu, label: str, fn: Callable[[], None]) -> None:
        it = menu.Append(wx.ID_ANY, label)
        self.Bind(wx.EVT_MENU, lambda _e: fn(), it)


class MainFrame(wx.Frame):
    """Accessible, keyboard-first main window for the portable YouTube client."""

    _MEDIA_HOTKEY_MAP = {
        9101: ("next_track", 0xB0),       # VK_MEDIA_NEXT_TRACK
        9102: ("prev_track", 0xB1),       # VK_MEDIA_PREV_TRACK
        9103: ("stop_playback", 0xB2),    # VK_MEDIA_STOP
        9104: ("toggle_pause", 0xB3),     # VK_MEDIA_PLAY_PAUSE
    }

    def __init__(self, config: ConfigManager) -> None:
        super().__init__(None, title=f"{_('app.title')} v{APP_VERSION}", size=(960, 640))
        self.config = config
        speaker.apply_config(self.config)
        set_active_theme_mode(str(self.config.get("theme", default="system") or "system"))

        self.yt = YouTubeService(self.config)
        self.auth = AuthAndSubscriptionsService(self.config)
        self.hotkeys = HotkeyManager(self.config.get("hotkeys", default={}))
        self.download_manager = DownloadManager(self.yt, on_update=self._on_download_update)

        self._sort_menu_items: dict[str, wx.MenuItem] = {}
        self._sort_reverse_menu_item: wx.MenuItem | None = None
        self._section_menu_items: dict[str, tuple[str, wx.MenuItem]] = {}
        self._current_item: VideoItem | None = None
        self._current_audio_only: bool = True
        self._active_audio_format_id: str | None = None
        self._forced_video: bool = False
        self._played_ids: set[str] = set()
        self._video_ratings: dict[str, str] = {}
        self._play_seq: int = 0
        self._media_hotkey_ids: list[int] = []
        self._global_hotkey_actions: dict[int, str] = {}
        self._tray_restore_hotkey_id: int = 9299
        self._tray_restore_hotkey_active: bool = False
        self._current_chapters: list[dict] = []
        self._sleep_seconds_left: int = 0
        self._sleep_action: str = "stop"
        self._force_quit: bool = False
        self._last_resume_save_ts: float = 0.0
        self._repeat_menu_items: dict[str, wx.MenuItem] = {}
        self._shuffle_menu_item: wx.MenuItem | None = None
        self._new_uploads_cache: list[VideoItem] = []
        self._prefetched_streams: dict[str, tuple[str, str | None, dict[str, str], str]] = {}

        self._build_ui()
        self._active_tab: SearchListTab = self.tab_yt
        self._playing_tab: SearchListTab = self.tab_yt
        self._build_menubar()
        self._update_frame_title()
        self._tray_icon = YouTubeClientTrayIcon(self)

        # Initialize mpv embedded into non-focusable video surface
        self.player = MpvPlayer(
            self.config,
            wid=int(self.video_panel.GetHandle()),
            on_state_change=self._on_player_state_change,
        )

        self._apply_video_panel_visibility()
        self.Bind(wx.EVT_HOTKEY, self._on_global_media_hotkey)
        self._sync_global_hotkeys()

        self.ui_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_ui_timer, self.ui_timer)
        self.ui_timer.Start(500)

        self.sleep_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_sleep_timer_tick, self.sleep_timer)

        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self.Bind(wx.EVT_ICONIZE, self._on_iconize)
        self.Bind(wx.EVT_CLOSE, self._on_close)

        self.Centre()
        apply_theme(self)
        self.search_ctrl.SetFocus()

        self._startup_prompt_queue: list[Callable[[Callable[[], None]], None]] = []
        self._startup_prompt_running: bool = False

        if (
            self.config.get("engine", "check_updates_on_start", default=False)
            or self.config.get("engine", "auto_update_ytdlp_on_start", default=False)
            or self.config.get("engine", "check_engines_on_start", default=True)
            or self.config.get("engine", "auto_update_engines_on_start", default=False)
            or self.config.get("engine", "check_app_updates_on_start", default=True)
            or self.config.get("notifications", "check_on_start", default=False)
        ):
            wx.CallLater(400, self._silent_startup_update_check)

    # Backwards-compatible properties forwarding to the currently active tab
    @property
    def search_lbl(self) -> wx.StaticText:
        return self._active_tab.search_lbl

    @property
    def search_ctrl(self) -> wx.TextCtrl:
        return self._active_tab.search_ctrl

    @property
    def search_type_choice(self) -> wx.Choice:
        return self._active_tab.search_type_choice

    @property
    def search_btn(self) -> wx.Button:
        return self._active_tab.search_btn

    @property
    def results_lbl(self) -> wx.StaticText:
        return self._active_tab.results_lbl

    @property
    def results_list(self) -> wx.ListCtrl:
        return self._active_tab.results_list

    @property
    def load_more_btn(self) -> CollapsibleButton:
        return self._active_tab.load_more_btn

    @property
    def selection_panel(self) -> CollapsibleActionPanel:
        return self._active_tab.selection_panel

    @property
    def sel_all_btn(self) -> wx.Button:
        return self._active_tab.sel_all_btn

    @property
    def unsel_all_btn(self) -> wx.Button:
        return self._active_tab.unsel_all_btn

    @property
    def sel_audio_btn(self) -> wx.Button:
        return self._active_tab.sel_audio_btn

    @property
    def sel_video_btn(self) -> wx.Button:
        return self._active_tab.sel_video_btn

    @property
    def sel_cancel_btn(self) -> wx.Button:
        return self._active_tab.sel_cancel_btn

    @property
    def results(self) -> list[VideoItem]:
        return self._active_tab.results

    @results.setter
    def results(self, val: list[VideoItem]) -> None:
        self._active_tab.results = val

    @property
    def _raw_results(self) -> list[VideoItem]:
        return self._active_tab._raw_results

    @_raw_results.setter
    def _raw_results(self, val: list[VideoItem]) -> None:
        self._active_tab._raw_results = val

    @property
    def _history(self) -> list:
        return self._active_tab._history

    @property
    def _sort_mode(self) -> str:
        return self._active_tab._sort_mode

    @_sort_mode.setter
    def _sort_mode(self, val: str) -> None:
        self._active_tab._sort_mode = val

    @property
    def _sort_reverse(self) -> bool:
        return self._active_tab._sort_reverse

    @_sort_reverse.setter
    def _sort_reverse(self, val: bool) -> None:
        self._active_tab._sort_reverse = val

    @property
    def _filter_query(self) -> str:
        return self._active_tab._filter_query

    @_filter_query.setter
    def _filter_query(self, val: str) -> None:
        self._active_tab._filter_query = val

    @property
    def _paging_source(self) -> dict[str, Any] | None:
        return self._active_tab._paging_source

    @_paging_source.setter
    def _paging_source(self, val: dict[str, Any] | None) -> None:
        self._active_tab._paging_source = val

    @property
    def _next_start(self) -> int:
        return self._active_tab._next_start

    @_next_start.setter
    def _next_start(self, val: int) -> None:
        self._active_tab._next_start = val

    @property
    def _has_more(self) -> bool:
        return self._active_tab._has_more

    @_has_more.setter
    def _has_more(self, val: bool) -> None:
        self._active_tab._has_more = val

    @property
    def _paging_seq(self) -> int:
        return self._active_tab._paging_seq

    @_paging_seq.setter
    def _paging_seq(self, val: int) -> None:
        self._active_tab._paging_seq = val

    @property
    def _marked_indices(self) -> set[int]:
        return self._active_tab._marked_indices

    @_marked_indices.setter
    def _marked_indices(self, val: set[int]) -> None:
        self._active_tab._marked_indices = val

    @property
    def _mark_mode(self) -> bool:
        return self._active_tab._mark_mode

    @_mark_mode.setter
    def _mark_mode(self, val: bool) -> None:
        self._active_tab._mark_mode = val

    @property
    def _suppress_mark_events(self) -> bool:
        return self._active_tab._suppress_mark_events

    @_suppress_mark_events.setter
    def _suppress_mark_events(self, val: bool) -> None:
        self._active_tab._suppress_mark_events = val

    # ------------------------------------------------------------------
    # UI Construction (Dual Tabs: YouTube + YouTube Music + Shared Player)
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self.root_panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        self.notebook = wx.Notebook(self.root_panel)
        self.tab_yt = SearchListTab(self.notebook, frame=self, tab_key="yt", type_choices=SEARCH_TYPE_CHOICES)
        self.tab_ytm = SearchListTab(self.notebook, frame=self, tab_key="ytm", type_choices=YTM_SEARCH_MODES)
        self.notebook.AddPage(self.tab_yt, _("tab.youtube"))
        self.notebook.AddPage(self.tab_ytm, _("tab.ytmusic"))
        self.notebook.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED, self._on_tab_changed)
        vbox.Add(self.notebook, 1, wx.EXPAND | wx.TOP | wx.LEFT | wx.RIGHT, 4)

        # Non-focusable Video Surface (only shown when actively playing video)
        self.video_panel = NoFocusVideoSurface(self.root_panel, size=(-1, 220))
        self.video_panel._keep_black_surface = True  # type: ignore[attr-defined]
        self.video_panel.SetBackgroundColour(wx.BLACK)
        vbox.Add(self.video_panel, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 8)

        # Non-focusable playback status info row
        info_row = wx.BoxSizer(wx.HORIZONTAL)
        self.now_playing_lbl = wx.StaticText(self.root_panel, label=_("main.player.idle"))
        self.time_lbl = wx.StaticText(self.root_panel, label="0:00 / 0:00")
        self.vol_lbl = wx.StaticText(
            self.root_panel,
            label=f"Vol: {int(self.config.get('playback', 'volume', default=80) or 80)}% | 1.0x",
        )
        info_row.Add(self.now_playing_lbl, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        info_row.Add(self.time_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 10)
        info_row.Add(self.vol_lbl, 0, wx.ALIGN_CENTER_VERTICAL)
        vbox.Add(info_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 8)

        self.root_panel.SetSizer(vbox)

        self.CreateStatusBar()
        self.SetStatusText(_("main.status.ready"))

    def _update_frame_title(self) -> None:
        tab_lbl = _("tab.youtube") if self._active_tab.tab_key == "yt" else _("tab.ytmusic")
        self.SetTitle(f"{_('app.title')} v{APP_VERSION} — {tab_lbl}")

    def _on_tab_changed(self, event: wx.BookCtrlEvent) -> None:
        idx = event.GetSelection()
        self._active_tab = self.tab_ytm if idx == 1 else self.tab_yt
        self._sync_sort_menu_checks()
        self._sync_active_section_marks()
        self._update_frame_title()
        event.Skip()

    def _switch_to_tab(self, tab: SearchListTab, focus_search: bool = False) -> None:
        idx = 1 if tab.tab_key == "ytm" else 0
        if self.notebook.GetSelection() != idx:
            self.notebook.ChangeSelection(idx)
        self._active_tab = tab
        self._sync_sort_menu_checks()
        self._sync_active_section_marks()
        self._update_frame_title()
        if focus_search:
            tab.search_ctrl.SetFocus()
            tab.search_ctrl.SelectAll()

    def _lbl_with_hk(self, text: str, action: str | None = None) -> str:
        if not action:
            return text
        sc = self.hotkeys.get_shortcut(action)
        if not sc:
            return text
        return f"{text} [{format_shortcut_display(sc)}]"

    def _add_section_item(
        self,
        menu: wx.Menu,
        sec_id: str,
        tab_key: str,
        label: str,
        handler: Callable[[], None],
        enabled: bool = True,
    ) -> wx.MenuItem:
        if not enabled:
            item = menu.Append(wx.ID_ANY, f"{label} ({_('menu.requires_google')})")
            item.Enable(False)
            return item
        item = menu.AppendCheckItem(wx.ID_ANY, label)
        self.Bind(wx.EVT_MENU, lambda _e: handler(), item)
        self._section_menu_items[sec_id] = (tab_key, item)
        return item

    def _source_section_id(self, src: dict[str, Any] | None) -> str:
        if not src:
            return ""
        kind = str(src.get("kind") or "")
        if kind == "ytm_browse":
            bid = str(src.get("browse_id") or "")
            return f"ytm_browse:{bid}" if bid else ""
        return kind

    def _sync_active_section_marks(self) -> None:
        yt_sec = self._source_section_id(self.tab_yt._paging_source)
        ytm_sec = self._source_section_id(self.tab_ytm._paging_source)
        for sec_id, (tkey, mit) in self._section_menu_items.items():
            try:
                active = (ytm_sec if tkey == "ytm" else yt_sec) == sec_id
                mit.Check(active)
            except Exception:
                pass

    def _build_menubar(self) -> None:
        signed_in = self.auth.is_google_signed_in()
        has_subs_access = signed_in or bool(self.auth.get_subscriptions())
        self._section_menu_items = {}
        mb = wx.MenuBar()

        # File
        m_file = wx.Menu()
        self._add_menu_item(m_file, _("menu.file.open_url"), self._open_url_dialog)
        self._add_menu_item(m_file, self._lbl_with_hk(_("menu.file.downloads"), "open_downloads"), self._open_downloads_dialog)
        m_file.AppendSeparator()
        self._add_menu_item(m_file, _("menu.account.manage"), self._open_account_dialog)
        self._add_menu_item(m_file, self._lbl_with_hk(_("menu.file.settings"), "open_settings"), self._open_settings)
        self._add_menu_item(m_file, self._lbl_with_hk(_("menu.file.minimize_tray"), "minimize_tray"), self._minimize_to_tray)
        m_file.AppendSeparator()
        self._add_menu_item(m_file, _("menu.file.exit"), self._quit_app)
        mb.Append(m_file, _("menu.file"))

        # YouTube (Feeds, Subscriptions, Playlists, History & Search Filters)
        m_yt = wx.Menu()
        m_feeds = wx.Menu()
        self._add_section_item(m_feeds, "home_feed", "yt", self._lbl_with_hk(_("menu.view.home_feed"), "home_feed"), self._show_home_feed, enabled=signed_in)
        self._add_section_item(m_feeds, "shorts_feed", "yt", self._lbl_with_hk(_("menu.view.shorts_feed"), "shorts_feed"), self._show_shorts_feed)
        self._add_section_item(m_feeds, "live_feed", "yt", self._lbl_with_hk(_("menu.youtube.live_feed"), "live_feed"), self._show_live_feed)
        self._add_section_item(m_feeds, "related_videos", "yt", self._lbl_with_hk(_("menu.view.related_videos"), "related_videos"), self._show_related_videos)
        m_yt.AppendSubMenu(m_feeds, _("menu.view.feeds_sub"))
        m_yt.AppendSeparator()
        self._add_section_item(m_yt, "subscriptions", "yt", self._lbl_with_hk(_("menu.view.channels"), "load_subscriptions"), self._show_subscribed_channels, enabled=has_subs_access)
        self._add_section_item(m_yt, "subs_feed", "yt", self._lbl_with_hk(_("menu.view.subs_feed"), "subs_feed"), self._show_subscriptions_feed, enabled=has_subs_access)
        self._add_section_item(m_yt, "new_uploads", "yt", self._lbl_with_hk(_("menu.view.new_uploads"), "check_new_uploads"), lambda: self._check_new_uploads(interactive=True), enabled=has_subs_access)
        self._add_section_item(m_yt, "my_playlists", "yt", _("menu.view.playlists"), self._show_google_playlists, enabled=signed_in)
        self._add_section_item(m_yt, "watch_later", "yt", _("menu.view.watch_later"), self._show_google_watch_later, enabled=signed_in)
        self._add_section_item(m_yt, "liked", "yt", _("menu.view.liked"), self._show_google_liked, enabled=signed_in)
        self._add_section_item(m_yt, "favorites", "yt", _("menu.view.favorites"), lambda: self._show_favorites(tab_key="yt"))
        self._add_section_item(m_yt, "history", "yt", _("menu.view.history"), lambda: self._show_watch_history(tab_key="yt"))
        m_yt.AppendSeparator()
        self._add_menu_item(m_yt, _("menu.youtube.search_filters"), self._open_search_filters_dialog)
        mb.Append(m_yt, _("menu.youtube"))

        # YouTube Music (Browse, Moods, Library, Favorites & History — search is built into tab!)
        m_ytm = wx.Menu()
        self._add_section_item(m_ytm, "ytm_browse:FEmusic_home", "ytm", _("menu.ytm.home"), lambda: self._show_ytm_browse("FEmusic_home"))
        self._add_section_item(m_ytm, "ytm_browse:FEmusic_explore", "ytm", _("menu.ytm.explore"), lambda: self._show_ytm_browse("FEmusic_explore"))
        self._add_section_item(m_ytm, "ytm_browse:FEmusic_charts", "ytm", _("menu.ytm.charts"), lambda: self._show_ytm_browse("FEmusic_charts"))
        self._add_section_item(m_ytm, "ytm_browse:FEmusic_moods_and_genres_category", "ytm", _("menu.ytm.moods"), self._show_ytm_moods)
        m_ytm.AppendSeparator()
        self._add_section_item(m_ytm, "ytm_liked", "ytm", _("menu.ytm.liked"), self._show_ytm_liked_music, enabled=signed_in)
        self._add_section_item(m_ytm, "ytm_browse:FEmusic_library_landing", "ytm", _("menu.ytm.library"), lambda: self._show_ytm_browse("FEmusic_library_landing", require_auth=True), enabled=signed_in)
        m_ytm.AppendSeparator()
        self._add_section_item(m_ytm, "favorites", "ytm", _("menu.ytm.favorites"), lambda: self._show_favorites(tab_key="ytm"))
        self._add_section_item(m_ytm, "history", "ytm", _("menu.ytm.history"), lambda: self._show_watch_history(tab_key="ytm"))
        mb.Append(m_ytm, _("menu.ytmusic"))

        # View (Sort, Filter & Search History + Tab Switch for Active Tab)
        m_view = wx.Menu()
        m_sort = wx.Menu()
        self._sort_menu_items = {}
        for mode, lbl_key, hk_act in (
            ("default", "menu.sort.default", "sort_default"),
            ("title", "menu.sort.title", "sort_title"),
            ("channel", "menu.sort.channel", "sort_channel"),
            ("duration", "menu.sort.duration", "sort_duration"),
            ("date", "menu.sort.date", "sort_date"),
        ):
            mit = m_sort.AppendRadioItem(wx.ID_ANY, self._lbl_with_hk(_(lbl_key), hk_act))
            self.Bind(wx.EVT_MENU, lambda _e, m=mode: self._set_sort_mode(m, toggle_if_same=False), mit)
            self._sort_menu_items[mode] = mit
        m_sort.AppendSeparator()
        self._sort_reverse_menu_item = m_sort.AppendCheckItem(wx.ID_ANY, _("menu.sort.reverse"))
        self.Bind(wx.EVT_MENU, self._on_toggle_sort_reverse_menu, self._sort_reverse_menu_item)
        self._sync_sort_menu_checks()
        m_view.AppendSubMenu(m_sort, _("menu.view.sort"))
        self._add_menu_item(m_view, self._lbl_with_hk(_("menu.view.filter_list"), "filter_list"), self._prompt_filter_list)
        self._add_menu_item(m_view, self._lbl_with_hk(_("menu.view.search_history"), "search_history"), self._open_search_history)
        m_view.AppendSeparator()
        self._add_menu_item(m_view, _("menu.view.switch_tab"), self._toggle_active_tab)
        mb.Append(m_view, _("menu.view"))
        self._sync_active_section_marks()

        # Playback
        m_pb = wx.Menu()
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.play_video"), "play_video"), lambda: self._play_selected(audio_only=False))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.play_audio"), "play_audio_only"), lambda: self._play_selected(audio_only=True))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.pause"), "toggle_pause"), self._action_toggle_pause)
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.stop"), "stop_playback"), self._action_stop)
        m_pb.AppendSeparator()
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.next"), "next_track"), lambda: self._play_relative_track(1))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.prev"), "prev_track"), lambda: self._play_relative_track(-1))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.chapters"), "chapters_list"), self._open_chapters_dialog)
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.next_chapter"), "next_chapter"), lambda: self._jump_relative_chapter(1))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.prev_chapter"), "prev_chapter"), lambda: self._jump_relative_chapter(-1))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.goto_time"), "goto_time"), self._open_goto_time_dialog)
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.bookmark_add"), "bookmark_add"), self._add_bookmark_here)
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.bookmarks_list"), "bookmarks_list"), self._open_bookmarks_dialog)
        self._add_menu_item(m_pb, _("ctx.select_audio_track"), self._select_audio_track_for_selected)
        m_pb.AppendSeparator()
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.announce_time"), "announce_time"), self._action_announce_time)
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.fullscreen"), "fullscreen_toggle"), self._toggle_fullscreen)
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.sleep_timer"), "sleep_timer"), self._open_sleep_timer_dialog)
        m_pb.AppendSeparator()
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.seek_back"), "seek_backward"), lambda: self._action_seek(big=False, forward=False))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.seek_fwd"), "seek_forward"), lambda: self._action_seek(big=False, forward=True))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.speed_down"), "speed_down"), lambda: self._action_speed(-1))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.speed_up"), "speed_up"), lambda: self._action_speed(1))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.speed_reset"), "speed_reset"), self._action_speed_reset)
        m_pb.AppendSeparator()
        m_rep = wx.Menu()
        self._repeat_menu_items = {}
        for rep_mode, rep_key in (
            ("off", "settings.repeat.off"),
            ("one", "settings.repeat.one"),
            ("all", "settings.repeat.all"),
        ):
            rit = m_rep.AppendRadioItem(wx.ID_ANY, _(rep_key))
            self.Bind(wx.EVT_MENU, lambda _e, m=rep_mode: self._set_repeat_mode(m), rit)
            self._repeat_menu_items[rep_mode] = rit
        m_rep.AppendSeparator()
        self._add_menu_item(m_rep, self._lbl_with_hk(_("menu.playback.cycle_repeat"), "cycle_repeat"), self._cycle_repeat_mode)
        m_pb.AppendSubMenu(m_rep, _("settings.pb_repeat"))
        self._shuffle_menu_item = m_pb.AppendCheckItem(wx.ID_ANY, self._lbl_with_hk(_("menu.playback.shuffle"), "toggle_shuffle"))
        self.Bind(wx.EVT_MENU, self._on_shuffle_menu, self._shuffle_menu_item)
        self._sync_playback_menu_checks()
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.equalizer"), "equalizer"), self._open_equalizer_dialog)
        m_pb.AppendSeparator()
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.vol_up"), "volume_up"), lambda: self._action_volume(5))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.vol_down"), "volume_down"), lambda: self._action_volume(-5))
        self._add_menu_item(m_pb, self._lbl_with_hk(_("menu.playback.mute"), "mute_toggle"), self._action_mute)
        mb.Append(m_pb, _("menu.playback"))

        # Help
        m_help = wx.Menu()
        self._add_menu_item(m_help, self._lbl_with_hk(_("menu.help.user_guide"), "open_user_guide"), self._open_user_guide_dialog)
        self._add_menu_item(m_help, _("menu.help.whatsnew"), self._open_whatsnew_dialog)
        self._add_menu_item(m_help, _("about.license_btn"), self._open_license_dialog)
        m_help.AppendSeparator()
        self._add_menu_item(m_help, _("menu.help.app_update"), self._check_app_updates_interactive)
        self._add_menu_item(m_help, _("menu.help.ytdlp_update"), self._check_ytdlp_updates_interactive)
        m_help.AppendSeparator()
        self._add_menu_item(m_help, _("menu.help.about"), self._show_about)
        mb.Append(m_help, _("menu.help"))

        old_mb = self.GetMenuBar()
        self.SetMenuBar(mb)
        if old_mb:
            old_mb.Destroy()

    def _add_menu_item(self, menu: wx.Menu, label: str, handler: Callable[[], None]) -> wx.MenuItem:
        item = menu.Append(wx.ID_ANY, label)
        self.Bind(wx.EVT_MENU, lambda _e: handler(), item)
        return item

    def _add_auth_menu_item(
        self,
        menu: wx.Menu,
        label: str,
        handler: Callable[[], None],
        enabled: bool,
    ) -> wx.MenuItem:
        if enabled:
            return self._add_menu_item(menu, label, handler)
        item = menu.Append(wx.ID_ANY, f"{label} ({_('menu.requires_google')})")
        item.Enable(False)
        return item

    def _apply_video_panel_visibility(self) -> None:
        show_panel = bool(self.config.get("playback", "show_video_panel", default=False))
        playing_video = hasattr(self, "player") and self.player.has_media() and not self.player.is_audio_only()
        visible = playing_video and (show_panel or self._forced_video)
        self.video_panel.Show(visible)
        self.root_panel.Layout()

    def _open_license_dialog(self) -> None:
        with LicenseDialog(self, require_accept=False) as dlg:
            dlg.ShowModal()

    # ------------------------------------------------------------------
    # Hotkeys Handling (Layout-Independent, Editable, Respects Focus)
    # ------------------------------------------------------------------

    def _on_char_hook(self, event: wx.KeyEvent) -> None:
        shortcut = key_event_to_shortcut(event)
        if not shortcut:
            event.Skip()
            return

        focused = self.FindFocus()
        in_text_input = isinstance(focused, (wx.TextCtrl, wx.SpinCtrl, wx.ComboBox))

        if focused is self.search_ctrl and shortcut == "Return":
            self._start_search()
            return

        if focused is self.search_ctrl and shortcut == "Alt+Down":
            self._open_search_history()
            return

        if shortcut == "Escape" and self.IsFullScreen():
            self._toggle_fullscreen()
            return

        if shortcut == "Alt+Return" and self.player.has_media() and not self.player.is_audio_only():
            if not in_text_input or self.IsFullScreen():
                self._toggle_fullscreen()
                return

        if focused is self.search_btn and shortcut in ("Return", "Space"):
            event.Skip()
            return

        if isinstance(focused, wx.Choice) and shortcut in ("Return", "Space", "Up", "Down", "Left", "Right"):
            event.Skip()
            return

        if isinstance(focused, wx.Notebook) and shortcut in ("Left", "Right", "Up", "Down", "Home", "End"):
            event.Skip()
            return

        if in_text_input and shortcut in TEXT_SAFE_PASS_KEYS:
            event.Skip()
            return

        if shortcut == "MediaPlayPause":
            if self.player.has_media():
                self._action_toggle_pause()
            else:
                self._play_selected(audio_only=None)
            return
        if shortcut == "MediaStop":
            if self.player.has_media():
                self._action_stop()
            return
        if shortcut == "MediaNext":
            self._play_relative_track(1)
            return
        if shortcut == "MediaPrev":
            self._play_relative_track(-1)
            return

        if focused is self.results_list and shortcut == "Space" and self._mark_mode and not self.player.has_media():
            self._toggle_mark_selected()
            return

        action = self.hotkeys.match(shortcut)
        if not action:
            if shortcut == "Escape" and self._mark_mode and not self.player.has_media():
                self._exit_mark_mode(announce=True)
                return
            event.Skip()
            return

        if action == "toggle_pause":
            if not self.player.has_media():
                return
            self._action_toggle_pause()
            return

        if action == "stop_playback":
            if self.player.has_media():
                self._action_stop()
            elif self._mark_mode:
                self._exit_mark_mode(announce=True)
            else:
                event.Skip()
            return

        self._dispatch_action(action)

    def _register_media_hotkeys(self) -> None:
        if sys.platform != "win32" or self._media_hotkey_ids:
            return
        for hk_id, (_action, vk) in self._MEDIA_HOTKEY_MAP.items():
            try:
                if self.RegisterHotKey(hk_id, 0, vk):
                    self._media_hotkey_ids.append(hk_id)
            except Exception:
                pass

    def _unregister_media_hotkeys(self, force: bool = False) -> None:
        if not force and bool(self.config.get("global_hotkeys_enabled", default=False)):
            return
        if sys.platform != "win32" or not self._media_hotkey_ids:
            return
        for hk_id in list(self._media_hotkey_ids):
            try:
                self.UnregisterHotKey(hk_id)
            except Exception:
                pass
        self._media_hotkey_ids.clear()

    def _register_tray_restore_hotkey(self) -> None:
        if sys.platform != "win32" or self._tray_restore_hotkey_active:
            return
        sc = self.hotkeys.get_shortcut("minimize_tray")
        parsed = shortcut_to_win32(sc) if sc else None
        if not parsed:
            return
        mods, vk = parsed
        try:
            if self.RegisterHotKey(self._tray_restore_hotkey_id, mods, vk):
                self._tray_restore_hotkey_active = True
        except Exception:
            pass

    def _unregister_tray_restore_hotkey(self) -> None:
        if sys.platform != "win32" or not self._tray_restore_hotkey_active:
            return
        try:
            self.UnregisterHotKey(self._tray_restore_hotkey_id)
        except Exception:
            pass
        self._tray_restore_hotkey_active = False

    def _unregister_custom_global_hotkeys(self) -> None:
        if sys.platform != "win32" or not self._global_hotkey_actions:
            return
        for hk_id in list(self._global_hotkey_actions):
            try:
                self.UnregisterHotKey(hk_id)
            except Exception:
                pass
        self._global_hotkey_actions.clear()

    def _sync_global_hotkeys(self) -> None:
        self._unregister_custom_global_hotkeys()
        if sys.platform != "win32":
            return
        if not bool(self.config.get("global_hotkeys_enabled", default=False)):
            if not (hasattr(self, "player") and self.player.has_media()):
                self._unregister_media_hotkeys(force=True)
            return
        self._register_media_hotkeys()
        cfg_map = self.config.get("global_hotkeys", default=DEFAULT_GLOBAL_HOTKEYS) or DEFAULT_GLOBAL_HOTKEYS
        for idx, action in enumerate(GLOBAL_HOTKEY_ORDER):
            entry = cfg_map.get(action, DEFAULT_GLOBAL_HOTKEYS.get(action, {}))
            if not entry.get("enabled", True):
                continue
            sc = str(entry.get("shortcut") or "")
            parsed = shortcut_to_win32(sc)
            if not parsed:
                continue
            mods, vk = parsed
            hk_id = 9201 + idx
            try:
                if self.RegisterHotKey(hk_id, mods, vk):
                    self._global_hotkey_actions[hk_id] = action
            except Exception:
                pass

    def _read_clipboard_url(self) -> str:
        text = ""
        try:
            if wx.TheClipboard.Open():
                try:
                    data = wx.TextDataObject()
                    if wx.TheClipboard.GetData(data):
                        text = data.GetText().strip()
                finally:
                    wx.TheClipboard.Close()
        except Exception:
            pass
        if text and ("youtube.com/" in text.lower() or "youtu.be/" in text.lower()):
            return text.splitlines()[0].strip()
        return ""

    def _global_download(self, mode: str) -> None:
        if not self.IsActive():
            clip_url = self._read_clipboard_url()
            if clip_url:
                self._download_pasted_url(clip_url, mode)
                return
            if self._current_item and self._current_item.url:
                self.download_manager.start_download(
                    self._current_item.title,
                    self._current_item.url,
                    mode,
                    allow_playlist=False,
                )
                return
        self._download_selected(mode)

    def _on_global_media_hotkey(self, event: wx.KeyEvent) -> None:
        hk_id = event.GetId()
        if hk_id == self._tray_restore_hotkey_id:
            self._restore_from_tray()
            return
        if hk_id in self._MEDIA_HOTKEY_MAP:
            action = self._MEDIA_HOTKEY_MAP[hk_id][0]
        elif hk_id in self._global_hotkey_actions:
            action = self._global_hotkey_actions[hk_id]
        else:
            event.Skip()
            return

        if action == "toggle_pause":
            if self.player.has_media():
                self._action_toggle_pause()
            else:
                self._play_selected(audio_only=None)
        elif action == "stop_playback":
            if self.player.has_media():
                self._action_stop()
        elif action == "next_track":
            self._play_relative_track(1)
        elif action == "prev_track":
            self._play_relative_track(-1)
        elif action == "seek_backward":
            self._action_seek(big=False, forward=False)
        elif action == "seek_forward":
            self._action_seek(big=False, forward=True)
        elif action == "download_audio":
            self._global_download("audio")
        elif action == "download_video":
            self._global_download("video")

    def _dispatch_action(self, action: str) -> None:
        handlers: dict[str, Callable[[], None]] = {
            "play_selected": lambda: self._play_selected(audio_only=None),
            "play_video": lambda: self._play_selected(audio_only=False),
            "play_audio_only": lambda: self._play_selected(audio_only=True),
            "toggle_pause": self._action_toggle_pause,
            "stop_playback": self._action_stop,
            "next_track": lambda: self._play_relative_track(1),
            "prev_track": lambda: self._play_relative_track(-1),
            "seek_backward": lambda: self._action_seek(big=False, forward=False),
            "seek_forward": lambda: self._action_seek(big=False, forward=True),
            "seek_backward_big": lambda: self._action_seek(big=True, forward=False),
            "seek_forward_big": lambda: self._action_seek(big=True, forward=True),
            "volume_up": lambda: self._action_volume(5),
            "volume_down": lambda: self._action_volume(-5),
            "mute_toggle": self._action_mute,
            "speed_down": lambda: self._action_speed(-1),
            "speed_up": lambda: self._action_speed(1),
            "speed_reset": self._action_speed_reset,
            "go_back": self._go_back,
            "download_audio": lambda: self._download_selected("audio"),
            "download_video": lambda: self._download_selected("video"),
            "toggle_mark_item": self._toggle_mark_selected,
            "announce_downloads": self._announce_downloads,
            "open_downloads": self._open_downloads_dialog,
            "view_description": self._view_description,
            "view_comments": self._view_comments,
            "like_video": lambda: self._toggle_rate_selected("like"),
            "dislike_video": lambda: self._toggle_rate_selected("dislike"),
            "favorite_toggle": self._toggle_favorite_selected,
            "open_channel": self._open_selected_channel,
            "open_channel_playlists": self._open_selected_channel_playlists,
            "subscribe_local": self._toggle_subscribe_selected,
            "copy_url": self._copy_selected_url,
            "open_in_browser": self._open_selected_in_browser,
            "focus_search": self._focus_search,
            "search_history": self._open_search_history,
            "filter_list": self._prompt_filter_list,
            "load_subscriptions": self._show_subscribed_channels,
            "subs_feed": self._show_subscriptions_feed,
            "home_feed": self._show_home_feed,
            "shorts_feed": self._show_shorts_feed,
            "live_feed": self._show_live_feed,
            "related_videos": self._show_related_videos,
            "announce_time": self._action_announce_time,
            "chapters_list": self._open_chapters_dialog,
            "next_chapter": lambda: self._jump_relative_chapter(1),
            "prev_chapter": lambda: self._jump_relative_chapter(-1),
            "fullscreen_toggle": self._toggle_fullscreen,
            "sleep_timer": self._open_sleep_timer_dialog,
            "sort_default": lambda: self._set_sort_mode("default", toggle_if_same=False),
            "sort_title": lambda: self._set_sort_mode("title"),
            "sort_channel": lambda: self._set_sort_mode("channel"),
            "sort_duration": lambda: self._set_sort_mode("duration"),
            "sort_date": lambda: self._set_sort_mode("date"),
            "open_settings": self._open_settings,
            "open_user_guide": self._open_user_guide_dialog,
            "minimize_tray": self._minimize_to_tray,
            "cycle_repeat": self._cycle_repeat_mode,
            "toggle_shuffle": self._toggle_shuffle,
            "equalizer": self._open_equalizer_dialog,
            "check_new_uploads": lambda: self._check_new_uploads(interactive=True),
            "goto_time": self._open_goto_time_dialog,
            "bookmark_add": self._add_bookmark_here,
            "bookmarks_list": self._open_bookmarks_dialog,
        }
        fn = handlers.get(action)
        if fn:
            fn()

    def _toggle_active_tab(self) -> None:
        nxt = self.tab_ytm if self._active_tab is self.tab_yt else self.tab_yt
        self._switch_to_tab(nxt, focus_search=False)
        nxt.results_list.SetFocus() if nxt.results else nxt.search_ctrl.SetFocus()
        tab_lbl = _("tab.youtube") if nxt.tab_key == "yt" else _("tab.ytmusic")
        speaker.say(_("tab.switched", tab=tab_lbl), category="actions")

    def _open_search_filters_dialog(self) -> None:
        self._switch_to_tab(self.tab_yt, focus_search=False)
        with SearchFiltersDialog(self, self.tab_yt._search_filters) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                self.tab_yt._search_filters = dlg.get_filters()
                self.tab_yt.sync_filters_button_label()
                if self.tab_yt.search_ctrl.GetValue().strip():
                    self._start_search(tab=self.tab_yt)

    def _focus_search(self) -> None:
        self.search_ctrl.SetFocus()
        self.search_ctrl.SelectAll()

    # ------------------------------------------------------------------
    # Results List, Navigation History & Grouped Context Menu
    # ------------------------------------------------------------------

    def _get_selected_item(self, tab: SearchListTab | None = None) -> VideoItem | None:
        t = tab or self._active_tab
        idx = t.results_list.GetFirstSelected()
        if 0 <= idx < len(t.results):
            return t.results[idx]
        return None

    def _get_page_limit(self) -> int:
        val = self.config.get("search_limit", default=50)
        return 0 if val in (0, "0") else int(val or 50)

    def _update_load_more_btn(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        page_size = self._get_page_limit()
        show = bool(t._has_more and page_size > 0 and t._paging_source is not None)
        if show:
            t.load_more_btn.SetLabel(_("main.load_more", count=page_size))
            t.load_more_btn.Enable()
            t.load_more_btn.Show(True)
        else:
            t.load_more_btn.Disable()
            t.load_more_btn.Hide()
        t.Layout()

    def _sync_sort_menu_checks(self) -> None:
        item = self._sort_menu_items.get(self._active_tab._sort_mode)
        if item is not None:
            item.Check(True)
        if self._sort_reverse_menu_item is not None:
            self._sort_reverse_menu_item.Check(self._active_tab._sort_reverse)

    def _on_results_col_click(self, event: wx.ListEvent, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        col_map = {0: "title", 1: "channel", 2: "duration", 3: "date"}
        mode = col_map.get(event.GetColumn())
        if mode:
            self._set_sort_mode(mode, toggle_if_same=True, tab=t)

    def _on_toggle_sort_reverse_menu(self, _event: wx.CommandEvent) -> None:
        t = self._active_tab
        t._sort_reverse = bool(self._sort_reverse_menu_item.IsChecked()) if self._sort_reverse_menu_item else (not t._sort_reverse)
        self._apply_live_sort(announce=True, tab=t)

    def _set_sort_mode(self, mode: str, toggle_if_same: bool = True, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if mode == t._sort_mode and toggle_if_same:
            t._sort_reverse = not t._sort_reverse
        else:
            t._sort_mode = mode
            t._sort_reverse = (mode == "date")
        if t is self._active_tab:
            self._sync_sort_menu_checks()
        self._apply_live_sort(announce=True, tab=t)

    @staticmethod
    def _parse_date_sort_key(item: VideoItem) -> float:
        if item.published_ts:
            v = float(item.published_ts)
            if 19000000 <= v <= 29999999:
                y, rest = divmod(int(v), 10000)
                m, d = divmod(rest, 100)
                try:
                    return datetime.datetime(y, max(1, m), max(1, d), tzinfo=datetime.timezone.utc).timestamp()
                except ValueError:
                    pass
            return v
        pub = (item.published or "").strip()
        if not pub:
            return 0.0
        m = re.fullmatch(r"(\d{2})\.(\d{2})\.(\d{4})", pub)
        if m:
            try:
                return datetime.datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), tzinfo=datetime.timezone.utc).timestamp()
            except ValueError:
                return 0.0
        low = pub.lower()
        rel = re.search(r"(\d+)\s+(sec|second|min|minute|hour|day|week|month|year|сек|мин|час|дн|ден|нед|мес|год|лет|san|dəq|dak|saat|gün|həft|haf|ay|il|yıl)", low)
        if rel:
            num = float(rel.group(1))
            unit = rel.group(2)
            mult = 1.0
            if unit.startswith(("min", "мин", "dəq", "dak")):
                mult = 60.0
            elif unit.startswith(("hour", "час", "saat")):
                mult = 3600.0
            elif unit.startswith(("day", "дн", "ден", "gün")):
                mult = 86400.0
            elif unit.startswith(("week", "нед", "həft", "haf")):
                mult = 7 * 86400.0
            elif unit.startswith(("month", "мес", "ay")):
                mult = 30 * 86400.0
            elif unit.startswith(("year", "год", "лет", "il", "yıl")):
                mult = 365 * 86400.0
            return time.time() - num * mult
        return 0.0

    def _sort_items(self, items: list[VideoItem], tab: SearchListTab | None = None) -> list[VideoItem]:
        t = tab or self._active_tab
        base = list(items)
        q = (t._filter_query or "").strip().casefold()
        if q:
            base = [
                it
                for it in base
                if q in (it.title or "").casefold() or q in (it.channel or "").casefold()
            ]
        if t._sort_mode == "default":
            return list(reversed(base)) if t._sort_reverse else base
        if t._sort_mode == "title":
            return sorted(base, key=lambda it: (it.title or "").casefold(), reverse=t._sort_reverse)
        if t._sort_mode == "channel":
            return sorted(base, key=lambda it: ((it.channel or "").casefold(), (it.title or "").casefold()), reverse=t._sort_reverse)
        if t._sort_mode == "duration":
            return sorted(base, key=lambda it: (float(it.duration_sec or 0.0), (it.title or "").casefold()), reverse=t._sort_reverse)
        if t._sort_mode == "date":
            return sorted(base, key=lambda it: (self._parse_date_sort_key(it), (it.title or "").casefold()), reverse=t._sort_reverse)
        return base

    def _prompt_filter_list(self) -> None:
        t = self._active_tab
        if not t._raw_results:
            speaker.say(_("filter.no_results"), category="search")
            return
        with wx.TextEntryDialog(
            self,
            _("filter.prompt"),
            _("filter.title"),
            value=t._filter_query,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            t._filter_query = dlg.GetValue().strip()
        self._apply_live_sort(announce=False, tab=t)
        if t._filter_query:
            self._announce_status(
                _("filter.applied", query=t._filter_query, count=len(t.results)),
                category="search",
            )
        else:
            self._announce_status(_("filter.cleared", count=len(t.results)), category="search")

    def _open_search_history(self) -> None:
        t = self._active_tab
        queries = self.auth.get_search_history()
        with SearchHistoryDialog(self, queries, on_clear=self.auth.clear_search_history) as dlg:
            if dlg.ShowModal() == wx.ID_OK and dlg.selected_query:
                t.search_ctrl.SetValue(dlg.selected_query)
                self._start_search(tab=t)

    def _apply_live_sort(self, announce: bool = True, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if not t._raw_results:
            if announce:
                dir_lbl = _("menu.sort.desc") if t._sort_reverse else _("menu.sort.asc")
                mode_lbl = _(f"menu.sort.{t._sort_mode}")
                self._announce_status(_("msg.sorted_by", mode=mode_lbl, dir=dir_lbl), category="search")
            return
        sel = self._get_selected_item(tab=t)
        sel_key = (sel.video_id or sel.url) if sel else ""
        marked_keys = {
            (t.results[idx].video_id or t.results[idx].url)
            for idx in t._marked_indices
            if 0 <= idx < len(t.results)
        }
        sorted_items = self._sort_items(t._raw_results, tab=t)
        t.results = sorted_items

        t._suppress_mark_events = True
        try:
            t.results_list.DeleteAllItems()
            new_sel = 0
            new_marked: set[int] = set()
            for idx, item in enumerate(sorted_items):
                row = self._insert_result_row(t, idx, item)
                k = item.video_id or item.url
                if k and k == sel_key:
                    new_sel = idx
                if t._mark_mode and t.results_list.HasCheckBoxes() and k and k in marked_keys:
                    t.results_list.CheckItem(row, True)
                    new_marked.add(idx)
            t._marked_indices = new_marked
        finally:
            t._suppress_mark_events = False

        if sorted_items:
            t.results_list.Select(new_sel)
            t.results_list.Focus(new_sel)
        if announce:
            dir_lbl = _("menu.sort.desc") if t._sort_reverse else _("menu.sort.asc")
            mode_lbl = _(f"menu.sort.{t._sort_mode}")
            self._announce_status(_("msg.sorted_by", mode=mode_lbl, dir=dir_lbl), category="search")

    def _format_results_heading(self, src: dict[str, Any] | None, tab_key: str = "yt") -> str:
        if not src:
            return _("main.results_label")
        kind = str(src.get("kind") or "")
        if kind == "search":
            q = str(src.get("query") or "")
            stype = str(src.get("search_type") or "video")
            type_key = dict(SEARCH_TYPE_CHOICES).get(stype, "main.search_type.video")
            if stype == "video":
                return _("main.header.search_yt", query=q)
            return _("main.header.search_yt_typed", query=q, type=_(type_key))
        if kind == "channel_search":
            q = str(src.get("query") or "")
            ch = str(src.get("title") or src.get("target") or "")
            return _("main.header.channel_search", channel=ch, query=q)
        if kind == "ytm_search":
            q = str(src.get("query") or "")
            return _("main.header.search_ytm", query=q)
        if kind == "ytm_browse":
            bid = str(src.get("browse_id") or "")
            if src.get("title"):
                return f"YouTube Music: {src['title']}"
            map_key = {
                "FEmusic_home": "menu.ytm.home",
                "FEmusic_explore": "menu.ytm.explore",
                "FEmusic_charts": "menu.ytm.charts",
                "FEmusic_library_landing": "menu.ytm.library",
            }.get(bid)
            return f"YouTube Music: {_(map_key)}" if map_key else "YouTube Music"
        if kind == "ytm_liked":
            return f"YouTube Music: {_('menu.ytm.liked')}"
        if kind == "ytm_radio":
            t = str(src.get("title") or "")
            return _("main.header.ytm_radio", title=t) if t else _("ctx.ytm_radio")
        if kind == "home_feed":
            return _("menu.view.home_feed")
        if kind == "shorts_feed":
            return _("menu.view.shorts_feed")
        if kind == "live_feed":
            return _("menu.youtube.live_feed")
        if kind == "related_videos":
            t = str(src.get("title") or "")
            return _("main.header.related", title=t) if t else _("menu.view.related_videos")
        if kind == "subs_feed":
            return _("menu.view.subs_feed")
        if kind == "subscriptions":
            return _("menu.view.channels")
        if kind == "new_uploads":
            return _("menu.view.new_uploads")
        if kind == "my_playlists":
            return _("menu.view.playlists")
        if kind == "watch_later":
            return _("menu.view.watch_later")
        if kind == "liked":
            return _("menu.view.liked")
        if kind == "favorites":
            return _("menu.ytm.favorites") if (src.get("tab") == "ytm" or tab_key == "ytm") else _("menu.view.favorites")
        if kind == "history":
            return _("menu.ytm.history") if (src.get("tab") == "ytm" or tab_key == "ytm") else _("menu.view.history")
        if kind == "playlist":
            t = str(src.get("title") or "")
            return _("main.header.playlist", title=t) if t else _("main.header.playlist_default")
        if kind in ("channel_videos", "channel_streams", "channel_shorts", "channel_podcasts", "channel_playlists"):
            t = str(src.get("title") or src.get("target") or "")
            tab_lbl_key = {
                "channel_videos": "ctx.open_channel",
                "channel_streams": "ctx.open_channel_streams",
                "channel_shorts": "ctx.open_channel_shorts",
                "channel_podcasts": "ctx.open_channel_podcasts",
                "channel_playlists": "ctx.open_channel_playlists",
            }[kind]
            return f"{t} — {_(tab_lbl_key)}" if t else _(tab_lbl_key)
        return _("main.results_label")

    @staticmethod
    def _insert_result_row(tab: SearchListTab, idx: int, item: VideoItem) -> int:
        row = tab.results_list.InsertItem(idx, item.title)
        tab.results_list.SetItem(row, 1, item.channel)
        tab.results_list.SetItem(row, 2, item.duration_str)
        tab.results_list.SetItem(row, 3, localize_relative_time(item.published))
        return row

    def _set_results(
        self,
        items: list[VideoItem],
        announce: bool = True,
        push_history: bool = True,
        select_idx: int = 0,
        has_more: bool = False,
        paging_source: dict[str, Any] | None = None,
        next_start: int | None = None,
        tab: SearchListTab | None = None,
    ) -> None:
        t = tab or self._active_tab
        if push_history and t._raw_results:
            prev_sel = max(0, t.results_list.GetFirstSelected())
            t._history.append(
                (list(t._raw_results), prev_sel, t._paging_source, t._next_start, t._has_more)
            )
            if len(t._history) > 25:
                t._history.pop(0)

        t._paging_seq += 1
        t._auto_loading_more = False
        t._autoplay_after_load = False
        self._exit_mark_mode(announce=False, refocus=False, tab=t)
        t._filter_query = ""
        t._raw_results = list(items)
        sorted_items = self._sort_items(t._raw_results, tab=t)
        t.results = sorted_items
        t._paging_source = paging_source
        t._has_more = has_more
        t._next_start = next_start if next_start is not None else (len(items) + 1)

        heading = self._format_results_heading(paging_source, tab_key=t.tab_key)
        t.results_lbl.SetLabel(heading)
        t.results_list.SetName(heading)
        t.Layout()

        t.results_list.DeleteAllItems()
        for idx, item in enumerate(sorted_items):
            self._insert_result_row(t, idx, item)
        self._update_load_more_btn(tab=t)
        self._sync_active_section_marks()
        msg = _("main.status.found", count=len(sorted_items))
        self.SetStatusText(msg)
        if sorted_items:
            target_sel = max(0, min(select_idx, len(sorted_items) - 1))
            t.results_list.Select(target_sel)
            t.results_list.Focus(target_sel)
            if t is self._active_tab:
                t.results_list.SetFocus()
        if announce:
            speaker.say(msg, category="search")

    def _append_results(
        self,
        new_items: list[VideoItem],
        has_more: bool,
        next_start: int,
        tab: SearchListTab | None = None,
    ) -> None:
        t = tab or self._active_tab
        existing_keys = {(it.video_id or it.url) for it in t._raw_results}
        added_items: list[VideoItem] = []
        for it in new_items:
            key = it.video_id or it.url
            if key and key in existing_keys:
                continue
            if key:
                existing_keys.add(key)
            added_items.append(it)

        prev_len = len(t.results)
        t._raw_results.extend(added_items)
        if t._sort_mode == "default" and not t._sort_reverse and not t._filter_query:
            base_idx = len(t.results)
            t.results.extend(added_items)
            for offset, item in enumerate(added_items):
                self._insert_result_row(t, base_idx + offset, item)
        else:
            self._apply_live_sort(announce=False, tab=t)

        t._next_start = next_start
        t._has_more = bool(has_more and len(new_items) > 0)
        t._auto_loading_more = False
        self._update_load_more_btn(tab=t)

        if t._autoplay_after_load:
            t._autoplay_after_load = False
            first_new = next(
                ((i, it) for i, it in enumerate(t.results[prev_len:], start=prev_len) if it.item_type == "video"),
                None,
            )
            if first_new is not None:
                n_idx, n_item = first_new
                if n_item.video_id:
                    self._played_ids.add(n_item.video_id)
                t.results_list.Select(n_idx)
                t.results_list.Focus(n_idx)
                ao = self._current_audio_only if self.player.has_media() else (True if t.tab_key == "ytm" else None)
                self._play_video_item(n_item, audio_only=ao, tab=t)
                return

        if t._has_more:
            msg = _("main.status.loaded_more", added=len(added_items), total=len(t.results))
        else:
            msg = _("main.status.all_loaded", total=len(t.results))
            if t.results and t is self._active_tab:
                t.results_list.SetFocus()
        self.SetStatusText(msg)
        speaker.say(msg, category="search")

    def _go_back(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if not t._history:
            speaker.say(_("msg.no_history"), category="search")
            return
        prev_items, prev_sel, prev_src, prev_next, prev_more = t._history.pop()
        self._set_results(
            prev_items,
            announce=True,
            push_history=False,
            select_idx=prev_sel,
            has_more=prev_more,
            paging_source=prev_src,
            next_start=prev_next,
            tab=t,
        )

    def _enter_mark_mode(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if not t._mark_mode:
            t._mark_mode = True
            if not t.results_list.HasCheckBoxes():
                t.results_list.EnableCheckBoxes(True)
            t.selection_panel.Enable()
            t.selection_panel.Show(True)
            t.Layout()

    def _exit_mark_mode(self, announce: bool = True, refocus: bool = True, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        t._suppress_mark_events = True
        try:
            if t.results_list.HasCheckBoxes():
                for i in range(t.results_list.GetItemCount()):
                    if t.results_list.IsItemChecked(i):
                        t.results_list.CheckItem(i, False)
                t.results_list.EnableCheckBoxes(False)
            t._marked_indices.clear()
        finally:
            t._suppress_mark_events = False
        was_active = t._mark_mode
        t._mark_mode = False
        if hasattr(t, "selection_panel") and t.selection_panel.IsShown():
            t.selection_panel.Disable()
            t.selection_panel.Hide()
            t.Layout()
        if refocus and t.results and t is self._active_tab:
            t.results_list.SetFocus()
        if announce and was_active:
            self._announce_status(_("batch.mark_cancelled"), category="actions")

    def _mark_select_all(self, checked: bool, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if not t.results:
            return
        self._enter_mark_mode(tab=t)
        t._suppress_mark_events = True
        try:
            for i in range(t.results_list.GetItemCount()):
                t.results_list.CheckItem(i, checked)
            if checked:
                t._marked_indices = set(range(len(t.results)))
            else:
                t._marked_indices.clear()
        finally:
            t._suppress_mark_events = False
        speaker.say(_("batch.all_checked") if checked else _("batch.all_unchecked"), category="actions")

    def _on_results_item_checked(self, event: wx.ListEvent, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if t._suppress_mark_events:
            return
        idx = event.GetIndex()
        if 0 <= idx < len(t.results):
            t._marked_indices.add(idx)
            speaker.say(_("batch.checked_count", title=t.results[idx].title, count=len(t._marked_indices)), category="actions")

    def _on_results_item_unchecked(self, event: wx.ListEvent, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if t._suppress_mark_events:
            return
        idx = event.GetIndex()
        if 0 <= idx < len(t.results):
            t._marked_indices.discard(idx)
            speaker.say(_("batch.unchecked_item", title=t.results[idx].title), category="actions")

    def _toggle_mark_selected(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if not t.results:
            speaker.say(_("msg.select_item"), category="actions")
            return
        idx = t.results_list.GetFirstSelected()
        if not (0 <= idx < len(t.results)):
            idx = 0
            t.results_list.Select(idx)
            t.results_list.Focus(idx)
        self._enter_mark_mode(tab=t)
        t.results_list.CheckItem(idx, not t.results_list.IsItemChecked(idx))

    def _on_results_context_menu(self, event: wx.ContextMenuEvent, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        pos = event.GetPosition()
        if pos != wx.DefaultPosition:
            client_pos = t.results_list.ScreenToClient(pos)
            idx, _flags = t.results_list.HitTest(client_pos)
            if idx != wx.NOT_FOUND:
                t.results_list.Select(idx)
                t.results_list.Focus(idx)

        item = self._get_selected_item(tab=t)
        if not item:
            return

        menu = wx.Menu()
        dl_cfg = self.config.get("download", default={}) or {}
        audio_fmt = str(dl_cfg.get("audio_format") or "mp3").upper()
        bitrate = str(dl_cfg.get("mp3_bitrate") or "192")
        vq = str(dl_cfg.get("video_quality") or "1080")
        vq_lbl = _("settings.dl_quality_best") if vq == "best" else f"{vq}p"

        signed_in = self.auth.is_google_signed_in()
        sub_lbl = (
            _("ctx.unsubscribe") if signed_in else _("ctx.unsubscribe_local")
        ) if self.auth.is_subscribed(item.channel_id) else (
            _("ctx.subscribe") if signed_in else _("ctx.subscribe_local")
        )

        if item.item_type == "channel":
            self._add_menu_item(menu, _("ctx.open_channel"), lambda: self._open_selected_channel(tab=t))
            self._add_menu_item(menu, _("ctx.open_channel_streams"), lambda: self._open_selected_channel_streams(tab=t))
            self._add_menu_item(menu, _("ctx.open_channel_shorts"), lambda: self._open_selected_channel_shorts(tab=t))
            self._add_menu_item(menu, _("ctx.open_channel_podcasts"), lambda: self._open_selected_channel_podcasts(tab=t))
            self._add_menu_item(menu, _("ctx.open_channel_playlists"), lambda: self._open_selected_channel_playlists(tab=t))
            self._add_menu_item(menu, _("ctx.search_in_channel"), lambda: self._search_selected_channel(tab=t))
            if item.channel_id:
                self._add_menu_item(menu, sub_lbl, lambda: self._toggle_subscribe_selected(tab=t))

            dl_sub = wx.Menu()
            if t._marked_indices:
                self._add_menu_item(dl_sub, _("ctx.download_marked_audio", count=len(t._marked_indices), fmt=audio_fmt, bitrate=bitrate), lambda: self._download_marked("audio", tab=t))
                self._add_menu_item(dl_sub, _("ctx.download_marked_video", count=len(t._marked_indices), quality=vq_lbl), lambda: self._download_marked("video", tab=t))
                dl_sub.AppendSeparator()
            self._add_menu_item(dl_sub, _("ctx.download_channel_audio", fmt=audio_fmt, bitrate=bitrate), lambda: self._download_selected("audio", tab=t))
            self._add_menu_item(dl_sub, _("ctx.download_channel_video", quality=vq_lbl), lambda: self._download_selected("video", tab=t))
            self._add_menu_item(dl_sub, _("ctx.select_for_download"), lambda: self._open_batch_select_for_item(item, is_channel_playlists=False))
            self._add_menu_item(dl_sub, _("ctx.select_playlists_for_download"), lambda: self._open_batch_select_for_item(item, is_channel_playlists=True))
            menu.AppendSubMenu(dl_sub, _("ctx.group_download"))

            link_sub = wx.Menu()
            self._add_menu_item(link_sub, _("ctx.copy_url"), self._copy_selected_url)
            self._add_menu_item(link_sub, _("ctx.open_browser"), self._open_selected_in_browser)
            menu.AppendSubMenu(link_sub, _("ctx.group_link"))

        elif item.item_type == "playlist":
            is_ytm_ctx = (t.tab_key == "ytm") or bool(
                t._paging_source and t._paging_source.get("kind") in ("ytm_search", "ytm_browse", "ytm_liked", "ytm_radio")
            )
            self._add_menu_item(menu, _("ctx.open_playlist"), lambda: self._play_selected(audio_only=None, tab=t))
            is_owned_pl = bool(t._paging_source and t._paging_source.get("kind") == "my_playlists")
            pid = str(item.video_id or "")
            if signed_in and is_owned_pl and pid and pid not in ("LL", "WL", "HL", "LM") and not pid.startswith(("OLAK", "RD", "MPRE")):
                self._add_menu_item(menu, _("ctx.rename_playlist"), self._rename_selected_playlist)
                self._add_menu_item(menu, _("ctx.edit_playlist_privacy"), self._edit_selected_playlist_privacy)
                self._add_menu_item(menu, _("ctx.delete_playlist"), self._delete_selected_playlist)

            dl_sub = wx.Menu()
            if t._marked_indices:
                self._add_menu_item(dl_sub, _("ctx.download_marked_audio", count=len(t._marked_indices), fmt=audio_fmt, bitrate=bitrate), lambda: self._download_marked("audio", tab=t))
                if not is_ytm_ctx:
                    self._add_menu_item(dl_sub, _("ctx.download_marked_video", count=len(t._marked_indices), quality=vq_lbl), lambda: self._download_marked("video", tab=t))
                dl_sub.AppendSeparator()
            self._add_menu_item(dl_sub, _("ctx.download_playlist_audio", fmt=audio_fmt, bitrate=bitrate), lambda: self._download_selected("audio", tab=t))
            if not is_ytm_ctx:
                self._add_menu_item(dl_sub, _("ctx.download_playlist_video", quality=vq_lbl), lambda: self._download_selected("video", tab=t))
            self._add_menu_item(dl_sub, _("ctx.select_for_download"), lambda: self._open_batch_select_for_item(item))
            menu.AppendSubMenu(dl_sub, _("ctx.group_download"))

            link_sub = wx.Menu()
            self._add_menu_item(link_sub, _("ctx.copy_url"), self._copy_selected_url)
            self._add_menu_item(link_sub, _("ctx.open_browser"), self._open_selected_in_browser)
            menu.AppendSubMenu(link_sub, _("ctx.group_link"))

        else:
            is_short = (
                ("/shorts/" in (item.url or "").lower())
                or ((item.duration_str or "").strip().lower() == "shorts")
                or bool(t._paging_source and t._paging_source.get("kind") in ("shorts_feed", "channel_shorts"))
            )
            is_ytm_ctx = (t.tab_key == "ytm") or bool(
                t._paging_source and t._paging_source.get("kind") in ("ytm_search", "ytm_browse", "ytm_liked", "ytm_radio")
            )
            if is_ytm_ctx:
                self._add_menu_item(menu, _("ctx.play"), lambda: self._play_selected(audio_only=True, tab=t))
            else:
                self._add_menu_item(menu, _("ctx.play_audio"), lambda: self._play_selected(audio_only=True, tab=t))
                self._add_menu_item(menu, _("ctx.play_video"), lambda: self._play_selected(audio_only=False, tab=t))
            if (
                self.config.get("playback", "remember_position", default=False)
                and item.video_id
                and self.auth.get_resume_position(item.video_id) >= 10.0
            ):
                self._add_menu_item(menu, _("ctx.play_from_start"), lambda: self._play_selected_from_start(tab=t))
            if not is_ytm_ctx:
                self._add_menu_item(menu, _("ctx.select_audio_track"), self._select_audio_track_for_selected)
            menu.AppendSeparator()

            self._add_menu_item(menu, _("ctx.view_description"), self._view_description)
            if is_ytm_ctx:
                self._add_menu_item(menu, _("ctx.view_lyrics"), self._view_lyrics)
            else:
                self._add_menu_item(menu, _("ctx.view_comments"), self._view_comments)
                self._add_menu_item(menu, _("ctx.view_subtitles"), self._view_subtitles)
            self._add_menu_item(menu, _("ctx.related_videos"), lambda: self._show_related_videos(tab=t))
            if not is_short:
                self._add_menu_item(menu, _("ctx.ytm_radio"), lambda: self._open_ytm_radio_for_selected(tab=t))

            if item.channel_url or item.channel_id:
                ch_sub = wx.Menu()
                self._add_menu_item(ch_sub, _("ctx.open_channel"), lambda: self._open_selected_channel(tab=t))
                if not is_ytm_ctx:
                    self._add_menu_item(ch_sub, _("ctx.open_channel_streams"), lambda: self._open_selected_channel_streams(tab=t))
                    self._add_menu_item(ch_sub, _("ctx.open_channel_shorts"), lambda: self._open_selected_channel_shorts(tab=t))
                    self._add_menu_item(ch_sub, _("ctx.open_channel_podcasts"), lambda: self._open_selected_channel_podcasts(tab=t))
                    self._add_menu_item(ch_sub, _("ctx.open_channel_playlists"), lambda: self._open_selected_channel_playlists(tab=t))
                    self._add_menu_item(ch_sub, _("ctx.search_in_channel"), lambda: self._search_selected_channel(tab=t))
                if item.channel_id:
                    self._add_menu_item(ch_sub, sub_lbl, lambda: self._toggle_subscribe_selected(tab=t))
                menu.AppendSubMenu(ch_sub, _("ctx.group_channel"))

            cur_rating = self._video_ratings.get(item.video_id, "")
            rate_sub = wx.Menu()
            if cur_rating == "like":
                self._add_auth_menu_item(rate_sub, _("ctx.unlike"), lambda: self._rate_selected("none"), signed_in)
            else:
                self._add_auth_menu_item(rate_sub, _("ctx.like"), lambda: self._rate_selected("like"), signed_in)
            if cur_rating == "dislike":
                self._add_auth_menu_item(rate_sub, _("ctx.undislike"), lambda: self._rate_selected("none"), signed_in)
            else:
                self._add_auth_menu_item(rate_sub, _("ctx.dislike"), lambda: self._rate_selected("dislike"), signed_in)
            if signed_in:
                menu.AppendSubMenu(rate_sub, _("ctx.group_rating"))
            else:
                r_item = menu.AppendSubMenu(rate_sub, f"{_('ctx.group_rating')} ({_('menu.requires_google')})")
                r_item.Enable(False)

            fav_lbl = _("ctx.remove_favorite") if self.auth.is_favorite(item.video_id or item.url, tab=t.tab_key) else _("ctx.add_favorite")
            self._add_menu_item(menu, self._lbl_with_hk(fav_lbl, "favorite_toggle"), lambda: self._toggle_favorite_selected(tab=t))
            self._add_auth_menu_item(menu, _("ctx.add_to_playlist"), self._open_online_playlist_dialog, signed_in)
            if signed_in and t._paging_source and t._paging_source.get("kind") == "playlist" and t._paging_source.get("url"):
                if t._paging_source.get("owned") and item.set_video_id:
                    self._add_menu_item(menu, _("ctx.move_track_up"), lambda: self._move_selected_playlist_track(-1))
                    self._add_menu_item(menu, _("ctx.move_track_down"), lambda: self._move_selected_playlist_track(1))
                self._add_menu_item(menu, _("ctx.remove_from_playlist"), self._remove_selected_from_current_playlist)
            if t._paging_source and t._paging_source.get("kind") == "history":
                self._add_menu_item(menu, _("ctx.remove_history"), lambda: self._remove_selected_from_history(tab=t))
                self._add_menu_item(menu, _("ctx.clear_history"), lambda: self._clear_watch_history(tab=t))

            dl_sub = wx.Menu()
            if t._marked_indices:
                self._add_menu_item(dl_sub, _("ctx.download_marked_audio", count=len(t._marked_indices), fmt=audio_fmt, bitrate=bitrate), lambda: self._download_marked("audio", tab=t))
                if not is_ytm_ctx:
                    self._add_menu_item(dl_sub, _("ctx.download_marked_video", count=len(t._marked_indices), quality=vq_lbl), lambda: self._download_marked("video", tab=t))
                dl_sub.AppendSeparator()
            self._add_menu_item(dl_sub, _("ctx.download_audio", fmt=audio_fmt, bitrate=bitrate), lambda: self._download_selected("audio", tab=t))
            if not is_ytm_ctx:
                self._add_menu_item(dl_sub, _("ctx.download_video", quality=vq_lbl), lambda: self._download_selected("video", tab=t))
            self._add_menu_item(dl_sub, _("ctx.download_clip"), self._download_clip_selected)
            self._add_menu_item(dl_sub, _("ctx.select_list_for_download"), lambda: self._open_batch_select_current_list(tab=t))
            menu.AppendSubMenu(dl_sub, _("ctx.group_download"))

            link_sub = wx.Menu()
            self._add_menu_item(link_sub, _("ctx.copy_url"), self._copy_selected_url)
            self._add_menu_item(link_sub, _("ctx.copy_direct_url"), self._copy_selected_direct_url)
            self._add_menu_item(link_sub, _("ctx.open_browser"), self._open_selected_in_browser)
            menu.AppendSubMenu(link_sub, _("ctx.group_link"))

        self.PopupMenu(menu)
        menu.Destroy()

    # ------------------------------------------------------------------
    # Search, Feeds & Navigation
    # ------------------------------------------------------------------

    def _fetch_source_page(
        self,
        src: dict[str, Any],
        start: int,
        limit: int,
    ) -> tuple[list[VideoItem], bool]:
        kind = src.get("kind")
        if kind == "search":
            return self.yt.search_paged(
                str(src["query"]),
                search_type=str(src.get("search_type") or "video"),
                start=start,
                limit=limit,
                search_filters=src.get("filters"),
            )
        if kind == "channel_search":
            return self.yt.search_channel_paged(
                str(src["target"]),
                str(src.get("query") or ""),
                start=start,
                limit=limit,
            )
        if kind == "channel_videos":
            return self.yt.fetch_channel_videos_paged(str(src["target"]), start=start, limit=limit)
        if kind == "channel_streams":
            return self.yt.fetch_channel_streams_paged(str(src["target"]), start=start, limit=limit)
        if kind == "channel_shorts":
            return self.yt.fetch_channel_shorts_paged(str(src["target"]), start=start, limit=limit)
        if kind == "channel_podcasts":
            return self.yt.fetch_channel_podcasts_paged(str(src["target"]), start=start, limit=limit)
        if kind == "channel_playlists":
            return self.yt.fetch_channel_playlists_paged(str(src["target"]), start=start, limit=limit)
        if kind == "playlist":
            url = str(src["url"])
            items: list[VideoItem] = []
            has_more = False
            last_err: Exception | None = None
            if src.get("owned") and self.auth.is_google_signed_in():
                try:
                    items, has_more = self.auth.fetch_playlist_videos_paged(url, start=start, limit=limit)
                except Exception as exc_own:
                    last_err = exc_own
            if not items:
                try:
                    items, has_more = self.yt.fetch_url_items_paged(url, start=start, limit=limit)
                except Exception as exc:
                    last_err = exc
            if not items and self.auth.is_google_signed_in() and not src.get("owned"):
                try:
                    items, has_more = self.auth.fetch_playlist_videos_paged(url, start=start, limit=limit)
                except Exception as exc2:
                    if last_err is None:
                        last_err = exc2
            if not items and last_err is not None:
                raise last_err
            return items, has_more
        if kind == "home_feed":
            return self.auth.fetch_google_home_paged(start=start, limit=limit)
        if kind == "shorts_feed":
            return self.yt.fetch_shorts_feed_paged(start=start, limit=limit, auth_client=self._get_ytm_auth_client())
        if kind == "live_feed":
            return self.yt.fetch_live_feed_paged(start=start, limit=limit, auth_client=self._get_ytm_auth_client())
        if kind == "related_videos":
            return self.yt.fetch_related_videos_paged(
                str(src["video_id"]),
                start=start,
                limit=limit,
                auth_client=self._get_ytm_auth_client(),
            )
        if kind == "liked":
            return self.auth.fetch_playlist_videos_paged("LL", start=start, limit=limit)
        if kind == "ytm_liked":
            return self.auth.fetch_playlist_videos_paged("LM", start=start, limit=limit)
        if kind == "ytm_search":
            return self.yt.search_ytm_paged(
                str(src["query"]),
                mode=str(src.get("mode") or "songs"),
                start=start,
                limit=limit,
                auth_client=self._get_ytm_auth_client(),
            )
        if kind == "ytm_browse":
            return self.yt.fetch_ytm_browse_paged(
                str(src["browse_id"]),
                start=start,
                limit=limit,
                auth_client=self._get_ytm_auth_client(),
                browse_params=src.get("browse_params"),
            )
        if kind == "ytm_radio":
            return self.yt.fetch_ytm_radio_paged(
                str(src["video_id"]),
                start=start,
                limit=limit,
                auth_client=self._get_ytm_auth_client(),
            )
        if kind == "watch_later":
            return self.auth.fetch_playlist_videos_paged("WL", start=start, limit=limit)
        if kind == "subs_feed":
            return self.auth.fetch_subscriptions_feed_paged(start=start, limit=limit)
        if kind == "history":
            tab_key = str(src.get("tab") or "yt")
            local_items = self.auth.get_watch_history(tab=tab_key) if start == 1 else []
            if tab_key != "yt":
                return local_items, False
            online_items: list[VideoItem] = []
            has_more = False
            if self.auth.is_google_signed_in():
                try:
                    online_items, has_more = self.auth.fetch_google_history_paged(start=start, limit=limit)
                except Exception:
                    if not local_items:
                        raise
            if start > 1:
                return online_items, has_more
            merged: list[VideoItem] = list(local_items)
            seen = {(it.video_id or it.url) for it in merged if (it.video_id or it.url)}
            for it in online_items:
                k = it.video_id or it.url
                if k and k in seen:
                    continue
                if k:
                    seen.add(k)
                merged.append(it)
            return merged, has_more
        return [], False

    def _on_load_more(self, tab: SearchListTab | None = None, autoplay_new: bool = False, quiet: bool = False) -> None:
        t = tab or self._active_tab
        if not t._paging_source or not t._has_more or t._auto_loading_more:
            return
        page_size = self._get_page_limit()
        if page_size <= 0:
            return
        src = dict(t._paging_source)
        start = t._next_start
        seq = t._paging_seq
        t._auto_loading_more = True
        if autoplay_new:
            t._autoplay_after_load = True
        t.load_more_btn.Disable()
        if not quiet:
            self._announce_status(_("main.status.loading_more"))

        def _worker() -> None:
            try:
                new_items, has_more = self._fetch_source_page(src, start=start, limit=page_size)
                wx.CallAfter(self._on_load_more_done, seq, new_items, has_more, start + len(new_items), None, t)
            except Exception as exc:
                wx.CallAfter(self._on_load_more_done, seq, [], False, start, str(exc), t)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_load_more_done(
        self,
        seq: int,
        new_items: list[VideoItem],
        has_more: bool,
        next_start: int,
        err: str | None,
        tab: SearchListTab | None = None,
    ) -> None:
        t = tab or self._active_tab
        if not self or seq != t._paging_seq:
            return
        t._auto_loading_more = False
        if err:
            t._autoplay_after_load = False
            self._update_load_more_btn(tab=t)
            self._report_error(err)
            return
        self._append_results(new_items, has_more=has_more, next_start=next_start, tab=t)

    def _start_search(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        query = t.search_ctrl.GetValue().strip()
        if not query:
            return
        self.auth.record_search_query(query)
        idx = t.search_type_choice.GetSelection()
        if t.tab_key == "ytm" and not re.match(r"^https?://", query, re.IGNORECASE):
            mode = YTM_SEARCH_MODES[idx][0] if 0 <= idx < len(YTM_SEARCH_MODES) else "songs"
            src = {"kind": "ytm_search", "query": query, "mode": mode}
        else:
            search_type = SEARCH_TYPE_CHOICES[idx][0] if 0 <= idx < len(SEARCH_TYPE_CHOICES) else "video"
            src = {
                "kind": "search",
                "query": query,
                "search_type": search_type,
                "filters": dict(t._search_filters),
            }
        limit = self._get_page_limit()

        msg = _("main.status.searching", query=query)
        self.SetStatusText(msg)
        speaker.say(msg, category="search")

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                wx.CallAfter(self._set_results, items, True, True, 0, has_more, src, len(items) + 1, t)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _open_url_dialog(self) -> None:
        with OpenUrlDialog(self) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            url = dlg.url_value.strip()
            if not url:
                return
            if dlg.action in ("download_audio", "download_video"):
                mode = "audio" if dlg.action == "download_audio" else "video"
                self._download_pasted_url(url, mode)
            elif dlg.action in ("play_audio", "play_video"):
                self._play_pasted_url(url, audio_only=(dlg.action == "play_audio"))
            else:
                target_tab = self.tab_ytm if "music.youtube.com" in url.lower() else self.tab_yt
                self._switch_to_tab(target_tab, focus_search=False)
                target_tab.search_ctrl.SetValue(url)
                self._start_search(tab=target_tab)

    def _play_pasted_url(self, url: str, audio_only: bool = False) -> None:
        self.SetStatusText(_("batch.loading"))
        target_tab = self.tab_ytm if "music.youtube.com" in url.lower() else self.tab_yt

        def _worker() -> None:
            try:
                items, _more = self.yt.fetch_url_items_paged(url, start=1, limit=1)
                item = items[0] if items else VideoItem(video_id="", title=url, url=url, item_type="video")
                wx.CallAfter(self._play_video_item, item, audio_only=audio_only, tab=target_tab)
            except Exception:
                item = VideoItem(video_id="", title=url, url=url, item_type="video")
                wx.CallAfter(self._play_video_item, item, audio_only=audio_only, tab=target_tab)

        threading.Thread(target=_worker, daemon=True).start()

    def _download_pasted_url(self, url: str, mode: str) -> None:
        low = url.lower()
        is_playlist = ("/playlist" in low) or ("list=" in low and "v=" not in low)
        is_channel = any(seg in low for seg in ("/@", "/channel/", "/c/", "/user/"))
        if is_channel:
            base = url.rstrip("/")
            target = base if base.endswith(("/videos", "/shorts", "/streams", "/podcasts")) else base + "/videos"
            self.download_manager.start_collection_download(
                url,
                target,
                mode,
                is_channel=True,
                on_error=lambda err: wx.CallAfter(self._report_error, err),
            )
        elif is_playlist:
            self.download_manager.start_collection_download(
                url,
                url,
                mode,
                is_channel=False,
                on_error=lambda err: wx.CallAfter(self._report_error, err),
            )
        else:
            self.download_manager.start_download(url, url, mode, allow_playlist=False)

    def _show_subscribed_channels(self) -> None:
        self._switch_to_tab(self.tab_yt, focus_search=False)
        if self.auth.is_google_signed_in():
            self.SetStatusText(_("main.status.loading_subs"))
            speaker.say(_("main.status.loading_subs"), category="search")

            def _worker() -> None:
                try:
                    self.auth.sync_google_subscriptions()
                except Exception:
                    pass
                wx.CallAfter(self._render_subscribed_channels)

            threading.Thread(target=_worker, daemon=True).start()
            return
        self._render_subscribed_channels()

    def _render_subscribed_channels(self) -> None:
        if not self:
            return
        channels = self.auth.get_subscriptions()
        if not channels:
            wx.MessageBox(_("msg.no_subs"), _("app.title"), wx.OK | wx.ICON_INFORMATION, self)
            return
        items = [
            VideoItem(
                video_id=ch.channel_id,
                title=ch.title,
                url=ch.url,
                channel=ch.title,
                channel_id=ch.channel_id,
                channel_url=ch.url,
                published=ch.source,
                item_type="channel",
            )
            for ch in channels
        ]
        self._set_results(items, announce=True, paging_source={"kind": "subscriptions"}, tab=self.tab_yt)

    def _show_google_playlists(self) -> None:
        self._switch_to_tab(self.tab_yt, focus_search=False)
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        self.SetStatusText(_("main.status.loading_subs"))

        def _worker() -> None:
            try:
                items = self.auth.fetch_google_playlists()
                wx.CallAfter(self._set_results, items, True, True, 0, False, {"kind": "my_playlists"}, None, self.tab_yt)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _show_google_liked(self) -> None:
        self._switch_to_tab(self.tab_yt, focus_search=False)
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        self.SetStatusText(_("main.status.loading_subs"))
        limit = self._get_page_limit()
        src = {"kind": "liked"}

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                wx.CallAfter(self._on_liked_loaded, items, has_more, src)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_liked_loaded(self, items: list[VideoItem], has_more: bool, src: dict[str, Any]) -> None:
        for it in items:
            if it.video_id:
                self._video_ratings[it.video_id] = "like"
        self._set_results(items, True, True, 0, has_more, src, len(items) + 1, tab=self.tab_yt)

    def _get_ytm_auth_client(self) -> Any:
        try:
            if self.auth.is_google_signed_in():
                return self.auth._get_innertube()
        except Exception:
            pass
        return None

    def _run_ytm_source(self, src: dict[str, Any], status_msg: str) -> None:
        self._switch_to_tab(self.tab_ytm, focus_search=False)
        self.SetStatusText(status_msg)
        speaker.say(status_msg, category="search")
        limit = self._get_page_limit()

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                wx.CallAfter(self._set_results, items, True, True, 0, has_more, src, len(items) + 1, self.tab_ytm)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _show_ytm_browse(
        self,
        browse_id: str,
        require_auth: bool = False,
        browse_params: str | None = None,
        title: str = "",
    ) -> None:
        if require_auth and not self.auth.is_google_signed_in():
            self._prompt_google_signin()
            return
        msg_map = {
            "FEmusic_home": _("msg.ytm_loading_home"),
            "FEmusic_explore": _("msg.ytm_loading_explore"),
            "FEmusic_charts": _("msg.ytm_loading_charts"),
            "FEmusic_library_landing": _("msg.ytm_loading_library"),
        }
        src: dict[str, Any] = {"kind": "ytm_browse", "browse_id": browse_id}
        if browse_params:
            src["browse_params"] = browse_params
        if title:
            src["title"] = title
        self._run_ytm_source(src, msg_map.get(browse_id, _("msg.ytm_loading_home")))

    def _show_ytm_moods(self) -> None:
        self._switch_to_tab(self.tab_ytm, focus_search=False)
        with YtmMoodsDialog(self, self.yt, auth_client=self._get_ytm_auth_client()) as dlg:
            if dlg.ShowModal() == wx.ID_OK and dlg.selected:
                lbl, bid, prms = dlg.selected
                self._show_ytm_browse(bid, browse_params=prms or None, title=lbl)

    def _show_ytm_liked_music(self) -> None:
        self._switch_to_tab(self.tab_ytm, focus_search=False)
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        self._run_ytm_source({"kind": "ytm_liked"}, _("msg.ytm_loading_library"))

    def _open_ytm_radio_for_selected(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        item = self._get_selected_item(tab=t) or self._current_item
        if not item or item.item_type != "video" or not item.video_id:
            speaker.say(_("msg.select_item"), category="actions")
            return
        src = {"kind": "ytm_radio", "video_id": item.video_id, "title": item.title}
        self._run_ytm_source(src, _("msg.ytm_loading_radio", title=item.title))

    def _show_favorites(self, tab_key: str | None = None) -> None:
        target_tab = self.tab_ytm if tab_key == "ytm" else (self.tab_yt if tab_key == "yt" else self._active_tab)
        self._switch_to_tab(target_tab, focus_search=False)
        items = self.auth.get_favorites(tab=target_tab.tab_key)
        if not items:
            self._announce_status(_("msg.no_favorites"), category="search")
            return
        self._set_results(items, announce=True, paging_source={"kind": "favorites", "tab": target_tab.tab_key}, tab=target_tab)

    def _load_auth_paged_feed(self, kind: str) -> None:
        self._switch_to_tab(self.tab_yt, focus_search=False)
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        self.SetStatusText(_("main.status.loading_subs"))
        limit = self._get_page_limit()
        src = {"kind": kind}

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                wx.CallAfter(self._set_results, items, True, True, 0, has_more, src, len(items) + 1, self.tab_yt)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _show_subscriptions_feed(self) -> None:
        self._load_auth_paged_feed("subs_feed")

    def _show_google_watch_later(self) -> None:
        self._load_auth_paged_feed("watch_later")

    def _show_home_feed(self) -> None:
        self._switch_to_tab(self.tab_yt, focus_search=False)
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        self._load_auth_paged_feed("home_feed")

    def _show_shorts_feed(self) -> None:
        self._switch_to_tab(self.tab_yt, focus_search=False)
        self.SetStatusText(_("msg.loading_shorts_feed"))
        speaker.say(_("msg.loading_shorts_feed"), category="search")
        limit = self._get_page_limit()
        src = {"kind": "shorts_feed"}

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                wx.CallAfter(self._set_results, items, True, True, 0, has_more, src, len(items) + 1, self.tab_yt)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _show_live_feed(self) -> None:
        self._switch_to_tab(self.tab_yt, focus_search=False)
        self.SetStatusText(_("msg.loading_live_feed"))
        speaker.say(_("msg.loading_live_feed"), category="search")
        limit = self._get_page_limit()
        src = {"kind": "live_feed"}

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                wx.CallAfter(self._set_results, items, True, True, 0, has_more, src, len(items) + 1, self.tab_yt)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _show_related_videos(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        item = self._get_selected_item(tab=t) or self._current_item
        if not item or item.item_type != "video" or not item.video_id:
            speaker.say(_("msg.video_only_action"), category="actions")
            return
        self.SetStatusText(_("msg.loading_related", title=item.title))
        limit = self._get_page_limit()
        src = {"kind": "related_videos", "video_id": item.video_id, "title": item.title}

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                wx.CallAfter(self._set_results, items, True, True, 0, has_more, src, len(items) + 1, t)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _show_watch_history(self, tab_key: str | None = None) -> None:
        target_tab = self.tab_ytm if tab_key == "ytm" else (self.tab_yt if tab_key == "yt" else self._active_tab)
        self._switch_to_tab(target_tab, focus_search=False)
        self.SetStatusText(_("main.status.loading_subs"))
        limit = self._get_page_limit()
        src = {"kind": "history", "tab": target_tab.tab_key}

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                wx.CallAfter(self._on_watch_history_loaded, items, has_more, src, target_tab)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_watch_history_loaded(
        self,
        items: list[VideoItem],
        has_more: bool,
        src: dict[str, Any],
        tab: SearchListTab | None = None,
    ) -> None:
        if not self:
            return
        t = tab or self._active_tab
        if not items:
            self._announce_status(_("msg.no_watch_history"), category="search")
            return
        self._set_results(items, True, True, 0, has_more, src, len(items) + 1, tab=t)

    def _open_selected_channel_tab(self, tab_kind: str, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        item = self._get_selected_item(tab=t)
        if not item:
            speaker.say(_("msg.select_item"), category="actions")
            return
        target = item.channel_url or item.channel_id
        if not target:
            return
        if t.tab_key == "ytm" and tab_kind == "channel_videos":
            cid = self.yt._resolve_channel_id(target)
            if cid:
                self._show_ytm_browse(cid, title=item.channel or item.title or cid)
                return
        msg = _("main.status.loading_channel", channel=item.channel or target)
        self.SetStatusText(msg)
        speaker.say(msg, category="search")
        limit = self._get_page_limit()
        src = {"kind": tab_kind, "target": target, "title": item.channel or item.title or target}

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                wx.CallAfter(self._set_results, items, True, True, 0, has_more, src, len(items) + 1, t)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _search_selected_channel(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        item = self._get_selected_item(tab=t)
        if not item:
            speaker.say(_("msg.select_item"), category="actions")
            return
        target = item.channel_url or item.channel_id
        ch_name = item.channel or item.title or target
        if not target:
            return
        with wx.TextEntryDialog(
            self,
            _("ctx.search_channel_prompt", channel=ch_name),
            _("ctx.search_in_channel"),
            value="",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            q = dlg.GetValue().strip()
        if not q:
            return
        self._switch_to_tab(self.tab_yt, focus_search=False)
        src = {"kind": "channel_search", "target": target, "query": q, "title": ch_name}
        limit = self._get_page_limit()
        self.SetStatusText(_("main.status.searching", query=q))

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                wx.CallAfter(self._set_results, items, True, True, 0, has_more, src, len(items) + 1, self.tab_yt)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _open_selected_channel(self, tab: SearchListTab | None = None) -> None:
        self._open_selected_channel_tab("channel_videos", tab=tab)

    def _open_selected_channel_streams(self, tab: SearchListTab | None = None) -> None:
        self._open_selected_channel_tab("channel_streams", tab=tab)

    def _open_selected_channel_shorts(self, tab: SearchListTab | None = None) -> None:
        self._open_selected_channel_tab("channel_shorts", tab=tab)

    def _open_selected_channel_podcasts(self, tab: SearchListTab | None = None) -> None:
        self._open_selected_channel_tab("channel_podcasts", tab=tab)

    def _open_selected_channel_playlists(self, tab: SearchListTab | None = None) -> None:
        self._open_selected_channel_tab("channel_playlists", tab=tab)

    def _toggle_subscribe_selected(self, tab: SearchListTab | None = None) -> None:
        item = self._get_selected_item(tab=tab)
        if not item or not item.channel_id:
            return

        def _worker() -> None:
            try:
                if self.auth.is_subscribed(item.channel_id):
                    self.auth.remove_subscription(item.channel_id)
                    msg = _("msg.unsubscribed", channel=item.channel or item.channel_id)
                else:
                    self.auth.add_subscription(item.channel_id, item.channel or item.channel_id, item.channel_url, source="local")
                    msg = _("msg.subscribed", channel=item.channel or item.channel_id)
                wx.CallAfter(self._announce_status, msg, "actions")
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Playback Actions + Repeat & Shuffle
    # ------------------------------------------------------------------

    def _play_selected(self, audio_only: bool | None = None, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        item = self._get_selected_item(tab=t)
        if not item:
            speaker.say(_("msg.select_item"), category="player")
            return

        if item.item_type == "channel":
            self._open_selected_channel(tab=t)
            return
        if item.item_type == "playlist":
            pub_low = f"{item.published or ''} {item.duration_str or ''}".lower()
            is_single = any(w in pub_low for w in ("single", "сингл", "tekli", "sinql", "sencillo"))
            is_owned = bool(t._paging_source and t._paging_source.get("kind") == "my_playlists")
            ao_resolved = True if (audio_only is None and t.tab_key == "ytm") else audio_only
            msg = _("main.status.searching", query=item.title)
            self.SetStatusText(msg)
            threading.Thread(
                target=lambda u=item.url, s=is_single, ao=ao_resolved, ow=is_owned, tt=item.title, tb=t: self._load_playlist_worker(
                    u, autoplay_if_single=s, audio_only=ao, owned=ow, title=tt, tab=tb
                ),
                daemon=True,
            ).start()
            return

        ao_resolved = True if (audio_only is None and t.tab_key == "ytm") else audio_only
        self._played_ids = {item.video_id} if item.video_id else set()
        self._play_video_item(item, audio_only=ao_resolved, tab=t)

    def _play_selected_from_start(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        item = self._get_selected_item(tab=t)
        if not item or item.item_type != "video":
            speaker.say(_("msg.select_item"), category="player")
            return
        self._played_ids = {item.video_id} if item.video_id else set()
        ao_resolved = True if t.tab_key == "ytm" else None
        self._play_video_item(item, audio_only=ao_resolved, start_pos=0.0, tab=t)

    def _save_current_resume_pos(self) -> None:
        if not self.config.get("playback", "remember_position", default=False):
            return
        if not self._current_item or not self._current_item.video_id:
            return
        if not hasattr(self, "player") or not self.player.has_media():
            return
        pos = self.player.get_position()
        dur = self.player.get_duration()
        if pos >= 10.0:
            self.auth.set_resume_position(self._current_item.video_id, pos, dur)
            self._last_resume_save_ts = time.time()

    def _prefetch_chapters(self, url: str, req_seq: int) -> None:
        try:
            details = self.yt.get_video_details(url)
            chapters = list(details.chapters or [])
            wx.CallAfter(self._set_chapters_if_current, req_seq, chapters)
        except Exception:
            pass

    def _set_chapters_if_current(self, req_seq: int, chapters: list[dict]) -> None:
        if self and req_seq == self._play_seq:
            self._current_chapters = chapters

    def _open_chapters_dialog(self) -> None:
        if not self.player.has_media() or not self._current_item:
            speaker.say(_("msg.nothing_playing"), category="player")
            return
        if not self._current_chapters:
            speaker.say(_("chapters.none"), category="player")
            return
        with ChaptersDialog(self, self._current_chapters, self._current_item.title) as dlg:
            if dlg.ShowModal() == wx.ID_OK and dlg.selected_start_sec is not None:
                self.player.seek_absolute(dlg.selected_start_sec)
                ts = format_duration(dlg.selected_start_sec) or "0:00"
                speaker.say(ts, category="player")

    def _open_goto_time_dialog(self) -> None:
        if not self.player.has_media():
            speaker.say(_("msg.nothing_playing"), category="player")
            return
        pos = self.player.get_position()
        dur = self.player.get_duration()
        with GoToTimeDialog(self, current_sec=pos, duration_sec=dur) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                self.player.seek_absolute(dlg.target_sec)
                ts = format_duration(dlg.target_sec) or "0:00"
                speaker.say(_("goto.jumped", time=ts), category="player")

    def _add_bookmark_here(self) -> None:
        if not self.player.has_media() or not self._current_item:
            speaker.say(_("msg.nothing_playing"), category="player")
            return
        pos = self.player.get_position()
        ts = format_duration(pos) or "0:00"
        with wx.TextEntryDialog(
            self,
            _("bookmarks.note_prompt", time=ts),
            _("bookmarks.add_title"),
            value="",
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            note = dlg.GetValue().strip()
        entry = self.auth.add_bookmark(self._current_item, pos, note=note)
        self._announce_status(
            _("bookmarks.added", title=entry["title"], time=entry["time_str"]),
            category="actions",
        )

    def _open_bookmarks_dialog(self) -> None:
        with BookmarksDialog(self, self.auth) as dlg:
            if dlg.ShowModal() == wx.ID_OK and dlg.selected_bookmark:
                bm = dlg.selected_bookmark
                sec = float(bm.get("time_sec") or 0.0)
                if (
                    self.player.has_media()
                    and self._current_item
                    and (
                        self._current_item.url == bm.get("url")
                        or (bm.get("video_id") and bm.get("video_id") == self._current_item.video_id)
                    )
                ):
                    self.player.seek_absolute(sec)
                    speaker.say(_("goto.jumped", time=bm.get("time_str") or "0:00"), category="player")
                else:
                    target_item = VideoItem(
                        video_id=str(bm.get("video_id") or ""),
                        title=str(bm.get("title") or bm.get("url") or ""),
                        url=str(bm.get("url") or ""),
                        channel=str(bm.get("channel") or ""),
                        item_type="video",
                    )
                    self._play_video_item(target_item, audio_only=None, start_pos=sec)

    def _jump_relative_chapter(self, delta: int) -> None:
        if not self.player.has_media() or not self._current_chapters:
            speaker.say(_("chapters.none"), category="player")
            return
        pos = self.player.get_position()
        starts = [float(ch.get("start_time") or 0.0) for ch in self._current_chapters]
        cur_idx = 0
        for idx, st in enumerate(starts):
            if st <= pos + 1.5:
                cur_idx = idx
            else:
                break
        if delta < 0 and (pos - starts[cur_idx]) > 4.0:
            nxt_idx = cur_idx
        else:
            nxt_idx = max(0, min(len(self._current_chapters) - 1, cur_idx + delta))
        ch = self._current_chapters[nxt_idx]
        target_sec = float(ch.get("start_time") or 0.0)
        self.player.seek_absolute(target_sec)
        title = str(ch.get("title") or (format_duration(target_sec) or "0:00"))
        speaker.say(_("chapters.jumped", title=title, time=format_duration(target_sec) or "0:00"), category="player")

    def _action_announce_time(self) -> None:
        if not self.player.has_media():
            speaker.say(_("msg.nothing_playing"), category="player")
            return
        pos = max(0.0, self.player.get_position())
        dur = max(0.0, self.player.get_duration())
        pos_s = format_duration(pos) or "0:00"
        if dur > 0:
            rem = max(0.0, dur - pos)
            dur_s = format_duration(dur) or "0:00"
            rem_s = format_duration(rem) or "0:00"
            msg = _("player.time_announce_full", elapsed=pos_s, remaining=rem_s, total=dur_s)
        else:
            msg = _("player.time_announce_elapsed", elapsed=pos_s)
        speaker.say(msg, category="player")

    def _set_fullscreen(self, enable: bool) -> None:
        non_video = [
            self.notebook,
            self.now_playing_lbl,
            self.time_lbl,
            self.vol_lbl,
        ]
        sizer = self.root_panel.GetSizer()
        v_item = sizer.GetItem(self.video_panel) if sizer else None
        if enable:
            for ctrl in non_video:
                ctrl.Show(False)
            if v_item:
                v_item.SetProportion(1)
                v_item.SetFlag(wx.EXPAND)
            self.video_panel.Show(True)
            self.ShowFullScreen(True, wx.FULLSCREEN_ALL)
            self.root_panel.Layout()
            self.root_panel.SetFocus()
            speaker.say(_("fullscreen.entered"), category="player")
        else:
            self.ShowFullScreen(False)
            for ctrl in non_video:
                ctrl.Show(True)
            self._update_load_more_btn()
            if self._mark_mode:
                self.selection_panel.Enable()
                self.selection_panel.Show(True)
            if v_item:
                v_item.SetProportion(0)
                v_item.SetFlag(wx.LEFT | wx.RIGHT | wx.EXPAND)
            self._apply_video_panel_visibility()
            self.root_panel.Layout()
            if self.results:
                self.results_list.SetFocus()
            speaker.say(_("fullscreen.exited"), category="player")

    def _exit_fullscreen_if_active(self) -> None:
        if self.IsFullScreen():
            self._set_fullscreen(False)

    def _toggle_fullscreen(self) -> None:
        if self.IsFullScreen():
            self._set_fullscreen(False)
            return
        if not self.player.has_media() or self.player.is_audio_only():
            speaker.say(_("fullscreen.video_only"), category="player")
            return
        self._set_fullscreen(True)

    def _open_sleep_timer_dialog(self) -> None:
        with SleepTimerDialog(self, active_remaining_sec=self._sleep_seconds_left) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            if dlg.action == "cancel":
                self._sleep_seconds_left = 0
                self.sleep_timer.Stop()
                self._announce_status(_("sleep.cancelled"), category="player")
            else:
                self._sleep_seconds_left = int(dlg.minutes) * 60
                self._sleep_action = dlg.action
                self.sleep_timer.Start(1000)
                self._announce_status(
                    _("sleep.started", minutes=dlg.minutes),
                    category="player",
                )

    def _on_sleep_timer_tick(self, _event: wx.TimerEvent) -> None:
        if self._sleep_seconds_left <= 0:
            self.sleep_timer.Stop()
            return
        self._sleep_seconds_left -= 1
        if self._sleep_seconds_left <= 0:
            self.sleep_timer.Stop()
            self._announce_status(_("sleep.triggered"), category="player")
            if self._sleep_action == "exit":
                self._quit_app()
            else:
                self._action_stop()

    def _maybe_auto_load_next_page(self, tab: SearchListTab, current_item: VideoItem | None) -> None:
        if not tab._paging_source or not tab._has_more or tab._auto_loading_more:
            return
        videos = [it for it in tab.results if it.item_type == "video"]
        if not videos or current_item is None:
            return
        cur_pos = next(
            (i for i, it in enumerate(videos) if (it.video_id or it.url) == (current_item.video_id or current_item.url)),
            -1,
        )
        if cur_pos >= max(0, len(videos) - 2):
            self._on_load_more(tab=tab, autoplay_new=False, quiet=True)

    def _play_relative_track(self, delta: int) -> None:
        q_tab = self._playing_tab if (hasattr(self, "player") and self.player.has_media() and self._playing_tab) else self._active_tab
        videos = [(i, it) for i, it in enumerate(q_tab.results) if it.item_type == "video"]
        if not videos:
            speaker.say(_("msg.select_item"), category="player")
            return
        cur_pos = -1
        if self._current_item is not None:
            cur_pos = next(
                (pos for pos, (_i, it) in enumerate(videos) if (it.video_id or it.url) == (self._current_item.video_id or self._current_item.url)),
                -1,
            )
        if cur_pos < 0:
            sel = self._get_selected_item(tab=q_tab)
            if sel is not None:
                cur_pos = next(
                    (pos for pos, (_i, it) in enumerate(videos) if (it.video_id or it.url) == (sel.video_id or sel.url)),
                    -1,
                )
        if cur_pos < 0:
            nxt_pos = 0 if delta >= 0 else len(videos) - 1
        else:
            raw_nxt = cur_pos + delta
            if raw_nxt >= len(videos) and q_tab._paging_source and q_tab._has_more:
                self._on_load_more(tab=q_tab, autoplay_new=True, quiet=False)
                return
            nxt_pos = raw_nxt % len(videos)
        next_idx, next_item = videos[nxt_pos]
        if next_item.video_id:
            self._played_ids.add(next_item.video_id)
        q_tab.results_list.Select(next_idx)
        q_tab.results_list.Focus(next_idx)
        ao = self._current_audio_only if self.player.has_media() else (True if q_tab.tab_key == "ytm" else None)
        self._play_video_item(next_item, audio_only=ao, tab=q_tab)

    def _select_audio_track_for_selected(self) -> None:
        item = self._get_selected_item() or self._current_item
        if not item:
            speaker.say(_("msg.select_item"), category="actions")
            return
        if item.item_type != "video":
            self._announce_status(_("msg.video_only_action"), category="actions")
            return
        with AudioTrackDialog(self, self.yt, item.url, item.title) as dlg:
            if dlg.ShowModal() == wx.ID_OK and dlg.selected_format_id:
                if self.config.get("playback", "remember_audio_track", default=False) and item.video_id:
                    self.auth.set_video_audio_track(item.video_id, dlg.selected_format_id)
                speaker.say(_("audiotrack.switched", track=dlg.selected_label), category="player")
                if self.player.has_media() and self._current_item and self._current_item.url == item.url:
                    pos = self.player.get_position()
                    self._play_video_item(
                        item,
                        audio_only=self._current_audio_only,
                        audio_format_id=dlg.selected_format_id,
                        start_pos=pos,
                    )
                else:
                    self._play_video_item(
                        item,
                        audio_only=None,
                        audio_format_id=dlg.selected_format_id,
                    )

    def _play_video_item(
        self,
        item: VideoItem,
        audio_only: bool | None = None,
        audio_format_id: str | None = None,
        start_pos: float | None = None,
        tab: SearchListTab | None = None,
    ) -> None:
        q_tab = tab or self._active_tab
        self._playing_tab = q_tab
        if audio_only is None:
            use_audio_only = True if q_tab.tab_key == "ytm" else bool(self.config.get("playback", "audio_only_default", default=True))
        else:
            use_audio_only = audio_only

        self._save_current_resume_pos()

        self._play_seq += 1
        req_seq = self._play_seq

        if hasattr(self, "player") and self.player.has_media():
            self.player.stop()
            self._unregister_media_hotkeys()
            self._apply_video_panel_visibility()
            self.time_lbl.SetLabel("0:00 / 0:00")

        if start_pos is None and self.config.get("playback", "remember_position", default=False) and item.video_id:
            saved_pos = self.auth.get_resume_position(item.video_id)
            if saved_pos >= 10.0:
                start_pos = saved_pos

        if audio_format_id is None and self.config.get("playback", "remember_audio_track", default=False) and item.video_id:
            audio_format_id = self.auth.get_video_audio_track(item.video_id)

        self.auth.record_watch_history(item, tab=q_tab.tab_key)
        if (
            self.config.get("playback", "sync_watch_history", default=False)
            and self.auth.is_google_signed_in()
            and item.video_id
        ):
            threading.Thread(
                target=self.auth.sync_google_watch_history,
                args=(item.video_id,),
                daemon=True,
            ).start()
        if hasattr(self, "player"):
            target_spd = (
                self.auth.get_video_speed(item.video_id)
                if (self.config.get("playback", "remember_speed", default=False) and item.video_id)
                else None
            )
            if target_spd is None:
                target_spd = float(self.config.get("playback", "speed", default=1.0) or 1.0)
            applied_spd = self.player.set_speed(target_spd)
            self.vol_lbl.SetLabel(f"Vol: {self.player.get_volume()}% | {applied_spd:.2f}x")
        self._current_chapters = []
        threading.Thread(target=self._prefetch_chapters, args=(item.url, req_seq), daemon=True).start()

        self._current_item = item
        self._current_audio_only = use_audio_only
        self._active_audio_format_id = audio_format_id
        self._forced_video = (audio_only is False)
        self._last_resume_save_ts = time.time()

        load_msg = _("main.player.loading", title=item.title)
        self.now_playing_lbl.SetLabel(load_msg)
        self.SetStatusText(load_msg)
        speaker.say(load_msg, category="player")

        cache_key = (item.video_id or item.url, use_audio_only, audio_format_id)
        cached = self._prefetched_streams.pop(cache_key, None)

        def _worker() -> None:
            try:
                if cached is not None:
                    primary_url, sep_audio, headers, resolved_title = cached
                else:
                    primary_url, sep_audio, headers, resolved_title = self.yt.resolve_stream_urls(
                        item.url,
                        audio_only=use_audio_only,
                        audio_format_id=audio_format_id,
                    )
                title = resolved_title or item.title
                wx.CallAfter(
                    self._start_mpv_if_current,
                    req_seq,
                    primary_url,
                    sep_audio,
                    headers,
                    title,
                    use_audio_only,
                    start_pos,
                )
            except Exception as exc:
                wx.CallAfter(self._report_play_error_if_current, req_seq, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

        if "/shorts/" in (item.url or "") or (q_tab._paging_source and q_tab._paging_source.get("kind") == "shorts_feed"):
            self._schedule_next_short_prefetch(item, use_audio_only, tab=q_tab)
        self._maybe_auto_load_next_page(q_tab, item)

    def _schedule_next_short_prefetch(
        self,
        current_item: VideoItem,
        audio_only: bool,
        tab: SearchListTab | None = None,
    ) -> None:
        t = tab or self._active_tab
        videos = [it for it in t.results if it.item_type == "video"]
        cur_idx = next(
            (i for i, it in enumerate(videos) if (it.video_id or it.url) == (current_item.video_id or current_item.url)),
            -1,
        )
        if cur_idx < 0 or cur_idx + 1 >= len(videos):
            return
        nxt = videos[cur_idx + 1]
        ckey = (nxt.video_id or nxt.url, audio_only, None)
        if ckey in self._prefetched_streams:
            return

        def _pre() -> None:
            try:
                res = self.yt.resolve_stream_urls(nxt.url, audio_only=audio_only, audio_format_id=None)
                if len(self._prefetched_streams) > 8:
                    self._prefetched_streams.clear()
                self._prefetched_streams[ckey] = res
            except Exception:
                pass

        threading.Thread(target=_pre, daemon=True).start()

    def _start_mpv_if_current(
        self,
        req_seq: int,
        primary_url: str,
        sep_audio: str | None,
        headers: dict[str, str],
        title: str,
        audio_only: bool,
        start_pos: float | None = None,
    ) -> None:
        if not self or req_seq != self._play_seq:
            return
        self._start_mpv_playback(primary_url, sep_audio, headers, title, audio_only, start_pos=start_pos)

    def _report_play_error_if_current(self, req_seq: int, err: str) -> None:
        if not self or req_seq != self._play_seq:
            return
        self._report_error(err)

    def _load_playlist_worker(
        self,
        url: str,
        autoplay_if_single: bool = False,
        audio_only: bool | None = None,
        owned: bool = False,
        title: str = "",
        tab: SearchListTab | None = None,
    ) -> None:
        t = tab or self._active_tab
        limit = self._get_page_limit()
        src = {"kind": "playlist", "url": url, "owned": owned, "title": title}
        try:
            items, has_more = self._fetch_source_page(src, start=1, limit=limit)
            if autoplay_if_single and len(items) == 1 and items[0].item_type == "video":
                track = items[0]

                def _play_single() -> None:
                    self._played_ids = {track.video_id} if track.video_id else set()
                    self._play_video_item(track, audio_only=audio_only, tab=t)

                wx.CallAfter(_play_single)
                return
            wx.CallAfter(self._set_results, items, True, True, 0, has_more, src, len(items) + 1, t)
        except Exception as exc:
            wx.CallAfter(self._report_error, str(exc))

    def _start_mpv_playback(
        self,
        primary_url: str,
        sep_audio: str | None,
        headers: dict[str, str],
        title: str,
        audio_only: bool,
        start_pos: float | None = None,
    ) -> None:
        self.player.play_stream(
            primary_url,
            sep_audio,
            headers,
            title=title,
            audio_only=audio_only,
            start_pos=start_pos,
        )
        self._register_media_hotkeys()
        self._apply_video_panel_visibility()
        tag = f" {_('main.player.audio_only_tag')}" if audio_only else ""
        msg = f"{_('main.player.playing', title=title)}{tag}"
        self.now_playing_lbl.SetLabel(msg)
        self.SetStatusText(msg)

    def _action_toggle_pause(self) -> None:
        if not self.player.has_media():
            return
        paused = self.player.toggle_pause()
        if paused is None:
            return
        title = self.player.get_current_title()
        msg = _("main.player.paused", title=title) if paused else _("main.player.playing", title=title)
        self.now_playing_lbl.SetLabel(msg)
        self.SetStatusText(msg)
        speaker.say(msg, category="player")

    def _action_stop(self) -> None:
        self._save_current_resume_pos()
        self._exit_fullscreen_if_active()
        self._current_item = None
        self._current_chapters = []
        self._forced_video = False
        self.player.stop()
        self._unregister_media_hotkeys()
        self._apply_video_panel_visibility()
        self.now_playing_lbl.SetLabel(_("main.player.idle"))
        self.time_lbl.SetLabel("0:00 / 0:00")
        self.SetStatusText(_("main.player.idle"))
        speaker.say(_("main.player.idle"), category="player")

    def _action_seek(self, big: bool, forward: bool) -> None:
        if not self.player.has_media():
            return
        step = int(self.config.get("playback", "seek_step_big" if big else "seek_step", default=60 if big else 10) or 10)
        delta = step if forward else -step
        pos = self.player.seek(delta)
        if pos is not None:
            speaker.say(format_duration(pos) or "0:00", category="player")

    def _action_volume(self, delta: int) -> None:
        vol = self.player.change_volume(delta)
        spd = self.player.get_speed()
        self.vol_lbl.SetLabel(f"Vol: {vol}% | {spd:.2f}x")
        speaker.say(f"{vol}%", category="player")

    def _action_mute(self) -> None:
        muted = self.player.toggle_mute()
        speaker.say("Muted" if muted else f"{self.player.get_volume()}%", category="player")

    def _action_speed(self, direction: int) -> None:
        step = float(self.config.get("playback", "speed_step", default=0.25) or 0.25)
        spd = self.player.change_speed(step * direction)
        if self.config.get("playback", "remember_speed", default=False) and self._current_item and self._current_item.video_id:
            self.auth.set_video_speed(self._current_item.video_id, spd)
        vol = self.player.get_volume()
        self.vol_lbl.SetLabel(f"Vol: {vol}% | {spd:.2f}x")
        speaker.say(f"{spd:.2f}x", category="player")

    def _action_speed_reset(self) -> None:
        spd = self.player.reset_speed()
        if self.config.get("playback", "remember_speed", default=False) and self._current_item and self._current_item.video_id:
            self.auth.set_video_speed(self._current_item.video_id, spd)
        vol = self.player.get_volume()
        self.vol_lbl.SetLabel(f"Vol: {vol}% | {spd:.2f}x")
        speaker.say("1.0x", category="player")

    def _sync_playback_menu_checks(self) -> None:
        rep = str(self.config.get("playback", "repeat_mode", default="off") or "off")
        mit = getattr(self, "_repeat_menu_items", {}).get(rep)
        if mit:
            mit.Check(True)
        shf = getattr(self, "_shuffle_menu_item", None)
        if shf:
            shf.Check(bool(self.config.get("playback", "shuffle", default=False)))

    def _set_repeat_mode(self, mode: str) -> None:
        if mode not in ("off", "one", "all"):
            mode = "off"
        self.config.set("playback", "repeat_mode", mode)
        self._sync_playback_menu_checks()
        self._announce_status(_("msg.repeat_mode", mode=_(f"settings.repeat.{mode}")), category="player")

    def _cycle_repeat_mode(self) -> None:
        order = ("off", "one", "all")
        cur = str(self.config.get("playback", "repeat_mode", default="off") or "off")
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "off"
        self._set_repeat_mode(nxt)

    def _on_shuffle_menu(self, _event: wx.CommandEvent) -> None:
        if not self._shuffle_menu_item:
            return
        new_val = bool(self._shuffle_menu_item.IsChecked())
        self.config.set("playback", "shuffle", new_val)
        state = _("common.enabled") if new_val else _("common.disabled")
        self._announce_status(_("msg.shuffle_state", state=state), category="player")

    def _toggle_shuffle(self) -> None:
        cur = bool(self.config.get("playback", "shuffle", default=False))
        nxt = not cur
        self.config.set("playback", "shuffle", nxt)
        self._sync_playback_menu_checks()
        state = _("common.enabled") if nxt else _("common.disabled")
        self._announce_status(_("msg.shuffle_state", state=state), category="player")

    def _open_equalizer_dialog(self) -> None:
        cur_p = str(self.config.get("playback", "eq_preset", default="flat") or "flat")
        cur_b = list(self.config.get("playback", "eq_bands", default=[0] * 10) or [0] * 10)
        cur_n = bool(self.config.get("playback", "normalize_audio", default=False))
        with EqualizerDialog(self, preset=cur_p, bands=cur_b, normalize=cur_n, player=self.player) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                pb = self.config.data.setdefault("playback", {})
                pb["eq_preset"] = dlg.preset
                pb["eq_bands"] = list(dlg.bands)
                pb["normalize_audio"] = bool(dlg.normalize)
                self.config.save()
                self.player.apply_audio_effects(dlg.preset, dlg.bands, dlg.normalize)
                self._announce_status(_("eq.saved_status", preset=_(f"eq.preset.{dlg.preset}")), category="player")

    def _check_new_uploads(self, interactive: bool = True) -> None:
        if interactive and self._new_uploads_cache:
            self._switch_to_tab(self.tab_yt, focus_search=False)
            items = list(self._new_uploads_cache)
            self._new_uploads_cache.clear()
            self._set_results(items, announce=False, paging_source={"kind": "new_uploads"}, tab=self.tab_yt)
            self._announce_status(_("notif.found", count=len(items)), category="search")
            return
        if not self.auth.get_subscriptions() and not self.auth.is_google_signed_in():
            if interactive:
                self._announce_status(_("msg.no_subs"), category="search")
            return
        if interactive:
            self._announce_status(_("notif.checking"), category="search")

        def _worker() -> None:
            try:
                new_items, baseline_init = self.auth.detect_new_subscription_uploads(max_per_channel=3, manual=interactive)
                wx.CallAfter(self._on_new_uploads_checked, new_items, baseline_init, interactive, None)
            except Exception as exc:
                wx.CallAfter(self._on_new_uploads_checked, [], False, interactive, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_new_uploads_checked(
        self,
        new_items: list[VideoItem],
        baseline_init: bool,
        interactive: bool,
        err: str | None,
        done_cb: Callable[[], None] | None = None,
    ) -> None:
        try:
            if not self:
                return
            if err:
                if interactive:
                    self._report_error(err)
                return
            if new_items:
                if interactive:
                    self._switch_to_tab(self.tab_yt, focus_search=False)
                    self._new_uploads_cache.clear()
                    self._set_results(new_items, announce=False, paging_source={"kind": "new_uploads"}, tab=self.tab_yt)
                    self._announce_status(_("notif.found", count=len(new_items)), category="search")
                    return
                self._new_uploads_cache = list(new_items)
                msg = _("notif.startup_found", count=len(new_items))
                self.SetStatusText(msg)
                speaker.say(msg, category="search")
                if getattr(self, "_tray_icon", None):
                    try:
                        self._tray_icon.ShowBalloon(_("app.title"), msg, 5000, wx.ICON_INFORMATION)
                    except Exception:
                        pass
                if self.config.get("notifications", "show_popup", default=True) and self.IsShownOnScreen():
                    self.Raise()
                    ans = wx.MessageBox(
                        _("notif.popup_prompt", count=len(new_items)),
                        _("app.title"),
                        wx.YES_NO | wx.ICON_INFORMATION,
                        self,
                    )
                    if ans == wx.YES:
                        self._switch_to_tab(self.tab_yt, focus_search=False)
                        items = list(self._new_uploads_cache)
                        self._new_uploads_cache.clear()
                        self._set_results(items, announce=True, paging_source={"kind": "new_uploads"}, tab=self.tab_yt)
            elif interactive:
                self._announce_status(_("notif.none"), category="search")
        finally:
            if done_cb:
                done_cb()

    def _on_player_state_change(self, state: str) -> None:
        wx.CallAfter(self._sync_player_ui, state)

    def _sync_player_ui(self, state: str) -> None:
        if not self:
            return
        if state == "eof":
            self._handle_playback_eof()
            return
        if state == "idle" and not self.player.has_media():
            self._unregister_media_hotkeys()
            self._apply_video_panel_visibility()
            self.now_playing_lbl.SetLabel(_("main.player.idle"))
            self.time_lbl.SetLabel("0:00 / 0:00")

    def _start_ytm_autoplay_radio(self, tab: SearchListTab, seed_item: VideoItem) -> None:
        src = {"kind": "ytm_radio", "video_id": seed_item.video_id, "title": seed_item.title}
        limit = self._get_page_limit()
        self._announce_status(_("msg.ytm_loading_radio", title=seed_item.title), category="player")

        def _worker() -> None:
            try:
                items, has_more = self._fetch_source_page(src, start=1, limit=limit)
                nxt_candidates = [it for it in items if it.item_type == "video" and it.video_id != seed_item.video_id]
                if not items:
                    wx.CallAfter(self._stop_idle_ui)
                    return

                def _apply() -> None:
                    self._set_results(items, announce=False, push_history=True, select_idx=0, has_more=has_more, paging_source=src, next_start=len(items) + 1, tab=tab)
                    pick = nxt_candidates[0] if nxt_candidates else items[0]
                    if pick.video_id:
                        self._played_ids.add(pick.video_id)
                    idx = next((i for i, x in enumerate(tab.results) if x.video_id == pick.video_id), 0)
                    tab.results_list.Select(idx)
                    tab.results_list.Focus(idx)
                    self._play_video_item(pick, audio_only=True, tab=tab)

                wx.CallAfter(_apply)
            except Exception:
                wx.CallAfter(self._stop_idle_ui)

        threading.Thread(target=_worker, daemon=True).start()

    def _stop_idle_ui(self) -> None:
        self._exit_fullscreen_if_active()
        self._unregister_media_hotkeys()
        self._apply_video_panel_visibility()
        self.now_playing_lbl.SetLabel(_("main.player.idle"))
        self.time_lbl.SetLabel("0:00 / 0:00")

    def _handle_playback_eof(self) -> None:
        if self._current_item and self._current_item.video_id:
            self.auth.clear_resume_position(self._current_item.video_id)
        q_tab = self._playing_tab or self._active_tab
        repeat_mode = str(self.config.get("playback", "repeat_mode", default="off") or "off")
        shuffle = bool(self.config.get("playback", "shuffle", default=False))
        ytm_cont = (q_tab.tab_key == "ytm") and bool(self.config.get("playback", "ytm_autoplay_radio", default=True))

        if repeat_mode == "one" and self._current_item is not None:
            self._play_video_item(self._current_item, audio_only=self._current_audio_only, start_pos=0.0, tab=q_tab)
            return

        videos = [(i, it) for i, it in enumerate(q_tab.results) if it.item_type == "video"]
        if not videos or (repeat_mode == "off" and not shuffle and not ytm_cont):
            self._stop_idle_ui()
            return

        if shuffle:
            unplayed = [(i, it) for i, it in videos if it.video_id not in self._played_ids]
            if not unplayed:
                if q_tab._paging_source and q_tab._has_more:
                    self._on_load_more(tab=q_tab, autoplay_new=True, quiet=True)
                    return
                if repeat_mode == "all":
                    self._played_ids.clear()
                    unplayed = videos
                elif ytm_cont and self._current_item and self._current_item.video_id:
                    self._start_ytm_autoplay_radio(q_tab, self._current_item)
                    return
                else:
                    self._stop_idle_ui()
                    return
            next_idx, next_item = random.choice(unplayed)
        else:
            cur_pos = next((pos for pos, (_i, it) in enumerate(videos) if self._current_item and it.video_id == self._current_item.video_id), -1)
            nxt_pos = cur_pos + 1
            if nxt_pos >= len(videos):
                if q_tab._paging_source and q_tab._has_more:
                    self._on_load_more(tab=q_tab, autoplay_new=True, quiet=True)
                    return
                if repeat_mode == "all":
                    nxt_pos = 0
                elif ytm_cont and self._current_item and self._current_item.video_id:
                    self._start_ytm_autoplay_radio(q_tab, self._current_item)
                    return
                else:
                    self._stop_idle_ui()
                    return
            next_idx, next_item = videos[nxt_pos]

        if next_item.video_id:
            self._played_ids.add(next_item.video_id)
        q_tab.results_list.Select(next_idx)
        q_tab.results_list.Focus(next_idx)
        self._play_video_item(next_item, audio_only=self._current_audio_only, tab=q_tab)

    def _on_ui_timer(self, _event: wx.TimerEvent) -> None:
        if not self.player.has_media():
            return
        pos = self.player.get_position()
        dur = self.player.get_duration()
        pos_s = format_duration(pos) or "0:00"
        dur_s = format_duration(dur) or "0:00"
        self.time_lbl.SetLabel(f"{pos_s} / {dur_s}")
        if time.time() - self._last_resume_save_ts >= 5.0:
            self._save_current_resume_pos()

    # ------------------------------------------------------------------
    # Video Details, Comments, Rating, Downloads, Utilities
    # ------------------------------------------------------------------

    def _view_description(self) -> None:
        item = self._get_selected_item()
        if not item:
            speaker.say(_("msg.select_item"))
            return
        if item.item_type != "video":
            self._announce_status(_("msg.video_only_action"))
            return
        with DescriptionDialog(self, self.yt, item.url, item.title) as dlg:
            dlg.ShowModal()

    def _view_lyrics(self) -> None:
        item = self._get_selected_item()
        if not item:
            speaker.say(_("msg.select_item"))
            return
        if item.item_type != "video":
            self._announce_status(_("msg.video_only_action"))
            return
        with LyricsDialog(self, self.yt, item.url, item.title, auth_client=self._get_ytm_auth_client()) as dlg:
            dlg.ShowModal()

    def _view_comments(self) -> None:
        item = self._get_selected_item()
        if not item:
            speaker.say(_("msg.select_item"))
            return
        if item.item_type != "video":
            self._announce_status(_("msg.video_only_action"))
            return
        with CommentsDialog(self, self.yt, item.url, item.title, auth=self.auth) as dlg:
            dlg.ShowModal()

    def _view_subtitles(self) -> None:
        item = self._get_selected_item()
        if not item:
            speaker.say(_("msg.select_item"))
            return
        if item.item_type != "video":
            self._announce_status(_("msg.video_only_action"))
            return
        with SubtitlesDialog(self, self.yt, item.url, item.title) as dlg:
            dlg.ShowModal()

    def _download_clip_selected(self) -> None:
        item = self._get_selected_item()
        if not item:
            speaker.say(_("msg.select_item"), category="downloads")
            return
        if item.item_type != "video":
            self._announce_status(_("msg.video_only_action"), category="downloads")
            return
        with ClipDownloadDialog(self, item.title) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            self.download_manager.start_download(
                f"{item.title} (clip)",
                item.url,
                dlg.mode,
                allow_playlist=False,
                start_sec=dlg.start_sec,
                end_sec=dlg.end_sec,
            )

    def _rename_selected_playlist(self) -> None:
        item = self._get_selected_item()
        if not item or item.item_type != "playlist" or not item.video_id:
            return
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        with wx.TextEntryDialog(self, _("playlist.rename_prompt"), _("ctx.rename_playlist"), value=item.title) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            new_title = dlg.GetValue().strip()
        if not new_title or new_title == item.title:
            return

        def _worker() -> None:
            try:
                self.auth.rename_online_playlist(item.video_id, new_title)
                wx.CallAfter(self._on_playlist_renamed, item, new_title)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_playlist_renamed(self, item: VideoItem, new_title: str) -> None:
        item.title = new_title
        self._apply_live_sort(announce=False)
        self._announce_status(_("playlist.renamed", title=new_title), category="actions")

    def _delete_selected_playlist(self) -> None:
        item = self._get_selected_item()
        if not item or item.item_type != "playlist" or not item.video_id:
            return
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        confirm = wx.MessageBox(
            _("playlist.delete_confirm", title=item.title),
            _("app.title"),
            wx.YES_NO | wx.ICON_WARNING,
            self,
        )
        if confirm != wx.YES:
            return

        def _worker() -> None:
            try:
                self.auth.delete_online_playlist(item.video_id)
                wx.CallAfter(self._on_playlist_deleted, item)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_playlist_deleted(self, item: VideoItem) -> None:
        self._raw_results = [it for it in self._raw_results if it is not item and it.video_id != item.video_id]
        self._apply_live_sort(announce=False)
        self._announce_status(_("playlist.deleted", title=item.title), category="actions")

    def _edit_selected_playlist_privacy(self) -> None:
        item = self._get_selected_item()
        if not item or item.item_type != "playlist" or not item.video_id:
            return
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        with PlaylistPrivacyDialog(self, item.title) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            priv, desc = dlg.get_values()

        def _worker() -> None:
            try:
                self.auth.set_online_playlist_privacy(item.video_id, priv)
                if desc:
                    self.auth.set_online_playlist_description(item.video_id, desc)
                wx.CallAfter(self._announce_status, _("playlist.privacy_updated", title=item.title), "actions")
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _move_selected_playlist_track(self, delta: int) -> None:
        idx = self.results_list.GetFirstSelected()
        if not (0 <= idx < len(self.results)) or not self._paging_source or self._paging_source.get("kind") != "playlist":
            return
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        target_idx = idx + delta
        if not (0 <= target_idx < len(self.results)):
            return
        item = self.results[idx]
        if not item.set_video_id:
            return
        pl_url = str(self._paging_source.get("url") or "")
        m = re.search(r"[?&]list=([A-Za-z0-9_-]+)", pl_url)
        pl_id = m.group(1) if m else pl_url
        # YouTube ACTION_MOVE_VIDEO_BEFORE takes movedSetVideoIdPredecessor (setVideoId before target slot, or None for index 0)
        if delta < 0:
            pred_svid = self.results[target_idx - 1].set_video_id if target_idx > 0 else None
        else:
            pred_svid = self.results[target_idx].set_video_id

        def _worker() -> None:
            try:
                self.auth.move_online_playlist_video(pl_id, item.set_video_id, target_set_video_id=pred_svid or None)
                wx.CallAfter(self._on_playlist_track_moved, idx, target_idx)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_playlist_track_moved(self, old_idx: int, new_idx: int) -> None:
        if not (0 <= old_idx < len(self._raw_results)) or not (0 <= new_idx < len(self._raw_results)):
            return
        moved = self._raw_results.pop(old_idx)
        self._raw_results.insert(new_idx, moved)
        self._set_results(self._raw_results, announce=False, push_history=False, select_idx=new_idx, has_more=self._has_more, paging_source=self._paging_source, next_start=self._next_start)
        self._announce_status(_("playlist.track_moved", title=moved.title), category="actions")

    def _remove_selected_from_current_playlist(self) -> None:
        item = self._get_selected_item()
        if not item or not item.video_id or not self._paging_source or self._paging_source.get("kind") != "playlist":
            return
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        pl_url = str(self._paging_source.get("url") or "")
        m = re.search(r"[?&]list=([A-Za-z0-9_-]+)", pl_url)
        pl_id = m.group(1) if m else pl_url
        if not pl_id:
            return

        def _worker() -> None:
            try:
                self.auth.set_video_in_online_playlist(pl_id, item.video_id, add=False)
                wx.CallAfter(self._on_removed_from_playlist, item)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_removed_from_playlist(self, item: VideoItem) -> None:
        self._raw_results = [it for it in self._raw_results if it is not item and it.video_id != item.video_id]
        self._apply_live_sort(announce=False)
        self._announce_status(_("playlist.removed_item", title=item.title), category="actions")

    def _remove_selected_from_history(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        item = self._get_selected_item(tab=t)
        if not item:
            return
        key = item.video_id or item.url
        self.auth.remove_watch_history(key, tab=t.tab_key)
        t._raw_results = [it for it in t._raw_results if (it.video_id or it.url) != key]
        self._apply_live_sort(announce=False, tab=t)
        self._announce_status(_("history.removed", title=item.title), category="actions")

    def _clear_watch_history(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        confirm = wx.MessageBox(
            _("history.clear_confirm"),
            _("app.title"),
            wx.YES_NO | wx.ICON_QUESTION,
            self,
        )
        if confirm != wx.YES:
            return
        self.auth.clear_watch_history(tab=t.tab_key)
        self._set_results([], announce=False, tab=t)
        self._announce_status(_("history.cleared"), category="actions")

    def _prompt_google_signin(self) -> None:
        res = wx.MessageBox(_("msg.google_required"), _("app.title"), wx.YES_NO | wx.ICON_QUESTION, self)
        if res == wx.YES:
            self._open_account_dialog()

    def _toggle_rate_selected(self, desired: str) -> None:
        item = self._get_selected_item()
        if not item or not item.video_id:
            speaker.say(_("msg.select_item"), category="actions")
            return
        cur = self._video_ratings.get(item.video_id, "")
        target = "none" if cur == desired else desired
        self._rate_selected(target)

    def _rate_selected(self, rating: str) -> None:
        item = self._get_selected_item()
        if not item or not item.video_id:
            speaker.say(_("msg.select_item"), category="actions")
            return
        if item.item_type != "video":
            self._announce_status(_("msg.video_only_action"), category="actions")
            return
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return

        def _worker() -> None:
            try:
                self.auth.rate_video(item.video_id, rating)
                wx.CallAfter(self._on_rated_done, item, rating)
            except Exception as exc:
                wx.CallAfter(self._report_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_rated_done(self, item: VideoItem, rating: str) -> None:
        if rating == "none":
            self._video_ratings.pop(item.video_id, None)
            msg = _("msg.rating_removed", title=item.title)
        elif rating == "like":
            self._video_ratings[item.video_id] = "like"
            msg = _("msg.rated_like", title=item.title)
        else:
            self._video_ratings[item.video_id] = "dislike"
            msg = _("msg.rated_dislike", title=item.title)
        self._announce_status(msg, category="actions")

    def _toggle_favorite_selected(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        item = self._get_selected_item(tab=t)
        if not item:
            speaker.say(_("msg.select_item"), category="actions")
            return
        added = self.auth.toggle_favorite(item, tab=t.tab_key)
        key = "msg.favorite_added" if added else "msg.favorite_removed"
        self._announce_status(_(key, title=item.title), category="actions")

    def _open_online_playlist_dialog(self) -> None:
        item = self._get_selected_item()
        if not item or not item.video_id:
            speaker.say(_("msg.select_item"), category="actions")
            return
        if item.item_type != "video":
            self._announce_status(_("msg.video_only_action"), category="actions")
            return
        if not self.auth.is_google_signed_in():
            self._announce_status(_("msg.signin_required_unavailable"), category="actions")
            return
        with OnlinePlaylistDialog(self, self.auth, item.video_id, item.title) as dlg:
            dlg.ShowModal()

    def _download_marked(self, mode: str, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if not t._marked_indices:
            speaker.say(_("batch.none_selected"), category="downloads")
            return
        selected = sorted(t._marked_indices)
        cnt = len(selected)
        in_playlist = bool(t._paging_source and t._paging_source.get("kind") == "playlist")
        num_mode = (
            str(self.config.get("download", "playlist_numbering", default="none") or "none")
            if in_playlist
            else "none"
        )
        total = len(t.results)
        for idx in selected:
            if 0 <= idx < len(t.results):
                it = t.results[idx]
                if it.item_type == "playlist":
                    self.download_manager.start_collection_download(it.title, it.url, mode, is_channel=False)
                elif it.item_type == "channel":
                    self.download_manager.start_collection_download(it.title, it.channel_url or it.url, mode, is_channel=True)
                else:
                    prefix = format_numbered_prefix(num_mode, idx + 1, total)
                    self.download_manager.start_download(
                        it.title,
                        it.url,
                        mode,
                        allow_playlist=False,
                        filename_prefix=prefix,
                    )
        self._exit_mark_mode(announce=False, tab=t)
        self._announce_status(_("batch.queued_count", count=cnt), category="downloads")

    def _download_selected(self, mode: str, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if t._marked_indices:
            self._download_marked(mode, tab=t)
            return
        item = self._get_selected_item(tab=t)
        if not item:
            speaker.say(_("msg.select_item"), category="downloads")
            return
        if item.item_type in ("channel", "playlist"):
            confirm = wx.MessageBox(
                _("msg.confirm_batch_download", title=item.title),
                _("app.title"),
                wx.YES_NO | wx.ICON_QUESTION,
                self,
            )
            if confirm != wx.YES:
                return
            target_url = item.url
            if item.item_type == "channel":
                base = (item.channel_url or item.url).rstrip("/")
                target_url = base if base.endswith(("/videos", "/shorts", "/streams")) else base + "/videos"
            self.download_manager.start_collection_download(
                item.title,
                target_url,
                mode,
                is_channel=(item.item_type == "channel"),
                on_error=lambda err: wx.CallAfter(self._report_error, err),
            )
            return

        self.download_manager.start_download(item.title, item.url, mode, allow_playlist=False)

    def _open_batch_select_for_item(self, item: VideoItem, is_channel_playlists: bool = False) -> None:
        target = (item.channel_url or item.url) if item.item_type == "channel" else item.url
        if item.item_type == "channel" and not is_channel_playlists:
            base = target.rstrip("/")
            target = base if base.endswith(("/videos", "/shorts", "/streams", "/podcasts")) else base + "/videos"
        sub = item.title if not is_channel_playlists else ""
        with BatchSelectDownloadDialog(
            self,
            self.yt,
            self.download_manager,
            title=item.title,
            fetch_url=target,
            is_channel_playlists=is_channel_playlists,
            subfolder=sub,
            auth=self.auth,
        ) as dlg:
            dlg.ShowModal()

    def _open_batch_select_current_list(self, tab: SearchListTab | None = None) -> None:
        t = tab or self._active_tab
        if not t.results:
            return
        with BatchSelectDownloadDialog(
            self,
            self.yt,
            self.download_manager,
            title=t.results_lbl.GetLabel(),
            items=t.results,
        ) as dlg:
            dlg.ShowModal()

    def _on_download_update(self, task: DownloadTask, event_type: str) -> None:
        def _ui() -> None:
            if not self:
                return
            if event_type == "started":
                msg = _("msg.download_started", title=task.title)
                self.SetStatusText(msg)
                speaker.say(msg, category="downloads")
            elif event_type == "progress":
                dl_s = format_bytes(task.downloaded_bytes)
                tot_s = format_bytes(task.total_bytes) if task.total_bytes > 0 else "?"
                self.SetStatusText(f"{task.title}: {task.progress:.0f}% ({dl_s} / {tot_s})")
            elif event_type == "done":
                short_name = os.path.basename(task.output_path) if task.output_path else task.title
                msg = _("msg.download_done", path=short_name)
                self.SetStatusText(msg)
                speaker.say(msg, category="downloads")
            elif event_type == "error":
                msg = _("msg.download_failed", error=task.error)
                self.SetStatusText(msg)
                speaker.say(msg, category="downloads")

        wx.CallAfter(_ui)

    def _announce_downloads(self) -> None:
        summary = self.download_manager.get_active_summary()
        self.SetStatusText(summary)
        speaker.say(summary, category="downloads")

    def _copy_selected_url(self) -> None:
        item = self._get_selected_item()
        if not item:
            speaker.say(_("msg.select_item"), category="actions")
            return
        if copy_text_to_clipboard(item.url):
            self._announce_status(_("msg.copied"), category="actions")

    def _copy_selected_direct_url(self) -> None:
        item = self._get_selected_item()
        if not item:
            speaker.say(_("msg.select_item"), category="actions")
            return
        if item.item_type != "video":
            self._announce_status(_("msg.video_only_action"), category="actions")
            return
        self._announce_status(_("msg.resolving_direct_url"), category="actions")
        use_audio_only = bool(self.config.get("playback", "audio_only_default", default=True))
        afid = (
            self._active_audio_format_id
            if (self._current_item and self._current_item.url == item.url)
            else None
        )

        def _worker() -> None:
            try:
                primary_url, _sep, _hdr, _ttl = self.yt.resolve_stream_urls(
                    item.url,
                    audio_only=use_audio_only,
                    audio_format_id=afid,
                )
                wx.CallAfter(self._on_direct_url_ready, primary_url, None)
            except Exception as exc:
                wx.CallAfter(self._on_direct_url_ready, "", str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_direct_url_ready(self, direct_url: str, err: str | None) -> None:
        if not self:
            return
        if err or not direct_url:
            self._report_error(err or "Could not resolve direct URL.")
            return
        if copy_text_to_clipboard(direct_url):
            self._announce_status(_("msg.direct_url_copied"), category="actions")

    def _open_selected_in_browser(self) -> None:
        item = self._get_selected_item()
        if not item:
            speaker.say(_("msg.select_item"), category="actions")
            return
        webbrowser.open(item.url)

    # ------------------------------------------------------------------
    # Dialogs, HTML Help & Updates
    # ------------------------------------------------------------------

    def _open_account_dialog(self) -> None:
        with AccountDialog(self, self.config, self.auth) as dlg:
            dlg.ShowModal()
        self._build_menubar()

    def _open_guide_dialog(self) -> None:
        with GuideDialog(self) as dlg:
            dlg.ShowModal()

    def _open_user_guide_dialog(self) -> None:
        lang = i18n.active_language
        path = DOCS_DIR / f"help_{lang}.html"
        if not path.is_file():
            path = DOCS_DIR / "help_en.html"
        if path.is_file():
            webbrowser.open(path.as_uri())
        else:
            wx.MessageBox(f"Help file not found: {path}", _("app.title"), wx.OK | wx.ICON_ERROR, self)

    def _open_whatsnew_dialog(self) -> None:
        lang = i18n.active_language
        path = DOCS_DIR / f"whatsnew_{lang}.html"
        if not path.is_file():
            path = DOCS_DIR / "whatsnew_en.html"
        if path.is_file():
            webbrowser.open(path.as_uri())
        else:
            wx.MessageBox(f"File not found: {path}", _("app.title"), wx.OK | wx.ICON_ERROR, self)

    def _open_downloads_dialog(self) -> None:
        with DownloadsDialog(self, self.download_manager, self.config) as dlg:
            dlg.ShowModal()

    def _open_settings(self, initial_tab: int = 0) -> None:
        with SettingsDialog(self, self.config) as dlg:
            if 0 <= initial_tab < dlg.notebook.GetPageCount():
                dlg.notebook.SetSelection(initial_tab)
            if dlg.ShowModal() == wx.ID_OK:
                speaker.apply_config(self.config)
                error_logger.apply_config(self.config)
                self.hotkeys.load_from_config(self.config.get("hotkeys", default={}))
                self._sync_global_hotkeys()
                self.player.apply_settings()
                self._sync_playback_menu_checks()
                self.vol_lbl.SetLabel(f"Vol: {self.player.get_volume()}% | {self.player.get_speed():.2f}x")
                self._apply_video_panel_visibility()
                self._update_load_more_btn()
                set_active_theme_mode(str(self.config.get("theme", default="system") or "system"))
                apply_theme(self)
                if dlg.language_changed:
                    i18n.set_language(str(self.config.get("language", default="system")))
                    self._update_frame_title()
                    self._build_menubar()
                    for tab in (self.tab_yt, self.tab_ytm):
                        if tab.results:
                            self._apply_live_sort(announce=False, tab=tab)
                    ans = wx.MessageBox(
                        _("msg.restart_lang_prompt"),
                        _("settings.title"),
                        wx.YES_NO | wx.ICON_QUESTION,
                        self,
                    )
                    if ans == wx.YES:
                        self._relaunch_app()
                else:
                    self._build_menubar()

    def _relaunch_app(self) -> None:
        cmd = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(APP_DIR / "main.py")]
        subprocess.Popen(cmd, close_fds=True)
        wx.CallAfter(self.Close)

    def _show_about(self) -> None:
        with AboutDialog(self) as dlg:
            dlg.ShowModal()

    def _check_app_updates_interactive(self) -> None:
        self._announce_status(_("settings.upd_checking"))

        def _worker() -> None:
            try:
                res = check_app_updates(channel="stable")
                wx.CallAfter(self._on_app_update_popup, res, None)
            except Exception as exc:
                wx.CallAfter(self._on_app_update_popup, None, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_app_update_popup(self, res, err: str | None) -> None:
        if not self:
            return
        if err or res is None:
            msg = _("settings.upd_failed", error=err or "Unknown")
            self.SetStatusText(msg)
            wx.MessageBox(msg, _("settings.app_upd_box"), wx.OK | wx.ICON_ERROR, self)
            return
        if res.update_available:
            with AppUpdateDialog(self, res) as dlg:
                dlg.ShowModal()
        else:
            msg = _("settings.upd_up_to_date", version=res.current_version)
            self.SetStatusText(msg)
            wx.MessageBox(msg, _("settings.app_upd_box"), wx.OK | wx.ICON_INFORMATION, self)

    def _check_ytdlp_updates_interactive(self) -> None:
        ch = str(self.config.get("engine", "ytdlp_channel", default="stable") or "stable")
        self._announce_status(_("settings.upd_checking"))

        def _worker() -> None:
            try:
                res = check_for_updates(channel=ch)
                wx.CallAfter(self._on_ytdlp_update_popup, res, None)
            except Exception as exc:
                wx.CallAfter(self._on_ytdlp_update_popup, None, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_ytdlp_update_popup(self, res, err: str | None) -> None:
        if not self:
            return
        if err or res is None:
            msg = _("settings.upd_failed", error=err or "Unknown")
            self.SetStatusText(msg)
            wx.MessageBox(msg, _("settings.yt_upd_box"), wx.OK | wx.ICON_ERROR, self)
            return
        if res.update_available:
            confirm = wx.MessageBox(
                _("settings.upd_confirm_install", latest=res.latest_version, current=res.current_version),
                _("settings.yt_upd_box"),
                wx.YES_NO | wx.ICON_QUESTION,
                self,
            )
            if confirm == wx.YES:
                self._announce_status(_("settings.upd_downloading", version=res.latest_version))

                def _install_worker() -> None:
                    try:
                        install_update(res.download_url)
                        wx.CallAfter(
                            lambda: wx.MessageBox(
                                _("settings.upd_installed", version=res.latest_version),
                                _("settings.yt_upd_box"),
                                wx.OK | wx.ICON_INFORMATION,
                                self,
                            )
                        )
                    except Exception as exc:
                        wx.CallAfter(
                            lambda: wx.MessageBox(
                                _("settings.upd_failed", error=str(exc)),
                                _("settings.yt_upd_box"),
                                wx.OK | wx.ICON_ERROR,
                                self,
                            )
                        )

                threading.Thread(target=_install_worker, daemon=True).start()
        else:
            msg = _("settings.upd_up_to_date", version=res.current_version)
            self.SetStatusText(msg)
            wx.MessageBox(msg, _("settings.yt_upd_box"), wx.OK | wx.ICON_INFORMATION, self)

    def _ensure_window_focus(self) -> None:
        if not self or self.IsBeingDeleted() or not self.IsShownOnScreen():
            return
        if not self.IsEnabled():
            self.Enable(True)
        self.Raise()
        cur = self.FindFocus()
        if cur is None or wx.GetTopLevelParent(cur) is not self:
            target = self.results_list if (self.results and self.results_list.IsShown()) else self.search_ctrl
            if target and target.IsShown():
                target.SetFocus()

    def _enqueue_startup_step(self, step_fn: Callable[[Callable[[], None]], None]) -> None:
        if not self or self.IsBeingDeleted():
            return
        self._startup_prompt_queue.append(step_fn)
        if not self._startup_prompt_running:
            self._pump_startup_queue()

    def _finish_startup_step(self) -> None:
        if not self or self.IsBeingDeleted():
            return
        self._ensure_window_focus()
        self._startup_prompt_running = False
        if self._startup_prompt_queue:
            wx.CallAfter(self._pump_startup_queue)

    def _pump_startup_queue(self) -> None:
        if not self or self.IsBeingDeleted():
            return
        if not self._startup_prompt_queue:
            self._startup_prompt_running = False
            self._ensure_window_focus()
            return
        has_open_modal = any(isinstance(c, wx.Dialog) and c.IsShown() for c in self.GetChildren())
        if not self.IsShownOnScreen() or has_open_modal:
            self._startup_prompt_running = True
            wx.CallLater(450, self._pump_startup_queue)
            return
        self._startup_prompt_running = True
        step_fn = self._startup_prompt_queue.pop(0)
        try:
            step_fn(self._finish_startup_step)
        except Exception as exc:
            error_logger.log_error("Startup prompt failed", exc)
            self._finish_startup_step()

    def _silent_startup_update_check(self) -> None:
        if not self or self.IsBeingDeleted():
            return
        check_app = bool(self.config.get("engine", "check_app_updates_on_start", default=True))
        check_yt = bool(self.config.get("engine", "check_updates_on_start", default=False))
        auto_yt = bool(self.config.get("engine", "auto_update_ytdlp_on_start", default=False))
        check_engines = bool(self.config.get("engine", "check_engines_on_start", default=True))
        auto_engines = bool(self.config.get("engine", "auto_update_engines_on_start", default=False))
        yt_ch = str(self.config.get("engine", "ytdlp_channel", default="stable") or "stable")
        check_notifs = bool(self.config.get("notifications", "check_on_start", default=False))

        def _worker() -> None:
            if check_app:
                try:
                    ares = check_app_updates(channel="stable")
                    if ares.update_available:
                        wx.CallAfter(
                            self._enqueue_startup_step,
                            lambda done, res=ares: self._on_startup_app_update_found(res, done_cb=done),
                        )
                except Exception:
                    pass
            if check_yt or auto_yt:
                try:
                    res = check_for_updates(channel=yt_ch)
                    if res.update_available:
                        if auto_yt:
                            wx.CallAfter(
                                self._announce_status,
                                _("settings.upd_auto_updating", version=res.latest_version),
                                "actions",
                            )
                            install_update(res.download_url)
                            wx.CallAfter(
                                self._announce_status,
                                _("settings.upd_installed", version=res.latest_version),
                                "actions",
                            )
                        elif check_yt:
                            wx.CallAfter(
                                self._enqueue_startup_step,
                                lambda done, r=res: self._on_startup_ytdlp_update_found(r, done_cb=done),
                            )
                except Exception:
                    pass
            if check_engines or auto_engines:
                try:
                    other_upds = check_all_engine_updates(include_ytdlp=False)
                    to_install = [u for u in other_upds if u.update_available]
                    if to_install:
                        if auto_engines:
                            self._run_companion_engine_install(to_install, notify_ui=False)
                        elif check_engines:
                            wx.CallAfter(
                                self._enqueue_startup_step,
                                lambda done, items=to_install: self._on_startup_engines_update_found(items, done_cb=done),
                            )
                except Exception:
                    pass
            if check_notifs and (self.auth.get_subscriptions() or self.auth.is_google_signed_in()):
                try:
                    new_items, baseline_init = self.auth.detect_new_subscription_uploads(max_per_channel=3, manual=False)
                    if new_items:
                        wx.CallAfter(
                            self._enqueue_startup_step,
                            lambda done, ni=new_items, bi=baseline_init: self._on_new_uploads_checked(
                                ni, bi, False, None, done_cb=done
                            ),
                        )
                except Exception:
                    pass

        threading.Thread(target=_worker, daemon=True).start()

    def _run_companion_engine_install(
        self,
        to_install: list[Any],
        notify_ui: bool = False,
        done_cb: Callable[[], None] | None = None,
    ) -> None:
        wx.CallAfter(
            self._announce_status,
            _("settings.engines_updating", count=len(to_install)),
            "actions",
        )
        done_names: list[str] = []
        errs: list[str] = []
        need_restart = False
        for upd in to_install:
            try:
                if install_engine_update(upd):
                    need_restart = True
                done_names.append(f"{upd.name} {upd.latest_version}")
            except Exception as exc:
                error_logger.log_error(f"Companion engine update failed ({upd.key})", exc)
                errs.append(f"{upd.name}: {exc}")
        wx.CallAfter(self._on_companion_engines_finished, done_names, errs, need_restart, notify_ui, done_cb)

    def _on_companion_engines_finished(
        self,
        done_names: list[str],
        errs: list[str],
        need_restart: bool,
        notify_ui: bool,
        done_cb: Callable[[], None] | None = None,
    ) -> None:
        finished_via_restart = False
        try:
            if not self or self.IsBeingDeleted():
                return
            if done_names:
                msg = _("settings.engines_updated", items=", ".join(done_names))
                if errs:
                    msg = f"{msg}\n\n{_('settings.engines_install_errors', errors=chr(10).join(errs))}"
                status_txt = msg.splitlines()[0]
                if need_restart and not notify_ui:
                    status_txt = f"{status_txt} ({_('settings.engines_restart_note')})"
                self._announce_status(status_txt, category="actions")
                if need_restart and self.IsShownOnScreen():
                    if notify_ui:
                        self.Raise()
                        ans = wx.MessageBox(
                            _("settings.engines_restart_prompt", message=msg),
                            _("settings.engines_box"),
                            wx.YES_NO | wx.ICON_QUESTION,
                            self,
                        )
                        if ans == wx.YES:
                            finished_via_restart = True
                            self._relaunch_app()
                            return
                    else:
                        self._enqueue_startup_step(
                            lambda done, m=msg: self._prompt_engine_restart(m, done_cb=done)
                        )
                elif notify_ui and self.IsShownOnScreen():
                    self.Raise()
                    wx.MessageBox(
                        msg,
                        _("settings.engines_box"),
                        wx.OK | (wx.ICON_WARNING if errs else wx.ICON_INFORMATION),
                        self,
                    )
            elif errs:
                err_msg = _("settings.engines_install_errors", errors="\n".join(errs))
                self._announce_status(err_msg.splitlines()[0], category="actions")
                if notify_ui and self.IsShownOnScreen():
                    self.Raise()
                    wx.MessageBox(err_msg, _("settings.engines_box"), wx.OK | wx.ICON_ERROR, self)
        finally:
            if done_cb and not finished_via_restart:
                done_cb()

    def _prompt_engine_restart(self, msg: str, done_cb: Callable[[], None] | None = None) -> None:
        relaunching = False
        try:
            if not self or self.IsBeingDeleted() or not self.IsShownOnScreen():
                return
            self.Raise()
            ans = wx.MessageBox(
                _("settings.engines_restart_prompt", message=msg),
                _("settings.engines_box"),
                wx.YES_NO | wx.ICON_QUESTION,
                self,
            )
            if ans == wx.YES:
                relaunching = True
                self._relaunch_app()
        finally:
            if done_cb and not relaunching:
                done_cb()

    def _on_startup_ytdlp_update_found(
        self,
        res: Any,
        done_cb: Callable[[], None] | None = None,
    ) -> None:
        if not self or self.IsBeingDeleted():
            if done_cb:
                done_cb()
            return
        msg = _("settings.upd_available", latest=res.latest_version, current=res.current_version)
        self._announce_status(msg)
        if not self.IsShownOnScreen():
            if done_cb:
                done_cb()
            return
        self.Raise()
        confirm = wx.MessageBox(
            _("settings.upd_confirm_install", latest=res.latest_version, current=res.current_version),
            _("settings.yt_upd_box"),
            wx.YES_NO | wx.ICON_QUESTION,
            self,
        )
        if confirm != wx.YES:
            if done_cb:
                done_cb()
            return

        self._announce_status(_("settings.upd_downloading", version=res.latest_version))

        def _install_worker() -> None:
            err_txt = ""
            try:
                install_update(res.download_url)
            except Exception as exc:
                err_txt = str(exc)

            def _after() -> None:
                try:
                    if not self or self.IsBeingDeleted():
                        return
                    if err_txt:
                        if self.IsShownOnScreen():
                            self.Raise()
                            wx.MessageBox(_("settings.upd_failed", error=err_txt), _("settings.yt_upd_box"), wx.OK | wx.ICON_ERROR, self)
                    else:
                        self._announce_status(_("settings.upd_installed", version=res.latest_version))
                        if self.IsShownOnScreen():
                            self.Raise()
                            wx.MessageBox(_("settings.upd_installed", version=res.latest_version), _("settings.yt_upd_box"), wx.OK | wx.ICON_INFORMATION, self)
                finally:
                    if done_cb:
                        done_cb()

            wx.CallAfter(_after)

        threading.Thread(target=_install_worker, daemon=True).start()

    def _on_startup_engines_update_found(
        self,
        to_install: list[Any],
        done_cb: Callable[[], None] | None = None,
    ) -> None:
        if not self or self.IsBeingDeleted():
            if done_cb:
                done_cb()
            return
        summary = "\n".join(
            f"• {u.name}: {u.current_version or '?'} -> {u.latest_version}"
            for u in to_install
        )
        msg = _("settings.engines_confirm_install", list=summary)
        self._announce_status(_("settings.engines_updates_found", count=len(to_install)))
        if not self.IsShownOnScreen():
            if done_cb:
                done_cb()
            return
        self.Raise()
        confirm = wx.MessageBox(
            msg,
            _("settings.engines_box"),
            wx.YES_NO | wx.ICON_QUESTION,
            self,
        )
        if confirm == wx.YES:
            threading.Thread(
                target=lambda: self._run_companion_engine_install(to_install, notify_ui=True, done_cb=done_cb),
                daemon=True,
            ).start()
        elif done_cb:
            done_cb()

    def _on_startup_app_update_found(
        self,
        ares,
        done_cb: Callable[[], None] | None = None,
    ) -> None:
        try:
            if not self or self.IsBeingDeleted():
                return
            msg = _("settings.app_upd_available", latest=ares.latest_version, current=ares.current_version)
            self._announce_status(msg)
            if self.IsShownOnScreen():
                self.Raise()
                with AppUpdateDialog(self, ares) as dlg:
                    dlg.ShowModal()
        finally:
            if done_cb:
                done_cb()

    def _announce_status(self, msg: str, category: str = "actions") -> None:
        self.SetStatusText(msg)
        speaker.say(msg, category=category)

    def _report_error(self, err: str) -> None:
        error_logger.log_error("Application error", err)
        msg = _("main.status.error", error=err)
        self.SetStatusText(msg)
        self.now_playing_lbl.SetLabel(_("main.player.idle"))
        speaker.say(msg, category="actions")

    def _minimize_to_tray(self) -> None:
        self._exit_fullscreen_if_active()
        self.Hide()
        self._register_tray_restore_hotkey()

    def _restore_from_tray(self) -> None:
        self._unregister_tray_restore_hotkey()
        if not self.IsShown():
            self.Show(True)
        if self.IsIconized():
            self.Iconize(False)
        self.Raise()
        if self.results:
            self.results_list.SetFocus()
        else:
            self.search_ctrl.SetFocus()

    def _on_iconize(self, event: wx.IconizeEvent) -> None:
        if event.IsIconized() and self.config.get("minimize_to_tray", default=False):
            wx.CallAfter(self._minimize_to_tray)
        event.Skip()

    def _quit_app(self) -> None:
        self._force_quit = True
        self.Close()

    def _on_close(self, event: wx.CloseEvent) -> None:
        if not self._force_quit and self.config.get("minimize_to_tray", default=False):
            event.Veto()
            self._minimize_to_tray()
            return
        self._save_current_resume_pos()
        self._unregister_tray_restore_hotkey()
        self._unregister_custom_global_hotkeys()
        self._unregister_media_hotkeys(force=True)
        self.sleep_timer.Stop()
        self.ui_timer.Stop()
        if getattr(self, "_tray_icon", None):
            try:
                self._tray_icon.Destroy()
            except Exception:
                pass
        self.player.shutdown()
        event.Skip()
