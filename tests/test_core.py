from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.paths import setup_portable_environment

setup_portable_environment()

import wx  # noqa: E402

from app.app_updater import _parse_ver, extract_localized_notes  # noqa: E402
from app.auth_service import AuthAndSubscriptionsService  # noqa: E402
from app.config import ConfigManager, DEFAULT_HOTKEYS  # noqa: E402
from app.hotkeys import HotkeyManager, format_shortcut_display, normalize_shortcut  # noqa: E402
from app.i18n import Translator, i18n  # noqa: E402
from app.innertube_client import InnerTubeAuthClient, load_cookies_txt_as_list, write_netscape_cookies  # noqa: E402
from app.player import MpvPlayer  # noqa: E402
from app.youtube_service import YouTubeService, extract_video_id, format_duration  # noqa: E402
from app.ytdlp_updater import _parse_ver_tuple, _pick_wheel_or_zip  # noqa: E402


def test_locales_complete() -> None:
    tr = Translator()
    base_keys = set(tr._strings["en"].keys())
    for lang in ("az", "ru", "tr", "uk", "ar", "de", "fr", "es"):
        lang_keys = set(tr._strings[lang].keys())
        missing = base_keys - lang_keys
        assert not missing, f"Locale {lang} missing keys: {missing}"


def test_config_and_hotkeys(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    cfg = ConfigManager(path=cfg_path)
    assert cfg.get("download", "audio_format") == "mp3"
    assert cfg.get("download", "mp3_bitrate") == "192"

    cfg.set("download", "mp3_bitrate", "320")
    cfg2 = ConfigManager(path=cfg_path)
    assert cfg2.get("download", "mp3_bitrate") == "320"

    hm = HotkeyManager(DEFAULT_HOTKEYS)
    assert hm.match("Return") == "play_selected"
    assert hm.match("Space") == "toggle_pause"
    assert hm.match("Escape") == "stop_playback"
    assert hm.match("Back") == "go_back"
    assert hm.match("Ctrl+Space") == "toggle_mark_item"
    assert hm.match("Shift+N") == "next_track"
    assert hm.match("Shift+P") == "prev_track"
    assert hm.match("Ctrl+E") == "favorite_toggle"
    assert hm.match("Ctrl+1") == "sort_default"
    assert hm.match("Ctrl+2") == "sort_title"
    assert hm.match("Ctrl+3") == "sort_channel"
    assert hm.match("Ctrl+4") == "sort_duration"
    assert hm.match("Ctrl+5") == "sort_date"
    assert normalize_shortcut("ctrl+shift+d") == "Ctrl+Shift+D"

    from app.paths import APP_DIR, resolve_download_folder

    assert resolve_download_folder("downloads") == APP_DIR / "downloads"
    assert resolve_download_folder(r"C:\Old\dist_latest\YouTubeClient\downloads") == APP_DIR / "downloads"
    assert resolve_download_folder(r"D:\MyMusic") == Path(r"D:\MyMusic")

    # Disabling a hotkey removes match
    custom = dict(DEFAULT_HOTKEYS)
    custom["toggle_pause"] = {"shortcut": "Space", "enabled": False}
    hm.load_from_config(custom)
    assert hm.match("Space") is None


def test_subscription_imports(tmp_path: Path, monkeypatch) -> None:
    subs_file = tmp_path / "subs.json"
    monkeypatch.setattr("app.auth_service.SUBSCRIPTIONS_FILE", subs_file)

    cfg = ConfigManager(path=tmp_path / "cfg.json")
    auth = AuthAndSubscriptionsService(cfg)

    # Localized Russian Google Takeout CSV
    csv_file = tmp_path / "subscriptions.csv"
    csv_file.write_text(
        "Идентификатор канала,URL канала,Название канала\n"
        "UC_x5XG1OV2P6uZZ5FSM9Ttw,http://www.youtube.com/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw,Google for Developers\n",
        encoding="utf-8",
    )
    added, total = auth.import_subscriptions_file(csv_file)
    assert added == 1 and total == 1
    assert auth.is_subscribed("UC_x5XG1OV2P6uZZ5FSM9Ttw")

    # OPML import
    opml_file = tmp_path / "subs.opml"
    opml_file.write_text(
        '<opml><body><outline text="Test Channel" xmlUrl="https://www.youtube.com/feeds/videos.xml?channel_id=UCBR8-60-B28hp2BmDPdntcQ"/></body></opml>',
        encoding="utf-8",
    )
    added2, total2 = auth.import_subscriptions_file(opml_file)
    assert added2 == 1 and total2 == 2

    # JSON import
    json_file = tmp_path / "subs.json"
    json_file.write_text(
        json.dumps([{"snippet": {"resourceId": {"channelId": "UCVHFbw7woebKtffvU1A1e_A"}, "title": "Android Developers"}}]),
        encoding="utf-8",
    )
    added3, total3 = auth.import_subscriptions_file(json_file)
    assert added3 == 1 and total3 == 3


def test_yt_helpers_and_updater() -> None:
    assert extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_video_id("https://youtu.be/dQw4w9WgXcQ?t=10") == "dQw4w9WgXcQ"
    assert format_duration(3665) == "1:01:05"
    assert _parse_ver_tuple("2026.11.24") > _parse_ver_tuple("2026.11.23")

    nightly_rel = {
        "assets": [
            {"name": "yt-dlp.exe", "browser_download_url": "https://example.com/yt-dlp.exe"},
            {"name": "yt-dlp", "browser_download_url": "https://example.com/yt-dlp"},
            {"name": "yt-dlp.tar.gz", "browser_download_url": "https://example.com/yt-dlp.tar.gz"},
        ],
        "zipball_url": "https://example.com/zipball",
    }
    assert _pick_wheel_or_zip(nightly_rel) == "https://example.com/yt-dlp"


def test_hotkey_display_localization() -> None:
    i18n.set_language("ru")
    assert format_shortcut_display("Return") == "Enter"
    assert format_shortcut_display("Shift+Return") == "Shift+Enter"
    assert format_shortcut_display("Space") == "Пробел"
    assert format_shortcut_display("Back") == "Backspace"
    assert format_shortcut_display("Left") == "Стрелка влево"

    i18n.set_language("en")
    assert format_shortcut_display("Return") == "Enter"
    assert format_shortcut_display("Space") == "Space"
    assert format_shortcut_display("Back") == "Backspace"


def test_mpv_stop_and_space_rule(tmp_path: Path) -> None:
    cfg = ConfigManager(path=tmp_path / "cfg.json")
    player = MpvPlayer(cfg)
    try:
        assert not player.has_media()
        # Space (toggle_pause) must do nothing when stopped
        assert player.toggle_pause() is None
        player.stop()
        assert not player.has_media()
        assert player.toggle_pause() is None
    finally:
        player.shutdown()


def test_yt_service_options(tmp_path: Path) -> None:
    cfg = ConfigManager(path=tmp_path / "cfg.json")
    yt = YouTubeService(cfg)
    opts = yt._build_base_opts()
    assert "ffmpeg_location" in opts
    assert "js_runtimes" in opts
    assert "quickjs" in opts["js_runtimes"]
    assert opts.get("remote_components") == ["ejs:github"]


def test_ui_frame_and_dialogs_construct(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("app.auth_service.SUBSCRIPTIONS_FILE", tmp_path / "subs.json")
    from app.paths import BIN_DIR, YTDLP_EXT_DIR
    assert YTDLP_EXT_DIR == BIN_DIR / "ytdlp_ext"

    app = wx.App(False)
    try:
        from app.app_updater import AppUpdateResult
        from app.paths import DOCS_DIR
        from app.ui.account_dialog import AccountDialog, GuideDialog
        from app.ui.details_dialogs import (
            AboutDialog,
            AppUpdateDialog,
            AudioTrackDialog,
            BatchSelectDownloadDialog,
            DownloadManager,
            DownloadTask,
            DownloadsDialog,
            OnlinePlaylistDialog,
            OpenUrlDialog,
            format_bytes,
            localize_comment_time,
        )
        from app.ui.hotkey_dialog import HotkeyCaptureDialog
        from app.ui.main_frame import MainFrame
        from app.ui.settings_dialog import SettingsDialog
        from app.youtube_service import VideoItem

        for lang in ("ru", "en", "tr", "az"):
            assert (DOCS_DIR / f"help_{lang}.html").is_file()
            assert (DOCS_DIR / f"whatsnew_{lang}.html").is_file()

        cfg = ConfigManager(path=tmp_path / "cfg.json")
        cfg.set("speech_announcements", False)
        cfg.set("engine", "check_app_updates_on_start", False)
        cfg.set("engine", "auto_update_engines_on_start", False)
        assert cfg.get("playback", "audio_only_default") is True
        assert cfg.get("playback", "show_video_panel") is False
        assert cfg.get("playback", "repeat_mode") == "off"
        assert cfg.get("playback", "shuffle") is False

        frame = MainFrame(cfg)
        assert frame.GetMenuBar() is not None
        assert frame.video_panel.AcceptsFocusFromKeyboard() is False
        assert not frame.video_panel.IsShown()

        # Verify clean Tab focusable controls on root_panel & active YouTube tab
        focusable_root = [w for w in frame.root_panel.GetChildren() if w.AcceptsFocusFromKeyboard()]
        assert focusable_root == [frame.notebook]
        focusable_yt = [w for w in frame.tab_yt.GetChildren() if w.AcceptsFocusFromKeyboard()]
        assert focusable_yt == [
            frame.tab_yt.search_ctrl,
            frame.tab_yt.search_type_choice,
            frame.tab_yt.filters_btn,
            frame.tab_yt.search_btn,
            frame.tab_yt.results_list,
        ]

        # Test mark mode + history Back navigation
        v1 = [VideoItem("v1", "First", "https://youtube.com/watch?v=dQw4w9WgXcQ")]
        v2 = [VideoItem("v2", "Second", "https://youtube.com/watch?v=jNQXAC9IVRw")]
        frame._set_results(v1, announce=False)
        frame._toggle_mark_selected()
        assert 0 in frame._marked_indices
        assert frame.results_list.HasCheckBoxes() is True
        assert frame.selection_panel.IsShown() is True
        assert frame.results_list.IsItemChecked(0) is True
        frame._toggle_mark_selected()
        assert 0 not in frame._marked_indices
        assert frame.results_list.IsItemChecked(0) is False
        frame._exit_mark_mode(announce=False)
        assert frame.results_list.HasCheckBoxes() is False
        assert not frame.selection_panel.IsShown()
        frame._set_results(v2, announce=False)
        assert len(frame._history) == 1
        frame._go_back()
        assert frame.results[0].video_id == "v1"

        # Test Load More button visibility and incremental append
        src = {"kind": "search", "query": "test", "search_type": "video"}
        frame._set_results(v1, announce=False, push_history=False, has_more=True, paging_source=src, next_start=2)
        assert frame.load_more_btn.IsShown() is True
        assert frame.load_more_btn.AcceptsFocusFromKeyboard() is True
        frame._append_results(v2, has_more=False, next_start=3)
        assert [x.video_id for x in frame.results] == ["v1", "v2"]
        assert frame.load_more_btn.IsShown() is False
        assert frame.load_more_btn.AcceptsFocusFromKeyboard() is False

        # Test pressing Enter on a new video stops previous active playback & increments _play_seq
        stopped = []
        orig_has = frame.player.has_media
        orig_stop = frame.player.stop
        orig_resolve = frame.yt.resolve_stream_urls
        try:
            frame.player.has_media = lambda: True  # type: ignore[method-assign]
            frame.player.stop = lambda: stopped.append(True)  # type: ignore[method-assign]
            frame.yt.resolve_stream_urls = lambda *_a, **_kw: ("https://example.com/a.m4a", None, {}, "T")  # type: ignore[method-assign]
            prev_seq = frame._play_seq
            frame._play_video_item(v1[0], audio_only=True)
            assert stopped == [True]
            assert frame._play_seq == prev_seq + 1
            frame._start_mpv_if_current(prev_seq, "https://stale", None, {}, "Stale", True)
            frame._play_seq += 99
        finally:
            frame.player.has_media = orig_has  # type: ignore[method-assign]
            frame.player.stop = orig_stop  # type: ignore[method-assign]
            frame.yt.resolve_stream_urls = orig_resolve  # type: ignore[method-assign]

        # Test _entry_to_item marks playlist?list= as playlist
        pl_item = frame.yt._entry_to_item({"id": "PL123", "title": "My PL", "url": "https://www.youtube.com/playlist?list=PL123"})
        assert pl_item is not None and pl_item.item_type == "playlist"

        dm = DownloadManager(frame.yt)
        assert "No active" in dm.get_active_summary() or dm.get_active_summary()
        batch_dlg = BatchSelectDownloadDialog(frame, frame.yt, dm, "Test", items=v1)
        assert batch_dlg.check_list.GetItemCount() == 1
        batch_dlg.check_list.CheckItem(0, True)
        assert batch_dlg.check_list.IsItemChecked(0) is True
        batch_dlg.Destroy()

        t = DownloadTask("1", "Test", "https://youtu.be/dQw4w9WgXcQ", "audio", "downloading", 50.0, 5 * 1024 * 1024, 10 * 1024 * 1024, 1024 * 1024, 5)
        dm.tasks.append(t)
        summary = dm.get_active_summary()
        assert "Test" in summary and "50%" in summary
        assert format_bytes(10 * 1024 * 1024) == "10.0 MB"

        # Instantiate every dialog cleanly to catch runtime construction errors
        acc_dlg = AccountDialog(frame, cfg, frame.auth)
        assert acc_dlg.signin_btn.IsShown() is True
        assert acc_dlg.sync_btn.IsShown() is False
        acc_dlg.Destroy()

        upd_res = AppUpdateResult("1.0.0", "1.1.0", "stable", True, "https://example.com", "", "Notes")
        about_dlg = AboutDialog(frame)
        about_txt = about_dlg.info_ctrl.GetValue()
        assert "Neyman Agayev" in about_txt and "neyman.agayev@gmail.com" in about_txt
        assert "ytdlp_ext" not in about_txt and "Bundled" not in about_txt
        about_dlg.Destroy()

        from app.theme import apply_theme
        assert apply_theme(frame, "dark") is True
        assert frame.GetBackgroundColour() == wx.Colour(30, 30, 30)
        assert apply_theme(frame, "light") is False
        assert cfg.get("theme", default="system") == "system"

        settings_dlg = SettingsDialog(frame, cfg)
        assert settings_dlg.theme_choice.GetCount() == 3
        assert settings_dlg.notebook.GetPageCount() == 6
        assert settings_dlg.audio_device_choice.GetCount() >= 1
        assert settings_dlg.speech_cat_panel.IsShown() is False
        settings_dlg.speech_cb.SetValue(True)
        wx.PostEvent(settings_dlg.speech_cb, wx.CommandEvent(wx.wxEVT_CHECKBOX, settings_dlg.speech_cb.GetId()))
        wx.YieldIfNeeded()
        assert settings_dlg.speech_cat_panel.IsShown() is True
        settings_dlg.Destroy()

        # Verify sorting state and View -> Sort menu default check
        assert frame._sort_menu_items["default"].IsChecked() is True
        s1 = VideoItem("id1", "Zebra", "https://youtube.com/watch?v=dQw4w9WgXcQ", channel="Beta", duration_sec=300, duration_str="5:00", published="01.01.2022")
        s2 = VideoItem("id2", "Apple", "https://youtube.com/watch?v=jNQXAC9IVRw", channel="Alpha", duration_sec=60, duration_str="1:00", published="01.05.2024")
        frame._set_results([s1, s2], announce=False, push_history=False)
        frame._set_sort_mode("title")
        assert [x.title for x in frame.results] == ["Apple", "Zebra"]
        frame._set_sort_mode("title")  # Toggle reverse
        assert [x.title for x in frame.results] == ["Zebra", "Apple"]
        frame._set_sort_mode("duration")
        assert [x.video_id for x in frame.results] == ["id2", "id1"]
        frame._set_sort_mode("date")  # Newest first on initial date sort
        assert [x.video_id for x in frame.results] == ["id2", "id1"]
        frame._set_sort_mode("default", toggle_if_same=False)
        assert [x.video_id for x in frame.results] == ["id1", "id2"]

        devs = frame.player.get_audio_devices()
        assert devs and devs[0][0] == "auto"

        for dlg in (
            GuideDialog(frame),
            AppUpdateDialog(frame, upd_res),
            HotkeyCaptureDialog(frame, "Test", "Space"),
            DownloadsDialog(frame, dm, cfg),
            OpenUrlDialog(frame, "https://youtu.be/dQw4w9WgXcQ"),
        ):
            dlg.Destroy()

        frame.auth.get_online_playlist_options = lambda _vid: [{"playlist_id": "PL1", "title": "My List", "contains": False}]  # type: ignore[method-assign]
        frame.yt.get_audio_tracks = lambda _u: [{"format_id": "251", "language": "en", "note": "original", "is_original": True, "abr": 128}]  # type: ignore[method-assign]
        pl_dlg = OnlinePlaylistDialog(frame, frame.auth, "dQw4w9WgXcQ", "Test")
        at_dlg = AudioTrackDialog(frame, frame.yt, "https://youtu.be/dQw4w9WgXcQ", "Test")
        pl_dlg.Destroy()
        at_dlg.Destroy()

        # Verify Help menu does not contain Import Guide and View menu has Favorites
        mb = frame.GetMenuBar()
        help_menu = mb.GetMenu(mb.GetMenuCount() - 1)
        help_labels = [it.GetItemLabelText() for it in help_menu.GetMenuItems() if not it.IsSeparator()]
        assert all("Import Guide" not in lbl and "импорту" not in lbl.lower() for lbl in help_labels)
        view_menu = mb.GetMenu(1)
        view_labels = [it.GetItemLabelText() for it in view_menu.GetMenuItems() if not it.IsSeparator()]
        assert any("Favorites" in lbl or "Избранное" in lbl for lbl in view_labels)

        frame.player.shutdown()
        frame.Destroy()
    finally:
        app.Destroy()


    i18n.set_language("ru")
    assert localize_comment_time("1 year ago") == "1 год назад"
    assert localize_comment_time("2 months ago (edited)") == "2 месяца назад (изменено)"
    i18n.set_language("tr")
    assert localize_comment_time("3 days ago") == "3 gün önce"
    i18n.set_language("az")
    assert localize_comment_time("1 year ago") == "1 il əvvəl"
    i18n.set_language("en")


def test_innertube_cookies_and_app_updater(tmp_path: Path) -> None:
    cookies_file = tmp_path / "cookies.txt"
    sample = [
        {"domain": ".youtube.com", "path": "/", "secure": True, "expires": 1900000000, "name": "SAPISID", "value": "abc123"},
        {"domain": ".youtube.com", "path": "/", "secure": True, "expires": 1900000000, "name": "SID", "value": "xyz789"},
    ]
    write_netscape_cookies(sample, cookies_file)
    loaded = load_cookies_txt_as_list(cookies_file)
    client = InnerTubeAuthClient.from_cookies_list(loaded, label="Tester")
    assert client.is_valid()
    assert client._sapisid_hash().startswith("SAPISIDHASH ")

    from app.innertube_client import _extract_playlists_from_payload
    pls_map: dict = {}
    _extract_playlists_from_payload(
        {
            "contents": [
                {"playlistRenderer": {"playlistId": "PL111", "title": {"simpleText": "Classic PL"}}},
                {
                    "lockupViewModel": {
                        "contentType": "LOCKUP_CONTENT_TYPE_PLAYLIST",
                        "contentId": "PL222",
                        "metadata": {"lockupMetadataViewModel": {"title": {"content": "Modern PL"}}},
                    }
                },
            ]
        },
        pls_map,
    )
    assert set(pls_map.keys()) == {"PL111", "PL222"}
    assert pls_map["PL222"].title == "Modern PL"

    body = "[lang:ru]\nПривет\n[lang:en]\nHello"
    assert extract_localized_notes(body, "ru") == "Привет"
    assert extract_localized_notes(body, "en") == "Hello"
    assert _parse_ver("v1.2.0") > _parse_ver("v1.0.0")

    from app.app_updater import check_app_updates
    from app.version import APP_VERSION

    assert _parse_ver(APP_VERSION) >= (1, 1, 0)

    class _FakeResp:
        def __init__(self, data):
            self._data = data

        def raise_for_status(self):
            return None

        def json(self):
            return self._data

    # Stable check must ignore prerelease-only list
    import requests
    orig_get = requests.get
    try:
        requests.get = lambda *_a, **_kw: _FakeResp([
            {"tag_name": "v9.9.9-beta", "prerelease": True, "draft": False, "html_url": "https://example.com", "assets": [], "body": ""}
        ])
        res = check_app_updates(channel="stable")
        assert res.update_available is False
        res2 = check_app_updates(channel="beta")
        assert res2.update_available is True
    finally:
        requests.get = orig_get

    # Self-update script generation & extracted root discovery
    from app.app_updater import _find_extracted_app_root, build_self_update_script

    ext_root = tmp_path / "ext"
    nested = ext_root / "AccessTube"
    nested.mkdir(parents=True)
    (nested / "AccessTube.exe").write_bytes(b"MZ")
    assert _find_extracted_app_root(ext_root) == nested
    script = build_self_update_script(99999, nested, tmp_path / "app", tmp_path / "app" / "AccessTube.exe", tmp_path / "tmp", relaunch=True)
    txt = script.read_text(encoding="utf-8")
    assert "/XD _internal data downloads ytdlp_ext _update_tmp" in txt
    assert 'start ""' in txt
    script.unlink(missing_ok=True)

    script_no_restart = build_self_update_script(99999, nested, tmp_path / "app", tmp_path / "app" / "AccessTube.exe", tmp_path / "tmp", relaunch=False)
    assert 'start ""' not in script_no_restart.read_text(encoding="utf-8")
    script_no_restart.unlink(missing_ok=True)

    from app.ytdlp_updater import reload_ytdlp
    ver_after, _src_after = reload_ytdlp()
    assert bool(ver_after)


def test_v130_features(tmp_path: Path, monkeypatch) -> None:
    from app.accessibility import SPEECH_CATEGORIES, Speaker, copy_text_to_clipboard
    from app.youtube_service import VideoItem

    # 1. Speech category filtering
    spoken: list[str] = []
    spk = Speaker()
    spk._speaker = type("_Out", (), {"speak": lambda _s, text, interrupt=True: spoken.append(text)})()  # type: ignore[assignment]
    cfg = ConfigManager(path=tmp_path / "cfg_v130.json")
    cfg.set("speech_categories", "player", False)
    spk.apply_config(cfg)
    assert set(SPEECH_CATEGORIES) == {"search", "player", "downloads", "actions"}
    spk.say("Paused", category="player")
    spk.say("Found 5", category="search")
    assert spoken == ["Found 5"]

    # 2. Persistent clipboard copy
    assert copy_text_to_clipboard("https://youtu.be/dQw4w9WgXcQ") is True
    from app.paths import BIN_DIR, YTDLP_EXT_DIR
    assert YTDLP_EXT_DIR == BIN_DIR / "ytdlp_ext"

    app = wx.App(False)
    try:
        clip_text = ""
        if wx.TheClipboard.Open():
            obj = wx.TextDataObject()
            if wx.TheClipboard.GetData(obj):
                clip_text = obj.GetText()
            wx.TheClipboard.Close()
        assert clip_text == "https://youtu.be/dQw4w9WgXcQ"
    finally:
        app.Destroy()

    # 3. Local Favorites persistence & toggle
    fav_file = tmp_path / "favorites.json"
    monkeypatch.setattr("app.auth_service.FAVORITES_FILE", fav_file)
    auth = AuthAndSubscriptionsService(cfg)
    v = VideoItem("vid1", "Fav Song", "https://www.youtube.com/watch?v=vid1", channel="Chan")
    assert auth.toggle_favorite(v) is True
    assert auth.is_favorite("vid1") is True
    auth2 = AuthAndSubscriptionsService(cfg)
    assert len(auth2.get_favorites()) == 1
    assert auth2.get_favorites()[0].title == "Fav Song"
    assert auth2.toggle_favorite(v) is False
    assert auth2.get_favorites() == []

    # 4. Multi-audio track extraction & original track preference
    yt = YouTubeService(cfg)
    assert yt._audio_selector("251-drc") == "251-drc/bestaudio"
    assert "original" in yt._audio_selector(None)

    seen_formats: list[str] = []
    sample_info = {
        "title": "MrBeast Test",
        "url": "https://cdn/resolved",
        "formats": [
            {"format_id": "251-0", "vcodec": "none", "acodec": "opus", "language": "ru", "format_note": "Russian - dubbed", "language_preference": -1, "abr": 130, "url": "https://cdn/ru"},
            {"format_id": "251-1", "vcodec": "none", "acodec": "opus", "language": "en", "format_note": "English - original (original)", "language_preference": 10, "abr": 128, "url": "https://cdn/en"},
        ],
    }

    def _fake_extract(_u, opts):
        seen_formats.append(str(opts.get("format") or ""))
        return sample_info

    monkeypatch.setattr(yt, "_extract_info_fast_then_full", _fake_extract)
    tracks = yt.get_audio_tracks("https://www.youtube.com/watch?v=0e3GPea1Tyg")
    assert len(tracks) == 2
    assert tracks[0]["is_original"] is True
    assert tracks[0]["language"] == "en"
    primary, _sep, _hdr, _ttl = yt.resolve_stream_urls("https://www.youtube.com/watch?v=0e3GPea1Tyg", audio_only=True, audio_format_id="251-0")
    assert primary == "https://cdn/resolved"
    assert seen_formats[-1].startswith("251-0/bestaudio")
    yt.resolve_stream_urls("https://www.youtube.com/watch?v=0e3GPea1Tyg", audio_only=True)
    assert "bestaudio[format_note*=original]" in seen_formats[-1]


def test_v140_comments_paging_and_engine_updater(tmp_path: Path, monkeypatch) -> None:
    from app.engine_updater import (
        EngineComponentUpdate,
        get_ffmpeg_version,
        get_quickjs_version,
        get_ytdlp_ejs_version,
        install_engine_update,
    )
    from app.ui.details_dialogs import CommentsDialog
    from app.youtube_service import CommentItem

    # 1. Local engine version readers
    assert bool(get_ytdlp_ejs_version())
    assert bool(get_quickjs_version())
    assert bool(get_ffmpeg_version())

    # 2. Staged replacement helper during engine install (QuickJS binary mock)
    bin_dir = tmp_path / "bin"
    ext_dir = tmp_path / "ext"
    ver_file = tmp_path / "engine_versions.json"
    monkeypatch.setattr("app.engine_updater.BIN_DIR", bin_dir)
    monkeypatch.setattr("app.engine_updater.YTDLP_EXT_DIR", ext_dir)
    monkeypatch.setattr("app.engine_updater.ENGINE_VERSIONS_FILE", ver_file)
    monkeypatch.setattr("app.engine_updater._download_file", lambda _u, dest, timeout=120: dest.write_bytes(b"FAKE_QJS"))
    upd = EngineComponentUpdate("quickjs", "QuickJS", "0.17.0", "0.18.0", True, "https://example.com/qjs.exe")
    assert install_engine_update(upd) is False
    assert (bin_dir / "qjs.exe").read_bytes() == b"FAKE_QJS"

    # 3. Comments pagination UI ("Load More")
    cfg = ConfigManager(path=tmp_path / "cfg_v140.json")
    cfg.set("speech_announcements", False)
    yt = YouTubeService(cfg)
    calls: list[str | None] = []

    def _fake_paged(_url, limit=None, continuation=None):
        calls.append(continuation)
        if continuation is None:
            return [CommentItem("Alice", "First page", "10", "1 day ago")], "TOK_PAGE_2"
        return [CommentItem("Bob", "Second page", "5", "2 days ago")], None

    monkeypatch.setattr(yt, "get_video_comments_paged", _fake_paged)
    from app.paths import BIN_DIR, YTDLP_EXT_DIR
    assert YTDLP_EXT_DIR == BIN_DIR / "ytdlp_ext"

    app = wx.App(False)
    try:
        dlg = CommentsDialog(None, yt, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "Test")
        dlg._populate([CommentItem("Alice", "First page", "10", "1 day ago")], "TOK_PAGE_2", None)
        assert dlg.load_more_btn.IsShown() is True
        dlg._on_more_done([CommentItem("Bob", "Second page", "5", "2 days ago")], None, None)
        assert len(dlg.comments) == 2
        assert dlg.load_more_btn.IsShown() is False
        dlg.Destroy()
    finally:
        app.Destroy()


def test_v150_features(tmp_path: Path, monkeypatch) -> None:
    from app.error_logger import TechnicalErrorLogger
    from app.ui.settings_dialog import SettingsDialog
    from app.youtube_service import format_numbered_prefix

    # 1. Technical error logger disabled vs enabled
    log_path = tmp_path / "error.log"
    monkeypatch.setattr("app.error_logger.ERROR_LOG_FILE", log_path)
    logger = TechnicalErrorLogger()
    cfg = ConfigManager(path=tmp_path / "cfg_v150.json")
    logger.apply_config(cfg)
    assert logger.enabled is False
    logger.log_error("Ignored", RuntimeError("should not write"))
    assert not log_path.exists()

    cfg.set("logging", "error_log_enabled", True)
    logger.apply_config(cfg)
    assert logger.enabled is True
    logger.log_error("Playback", RuntimeError("network timeout"))
    assert log_path.is_file()
    content = log_path.read_text(encoding="utf-8")
    assert "network timeout" in content and "RuntimeError" in content

    # 2. Playlist download numbering variants
    assert format_numbered_prefix("none", 1, 10) == ""
    assert format_numbered_prefix("dot", 1, 10) == "01. "
    assert format_numbered_prefix("dash", 3, 100) == "003 - "
    assert format_numbered_prefix("bracket", 5, 12) == "[05] "

    # 3. Live stream item metadata detection
    yt = YouTubeService(cfg)
    live_it = yt._entry_to_item({"id": "liv1", "title": "24/7 Live Stream", "live_status": "is_live"})
    assert live_it is not None
    assert live_it.duration_str == "LIVE"
    assert live_it.item_type == "video"

    # 4. Volume max 100% default + 120% safe boost
    p = MpvPlayer(cfg)
    try:
        assert p.set_volume(150) == 100
        assert p.change_volume(50) == 100
        cfg.set("playback", "volume_boost", True)
        p.apply_settings()
        assert p.set_volume(150) == 120
        assert p.change_volume(50) == 120
    finally:
        p.shutdown()

    from app.paths import BIN_DIR, YTDLP_EXT_DIR
    assert YTDLP_EXT_DIR == BIN_DIR / "ytdlp_ext"

    app = wx.App(False)
    try:
        dlg = SettingsDialog(None, cfg)
        assert dlg.pl_numbering_choice.GetCount() == 4
        assert dlg.pb_vol_boost_cb.GetValue() is True
        assert dlg.pb_vol_spin.GetMax() == 120
        assert dlg.error_log_cb.GetValue() is True
        assert "QuickJS:" in dlg.engines_ver_lbl.GetLabel()
        assert hasattr(dlg, "upd_status_lbl") and hasattr(dlg, "engines_status_lbl")
        dlg.Destroy()
    finally:
        app.Destroy()


def test_v160_features(tmp_path: Path, monkeypatch) -> None:
    from app.ui.details_dialogs import (
        ChaptersDialog,
        ClipDownloadDialog,
        CommentsDialog,
        RepliesDialog,
        SearchHistoryDialog,
        SleepTimerDialog,
        SubtitlesDialog,
        parse_time_str,
    )
    from app.ui.main_frame import MainFrame
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION
    from app.youtube_service import CommentItem, VideoItem

    assert APP_VERSION.startswith(("1.", "2."))

    # 1. Watch history, resume positions, search history persistence
    monkeypatch.setattr("app.auth_service.WATCH_HISTORY_FILE", tmp_path / "watch_history.json")
    monkeypatch.setattr("app.auth_service.RESUME_POSITIONS_FILE", tmp_path / "resume_positions.json")
    monkeypatch.setattr("app.auth_service.SEARCH_HISTORY_FILE", tmp_path / "search_history.json")

    cfg = ConfigManager(path=tmp_path / "cfg_v160.json")
    cfg.set("speech_announcements", False)
    auth = AuthAndSubscriptionsService(cfg)

    v1 = VideoItem(video_id="vid1", title="First Video", url="https://www.youtube.com/watch?v=vid1", channel="Chan A")
    v2 = VideoItem(video_id="vid2", title="Second Video", url="https://www.youtube.com/watch?v=vid2", channel="Chan B")
    auth.record_watch_history(v1)
    auth.record_watch_history(v2)
    auth.record_watch_history(v1)
    hist = auth.get_watch_history()
    assert [it.video_id for it in hist] == ["vid1", "vid2"]
    auth.remove_watch_history("vid1")
    assert [it.video_id for it in auth.get_watch_history()] == ["vid2"]
    auth.clear_watch_history()
    assert auth.get_watch_history() == []

    # Resume position rules (< 10s ignored, >= 10s saved, near end cleared)
    auth.set_resume_position("vid1", 5.0, 300.0)
    assert auth.get_resume_position("vid1") == 0.0
    auth.set_resume_position("vid1", 125.5, 300.0)
    assert auth.get_resume_position("vid1") == 125.5
    auth.set_resume_position("vid1", 295.0, 300.0)
    assert auth.get_resume_position("vid1") == 0.0

    # Search history (case-insensitive deduplication, newest first)
    auth.record_search_query("python wx")
    auth.record_search_query("accessible audio")
    auth.record_search_query("Python WX")
    assert auth.get_search_history() == ["Python WX", "accessible audio"]
    auth.clear_search_history()
    assert auth.get_search_history() == []

    # 2. InnerTube wrappers in auth_service (mocked client)
    class _FakeIT:
        def is_valid(self) -> bool:
            return True

        def fetch_subscriptions_feed_paged(self, start=1, limit=50):
            return ([VideoItem(video_id="sub1", title="Sub Upload", url="https://www.youtube.com/watch?v=sub1", channel="SubCh")], False)

        def fetch_history_paged(self, start=1, limit=50):
            return ([VideoItem(video_id="his1", title="Cloud History", url="https://www.youtube.com/watch?v=his1", channel="HisCh")], True)

        def rename_playlist(self, pid, new_title):
            self.renamed = (pid, new_title)

        def delete_playlist(self, pid):
            self.deleted = pid

        def create_comment(self, vid, text):
            self.commented = (vid, text)

    fake_it = _FakeIT()
    monkeypatch.setattr(auth, "_get_innertube", lambda: fake_it)
    sub_items, sub_more = auth.fetch_subscriptions_feed_paged()
    assert len(sub_items) == 1 and sub_items[0].video_id == "sub1" and sub_more is False
    his_items, his_more = auth.fetch_google_history_paged()
    assert len(his_items) == 1 and his_items[0].video_id == "his1" and his_more is True
    auth.rename_online_playlist("PL123", "Renamed List")
    assert fake_it.renamed == ("PL123", "Renamed List")
    auth.delete_online_playlist("PL123")
    assert fake_it.deleted == "PL123"
    auth.post_comment("vid1", "Great tutorial!")
    assert fake_it.commented == ("vid1", "Great tutorial!")

    # 3. YouTubeService subtitles parser & clip range options & time parser
    assert parse_time_str("90") == 90.0
    assert parse_time_str("1:30") == 90.0
    assert parse_time_str("1:02:03") == 3723.0

    yt = YouTubeService(cfg)
    sample_info = {
        "subtitles": {"en": [{"ext": "vtt", "name": "English", "url": "https://sub.test/en.vtt"}]},
        "automatic_captions": {"ru": [{"ext": "vtt", "name": "Russian (auto)", "url": "https://sub.test/ru.vtt"}]},
    }
    monkeypatch.setattr(yt, "_extract_info_fast_then_full", lambda _u, _o: sample_info)
    tracks = yt.get_subtitles_list("https://www.youtube.com/watch?v=vid1")
    assert len(tracks) == 2 and tracks[0]["is_auto"] is False and tracks[1]["is_auto"] is True

    class _FakeResp:
        def __init__(self, text: str) -> None:
            self.text = text

        def raise_for_status(self) -> None:
            return None

    vtt_body = "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nHello <c>world</c>\n\n00:00:03.000 --> 00:00:05.000\nSecond line\n"
    monkeypatch.setattr("requests.get", lambda *a, **k: _FakeResp(vtt_body))
    rows = yt.fetch_subtitle_lines("https://sub.test/en.vtt", ext="vtt")
    assert rows == [("0:01", "Hello world"), ("0:03", "Second line")]

    json3_body = json.dumps({"events": [{"tStartMs": 12000, "segs": [{"utf8": "Line &amp; one"}]}]})
    monkeypatch.setattr("requests.get", lambda *a, **k: _FakeResp(json3_body))
    rows_j3 = yt.fetch_subtitle_lines("https://sub.test/en.json3", ext="json3")
    assert rows_j3 == [("0:12", "Line & one")]

    captured_dl_opts: dict = {}

    class _DummyYDL:
        def __init__(self, opts):
            captured_dl_opts.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, _url, download=True):
            return {"title": "Clip Test"}

        def prepare_filename(self, info):
            return str(tmp_path / "clip.mp4")

    monkeypatch.setattr("yt_dlp.YoutubeDL", _DummyYDL)
    cfg.set("download", "folder", str(tmp_path / "dl"))
    yt.download_media("https://www.youtube.com/watch?v=vid1", mode="video", start_sec=10.0, end_sec=25.0)
    assert callable(captured_dl_opts.get("download_ranges"))

    # 4. Hotkeys & docs coverage (strictly no SponsorBlock)
    for k in (
        "search_history",
        "filter_list",
        "subs_feed",
        "announce_time",
        "chapters_list",
        "next_chapter",
        "prev_chapter",
        "fullscreen_toggle",
        "sleep_timer",
    ):
        assert k in DEFAULT_HOTKEYS

    docs_dir = PROJECT_ROOT / "app" / "docs"
    for lang in ("en", "ru", "tr", "az"):
        wn = (docs_dir / f"whatsnew_{lang}.html").read_text(encoding="utf-8")
        hp = (docs_dir / f"help_{lang}.html").read_text(encoding="utf-8")
        assert "1.6.0" in wn
        assert "Ctrl+Shift+T" in hp and "G" in hp
        assert "sponsorblock" not in wn.lower()
        assert "sponsorblock" not in hp.lower()

    # 5. Dialogs & MainFrame v1.6.0 behavior
    app = wx.App(False)
    try:
        sdlg = SettingsDialog(None, cfg)
        assert hasattr(sdlg, "minimize_tray_cb") and hasattr(sdlg, "pb_remember_pos_cb")
        sdlg.Destroy()

        with monkeypatch.context() as m:
            m.setattr(wx.Dialog, "EndModal", lambda self, _code: None)
            ch_dlg = ChaptersDialog(None, [{"start_time": 0.0, "title": "Intro"}, {"start_time": 42.0, "title": "Topic 2"}], "Vid")
            ch_dlg.list_ctrl.Select(1)
            ch_dlg._choose()
            assert ch_dlg.selected_start_sec == 42.0
            ch_dlg.Destroy()

            clip_dlg = ClipDownloadDialog(None, "Clip")
            clip_dlg.start_txt.SetValue("0:10")
            clip_dlg.end_txt.SetValue("1:20")
            clip_dlg._on_ok(wx.CommandEvent())
            assert clip_dlg.start_sec == 10.0 and clip_dlg.end_sec == 80.0
            clip_dlg.Destroy()

            sleep_dlg = SleepTimerDialog(None, active_remaining_sec=120)
            sleep_dlg.min_spin.SetValue(15)
            sleep_dlg._on_start(wx.CommandEvent())
            assert sleep_dlg.minutes == 15 and sleep_dlg.action == "stop"
            sleep_dlg.Destroy()

            auth.record_search_query("jazz mix")
            sh_dlg = SearchHistoryDialog(None, auth.get_search_history(), on_clear=auth.clear_search_history)
            sh_dlg.listbox.SetSelection(0)
            sh_dlg._pick()
            assert sh_dlg.selected_query == "jazz mix"
            sh_dlg.Destroy()

        monkeypatch.setattr(yt, "get_comment_replies_paged", lambda tok, limit=40: ([CommentItem("RepUser", "Reply hi", "1", "now")], None))
        rep_dlg = RepliesDialog(None, yt, "TOK_R", "Alice")
        rep_dlg._populate([CommentItem("RepUser", "Reply hi", "1", "now")], None)
        assert rep_dlg.list_ctrl.GetItemCount() == 1
        rep_dlg.Destroy()

        c_dlg = CommentsDialog(None, yt, "https://www.youtube.com/watch?v=vid1", "Vid", auth=auth)
        assert hasattr(c_dlg, "replies_btn") and hasattr(c_dlg, "add_comment_btn")
        c_dlg.Destroy()

        sub_dlg = SubtitlesDialog(None, yt, "https://www.youtube.com/watch?v=vid1", "Vid")
        sub_dlg._populate_lines([("0:01", "Hello")], None)
        assert sub_dlg.list_ctrl.GetItemCount() == 1
        sub_dlg.Destroy()

        frame = MainFrame(cfg)
        frame._raw_results = [v1, v2]
        frame._filter_query = "second"
        frame._apply_live_sort(announce=False)
        assert [it.video_id for it in frame.results] == ["vid2"]
        frame._filter_query = ""
        frame._apply_live_sort(announce=False)
        assert len(frame.results) == 2

        # Announce elapsed/remaining + fullscreen toggle guard + sleep timer tick + close to tray
        monkeypatch.setattr(frame.player, "has_media", lambda: True)
        monkeypatch.setattr(frame.player, "get_position", lambda: 65.0)
        monkeypatch.setattr(frame.player, "get_duration", lambda: 185.0)
        frame._action_announce_time()

        cfg.set("minimize_to_tray", True)
        close_evt = wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW)
        frame._on_close(close_evt)
        assert close_evt.GetVeto() is True

        frame._quit_app()
        real_close = wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW)
        frame._on_close(real_close)
        frame.Destroy()
    finally:
        app.Destroy()


def test_v161_features(tmp_path: Path, monkeypatch) -> None:
    from app.config import DEFAULT_GLOBAL_HOTKEYS
    from app.hotkeys import GLOBAL_HOTKEY_ORDER, shortcut_to_win32
    from app.ui.main_frame import MainFrame
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION
    from app.youtube_service import VideoItem

    assert int(APP_VERSION.split(".")[0]) >= 1

    # 1. Minimize to Tray hotkey + Win32 conversion + Global Hotkeys defaults
    assert DEFAULT_HOTKEYS["minimize_tray"]["shortcut"] == "Ctrl+M"
    hm = HotkeyManager(DEFAULT_HOTKEYS)
    assert hm.match("Ctrl+M") == "minimize_tray"

    for act in GLOBAL_HOTKEY_ORDER:
        assert act in DEFAULT_GLOBAL_HOTKEYS
    assert shortcut_to_win32("Ctrl+Shift+Alt+Space") == (wx.MOD_CONTROL | wx.MOD_ALT | wx.MOD_SHIFT, 0x20)
    assert shortcut_to_win32("Ctrl+Shift+Alt+Left") == (wx.MOD_CONTROL | wx.MOD_ALT | wx.MOD_SHIFT, 0x25)
    assert shortcut_to_win32("F6") == (0, 0x75)

    # 2. Check no redundant ctx.remove_rating menu entry remains in MainFrame
    mf_src = (PROJECT_ROOT / "app" / "ui" / "main_frame.py").read_text(encoding="utf-8")
    assert 'ctx.remove_rating' not in mf_src

    docs_dir = PROJECT_ROOT / "app" / "docs"
    for lang in ("en", "ru", "tr", "az"):
        assert "1.6.1" in (docs_dir / f"whatsnew_{lang}.html").read_text(encoding="utf-8")

    # 3. SettingsDialog global hotkeys toggle + MainFrame global registration + _global_download clipboard
    cfg = ConfigManager(path=tmp_path / "cfg_v161.json")
    cfg.set("speech_announcements", False)

    app = wx.App(False)
    try:
        sdlg = SettingsDialog(None, cfg)
        assert sdlg.global_hk_cb.GetValue() is False
        assert sdlg.global_hk_panel.IsShown() is False
        sdlg.global_hk_cb.SetValue(True)
        sdlg._sync_global_hk_visibility(layout=True)
        assert sdlg.global_hk_panel.IsShown() is True
        assert sdlg.global_hk_list.GetItemCount() == len(GLOBAL_HOTKEY_ORDER)
        sdlg.Destroy()

        cfg.set("global_hotkeys_enabled", True)
        frame = MainFrame(cfg)
        try:
            assert bool(frame._global_hotkey_actions)
            frame._dispatch_action("minimize_tray")
            assert frame.IsShown() is False

            # _global_download picks clipboard YouTube URL when inactive
            pasted: list[tuple[str, str]] = []
            monkeypatch.setattr(frame, "IsActive", lambda: False)
            monkeypatch.setattr(frame, "_read_clipboard_url", lambda: "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            monkeypatch.setattr(frame, "_download_pasted_url", lambda u, m: pasted.append((u, m)))
            frame._global_download("audio")
            assert pasted == [("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "audio")]

            # _global_download falls back to current playing item if no URL in clipboard
            started: list[tuple[str, str, str]] = []
            monkeypatch.setattr(frame, "_read_clipboard_url", lambda: "")
            frame._current_item = VideoItem(video_id="v1", title="Current", url="https://www.youtube.com/watch?v=v1")
            monkeypatch.setattr(
                frame.download_manager,
                "start_download",
                lambda t, u, m, **kw: started.append((t, u, m)),
            )
            frame._global_download("video")
            assert started == [("Current", "https://www.youtube.com/watch?v=v1", "video")]
        finally:
            frame._quit_app()
            real_close = wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW)
            frame._on_close(real_close)
            frame.Destroy()
    finally:
        app.Destroy()


def test_v170_features(tmp_path: Path, monkeypatch) -> None:
    from app.config import EQ_BANDS, EQ_PRESETS
    from app.player import build_audio_filter_string
    from app.ui.details_dialogs import EQ_PRESET_CODES, EqualizerDialog
    from app.ui.main_frame import MainFrame
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION
    from app.youtube_service import VideoItem

    assert APP_VERSION.startswith(("1.", "2."))

    # 1. Audio filter graph builder + live mpv filter / speed check
    assert build_audio_filter_string("flat", None, False) == ""
    sp_flt = build_audio_filter_string("speech", None, True)
    assert "equalizer=f=1000:t=q:w=1.4:g=4" in sp_flt
    assert "dynaudnorm=" in sp_flt
    cust_flt = build_audio_filter_string("custom", [5, 0, -3] + [0] * 7, False)
    assert cust_flt == "lavfi=[equalizer=f=31:t=q:w=1.4:g=5,equalizer=f=125:t=q:w=1.4:g=-3]"

    cfg = ConfigManager(path=tmp_path / "cfg_v170.json")
    cfg.set("speech_announcements", False)

    p = MpvPlayer(cfg)
    try:
        p.apply_audio_effects("speech", [0] * 10, True)
        assert p._mpv["af"]
        p.apply_audio_effects("flat", [0] * 10, False)
        assert p._mpv["af"] == []
        assert p.set_speed(1.75) == 1.75
    finally:
        p.shutdown()

    # 2. Per-video speed persistence + new subscription uploads detector
    monkeypatch.setattr("app.auth_service.VIDEO_SPEEDS_FILE", tmp_path / "video_speeds.json")
    monkeypatch.setattr("app.auth_service.SEEN_UPLOADS_FILE", tmp_path / "seen_uploads.json")

    auth = AuthAndSubscriptionsService(cfg)
    assert auth.get_video_speed("v1") is None
    auth.set_video_speed("v1", 1.5)
    assert auth.get_video_speed("v1") == 1.5
    auth.set_video_speed("v1", 1.0)
    assert auth.get_video_speed("v1") is None

    v_a = VideoItem(video_id="va", title="Old Video", url="https://www.youtube.com/watch?v=va")
    v_b = VideoItem(video_id="vb", title="New Video", url="https://www.youtube.com/watch?v=vb")
    feed_seq = [[v_a], [v_b, v_a]]
    monkeypatch.setattr(auth, "fetch_subscriptions_feed", lambda max_per_channel=3: feed_seq.pop(0))

    new1, baseline1 = auth.detect_new_subscription_uploads(manual=False)
    assert baseline1 is True and new1 == []
    new2, baseline2 = auth.detect_new_subscription_uploads(manual=False)
    assert baseline2 is False and [x.video_id for x in new2] == ["vb"]

    # 3. Docs + hotkeys
    for k in ("cycle_repeat", "toggle_shuffle", "equalizer", "check_new_uploads"):
        assert k in DEFAULT_HOTKEYS
    docs_dir = PROJECT_ROOT / "app" / "docs"
    for lang in ("en", "ru", "tr", "az"):
        assert "1.7.0" in (docs_dir / f"whatsnew_{lang}.html").read_text(encoding="utf-8")
        assert "Ctrl+Shift+E" in (docs_dir / f"help_{lang}.html").read_text(encoding="utf-8")

    # 4. EqualizerDialog, SettingsDialog & MainFrame v1.7.0 interactions
    app = wx.App(False)
    try:
        eq = EqualizerDialog(None, preset="flat", bands=[0] * 10, normalize=False)
        assert len(eq.band_spins) == len(EQ_BANDS)
        eq.preset_choice.SetSelection(EQ_PRESET_CODES.index("bass_boost"))
        eq._on_preset_changed(wx.CommandEvent())
        assert eq.bands == EQ_PRESETS["bass_boost"]
        eq.band_spins[0].SetValue(8)
        eq._on_band_changed(wx.CommandEvent())
        assert eq.preset == "custom" and eq.bands[0] == 8
        eq._on_reset(wx.CommandEvent())
        assert eq.preset == "flat" and eq.bands == [0] * 10
        eq.Destroy()

        sdlg = SettingsDialog(None, cfg)
        assert hasattr(sdlg, "notif_startup_cb") and hasattr(sdlg, "notif_popup_cb")
        assert hasattr(sdlg, "pb_remember_speed_cb") and hasattr(sdlg, "eq_preset_choice") and hasattr(sdlg, "pb_norm_audio_cb")
        sdlg.Destroy()

        frame = MainFrame(cfg)
        try:
            assert cfg.get("playback", "repeat_mode") == "off"
            frame._dispatch_action("cycle_repeat")
            assert cfg.get("playback", "repeat_mode") == "one"
            frame._dispatch_action("cycle_repeat")
            assert cfg.get("playback", "repeat_mode") == "all"
            frame._dispatch_action("cycle_repeat")
            assert cfg.get("playback", "repeat_mode") == "off"

            assert cfg.get("playback", "shuffle") is False
            frame._dispatch_action("toggle_shuffle")
            assert cfg.get("playback", "shuffle") is True
            frame._dispatch_action("toggle_shuffle")
            assert cfg.get("playback", "shuffle") is False

            # Startup notification cache -> interactive check renders new uploads
            frame._on_new_uploads_checked([v_b], False, False, None)
            assert [it.video_id for it in frame._new_uploads_cache] == ["vb"]
            frame._check_new_uploads(interactive=True)
            assert [it.video_id for it in frame.results] == ["vb"]
            assert frame._new_uploads_cache == []
        finally:
            frame._quit_app()
            real_close = wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW)
            frame._on_close(real_close)
            frame.Destroy()
    finally:
        app.Destroy()


def test_v180_features(tmp_path: Path, monkeypatch) -> None:
    from app.ui.details_dialogs import (
        BookmarksDialog,
        DownloadManager,
        DownloadTask,
        DownloadsDialog,
        GoToTimeDialog,
    )
    from app.ui.main_frame import MainFrame
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION
    from app.youtube_service import VideoItem, parse_duration_seconds

    assert APP_VERSION.startswith(("1.", "2."))

    # 1. Fast InnerTube search parser & duration helper & channel tabs (/streams, /shorts)
    assert parse_duration_seconds("12:34") == 754.0
    assert parse_duration_seconds("1:02:03") == 3723.0

    cfg = ConfigManager(path=tmp_path / "cfg_v180.json")
    cfg.set("speech_announcements", False)
    yt = YouTubeService(cfg)

    assert yt._normalize_channel_tab_url("UC1234567890123456789012", "streams") == "https://www.youtube.com/channel/UC1234567890123456789012/streams"
    assert yt._normalize_channel_tab_url("https://www.youtube.com/@Google/videos", "shorts") == "https://www.youtube.com/@Google/shorts"

    sample_search_json = {
        "contents": {
            "twoColumnSearchResultsRenderer": {
                "primaryContents": {
                    "sectionListRenderer": {
                        "contents": [
                            {
                                "itemSectionRenderer": {
                                    "contents": [
                                        {
                                            "videoRenderer": {
                                                "videoId": "vidA",
                                                "title": {"runs": [{"text": "Fast Search Video"}]},
                                                "ownerText": {"runs": [{"text": "FastChan", "navigationEndpoint": {"browseEndpoint": {"browseId": "UCFAST123", "canonicalBaseUrl": "/@fast"}}}]},
                                                "lengthText": {"simpleText": "5:10"},
                                                "publishedTimeText": {"simpleText": "2 days ago"},
                                            }
                                        },
                                        {
                                            "videoRenderer": {
                                                "videoId": "vidB",
                                                "title": {"runs": [{"text": "Second Buffered"}]},
                                                "ownerText": {"runs": [{"text": "FastChan"}]},
                                                "lengthText": {"simpleText": "1:00"},
                                                "publishedTimeText": {"simpleText": "1 week ago"},
                                            }
                                        },
                                    ]
                                }
                            },
                            {"continuationItemRenderer": {"continuationEndpoint": {"continuationCommand": {"token": "TOK_NEXT"}}}},
                        ]
                    }
                }
            }
        }
    }

    class _FakeHttpResp:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return sample_search_json

    monkeypatch.setattr(yt._http, "post", lambda *a, **k: _FakeHttpResp())
    page1, more1 = yt.search_paged("test fast", "video", start=1, limit=1)
    assert len(page1) == 1 and page1[0].video_id == "vidA" and page1[0].published == "2 days ago" and more1 is True
    # Buffered item on page 2 returns immediately without hitting HTTP again!
    page2, more2 = yt.search_paged("test fast", "video", start=2, limit=1)
    assert len(page2) == 1 and page2[0].video_id == "vidB" and more2 is True

    # 2. Preferred audio track language + subtitles download options
    cfg.set("playback", "audio_track_pref", "lang")
    cfg.set("playback", "audio_track_lang", "ru")
    assert yt._audio_selector().startswith("bestaudio[language^=ru]/")

    captured_opts: dict = {}

    class _DummyYDL:
        def __init__(self, opts):
            captured_opts.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, _url, download=True):
            return {"title": "Sub Vid"}

        def prepare_filename(self, info):
            return str(tmp_path / "subvid.mp4")

    monkeypatch.setattr("yt_dlp.YoutubeDL", _DummyYDL)
    cfg.set("download", "folder", str(tmp_path / "dl"))
    cfg.set("download", "download_subtitles", True)
    cfg.set("download", "subtitle_langs", "ru,en")
    yt.download_media("https://www.youtube.com/watch?v=vidA", mode="video")
    assert captured_opts.get("writesubtitles") is True and captured_opts.get("subtitleslangs") == ["ru", "en"]

    # 3. Bookmarks & per-video audio track persistence
    monkeypatch.setattr("app.auth_service.BOOKMARKS_FILE", tmp_path / "bookmarks.json")
    monkeypatch.setattr("app.auth_service.VIDEO_TRACKS_FILE", tmp_path / "video_tracks.json")
    auth = AuthAndSubscriptionsService(cfg)

    it_bm = VideoItem(video_id="vidA", title="Fast Search Video", url="https://www.youtube.com/watch?v=vidA", channel="FastChan")
    bm = auth.add_bookmark(it_bm, 125.0, note="Key point")
    assert bm["time_str"] == "2:05" and len(auth.get_bookmarks()) == 1
    assert auth.remove_bookmark(0) is True and auth.get_bookmarks() == []

    auth.add_bookmark(it_bm, 90.0, note="Second note")
    auth.set_video_audio_track("vidA", "251-1")
    assert auth.get_video_audio_track("vidA") == "251-1"

    # 4. DownloadManager retry_task & clear_finished
    mgr = DownloadManager(yt)
    t_err = DownloadTask(task_id="1", title="Failed", url="u1", mode="audio", status="error", error="Net")
    t_done = DownloadTask(task_id="2", title="Done", url="u2", mode="audio", status="done")
    mgr.tasks = [t_err, t_done]
    assert mgr.retry_task(t_err) is True and t_err.status == "queued"
    assert mgr.clear_finished() == 1 and len(mgr.tasks) == 1

    # 5. Hotkeys + Docs check
    for k in ("goto_time", "bookmark_add", "bookmarks_list"):
        assert k in DEFAULT_HOTKEYS
    docs_dir = PROJECT_ROOT / "app" / "docs"
    for lang in ("en", "ru", "tr", "az"):
        assert "1.8.0" in (docs_dir / f"whatsnew_{lang}.html").read_text(encoding="utf-8")
        assert "Ctrl+G" in (docs_dir / f"help_{lang}.html").read_text(encoding="utf-8")

    # 6. UI Dialogs & MainFrame wiring
    app = wx.App(False)
    try:
        with monkeypatch.context() as m:
            m.setattr(wx.Dialog, "EndModal", lambda self, _code: None)
            gd = GoToTimeDialog(None, current_sec=60.0, duration_sec=600.0)
            gd.time_txt.SetValue("2:30")
            gd._on_ok(wx.CommandEvent())
            assert gd.target_sec == 150.0
            gd.Destroy()

            bmd = BookmarksDialog(None, auth)
            assert bmd.list_ctrl.GetItemCount() == 1
            bmd.list_ctrl.Select(0)
            bmd._on_go()
            assert bmd.selected_bookmark["time_sec"] == 90.0
            bmd.Destroy()

        dd = DownloadsDialog(None, mgr, cfg)
        dd.Destroy()

        sdlg = SettingsDialog(None, cfg)
        assert hasattr(sdlg, "dl_subtitles_cb") and hasattr(sdlg, "dl_sub_langs_txt")
        assert hasattr(sdlg, "audio_lang_txt") and hasattr(sdlg, "pb_remember_track_cb")
        sdlg.Destroy()

        frame = MainFrame(cfg)
        try:
            assert hasattr(frame, "_open_selected_channel_streams")
            assert hasattr(frame, "_open_selected_channel_shorts")
            seeks: list[float] = []
            monkeypatch.setattr(frame.player, "has_media", lambda: True)
            monkeypatch.setattr(frame.player, "seek_absolute", lambda s: seeks.append(s))
            frame._current_item = it_bm
            bm_entry = {"video_id": "vidA", "title": "T", "url": it_bm.url, "channel": "", "time_sec": 75.0, "time_str": "1:15", "note": ""}
            with monkeypatch.context() as m:
                orig_bm_init = BookmarksDialog.__init__
                m.setattr(BookmarksDialog, "__init__", lambda s, p, a: (orig_bm_init(s, p, a), setattr(s, "selected_bookmark", bm_entry))[0])
                m.setattr(BookmarksDialog, "ShowModal", lambda s: wx.ID_OK)
                frame._open_bookmarks_dialog()
            assert seeks == [75.0]
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_v181_features(tmp_path: Path) -> None:
    import wx

    from app.config import ConfigManager, DEFAULT_CONFIG
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION

    assert APP_VERSION.startswith(("1.", "2."))
    assert DEFAULT_CONFIG["notifications"] == {"check_on_start": False, "show_popup": True}

    cfg = ConfigManager(path=tmp_path / "cfg_v181.json")
    assert cfg.get("notifications", "check_on_start") is False
    assert cfg.get("notifications", "show_popup") is True

    app = wx.App(False)
    try:
        frame = wx.Frame(None)
        try:
            sdlg = SettingsDialog(frame, cfg)
            try:
                assert sdlg.eq_customize_btn.IsShown() is False
                assert sdlg.notif_startup_cb.GetValue() is False
                assert sdlg.notif_popup_cb.IsShown() is False
                assert sdlg.notif_popup_cb.GetValue() is True

                sdlg.notif_startup_cb.SetValue(True)
                sdlg._sync_notif_visibility(layout=True)
                assert sdlg.notif_popup_cb.IsShown() is True

                sdlg.notif_startup_cb.SetValue(False)
                sdlg._sync_notif_visibility(layout=True)
                assert sdlg.notif_popup_cb.IsShown() is False
            finally:
                sdlg.Destroy()
        finally:
            frame.Destroy()
    finally:
        app.Destroy()


def test_v182_features(tmp_path: Path) -> None:
    import wx

    from app.config import ConfigManager, DEFAULT_CONFIG
    from app.ui.details_dialogs import EQ_PRESET_CODES
    from app.ui.main_frame import MainFrame, SEARCH_TYPE_CHOICES
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION
    from app.youtube_service import YouTubeService

    assert APP_VERSION.startswith(("1.", "2."))
    assert DEFAULT_CONFIG["playback"]["remember_position"] is False
    assert DEFAULT_CONFIG["playback"]["remember_speed"] is False
    assert DEFAULT_CONFIG["playback"]["remember_audio_track"] is False

    cfg = ConfigManager(path=tmp_path / "cfg_v182.json")
    cfg.set("speech_announcements", False)
    yt = YouTubeService(cfg)

    # 1. Channel /podcasts normalization
    pod_url = yt._normalize_channel_tab_url("UC1234567890123456789012", "podcasts")
    assert pod_url == "https://www.youtube.com/channel/UC1234567890123456789012/podcasts"
    assert yt._normalize_channel_tab_url(pod_url, "videos") == "https://www.youtube.com/channel/UC1234567890123456789012/videos"

    # 2. Shorts search renderer parser & Podcasts YTM item parser
    short_item = yt._parse_innertube_search_item(
        {
            "shortsLockupViewModel": {
                "entityId": "shorts-shelf-item-abc123XYZ",
                "onTap": {"innertubeCommand": {"reelWatchEndpoint": {"videoId": "abc123XYZ"}}},
                "overlayMetadata": {
                    "primaryText": {"content": "Quick Test Short"},
                    "secondaryText": {"content": "12K views"},
                },
            }
        },
        "shorts",
    )
    assert short_item is not None
    assert short_item.video_id == "abc123XYZ"
    assert short_item.url == "https://www.youtube.com/shorts/abc123XYZ"
    assert short_item.title == "Quick Test Short"

    pod_show = yt._parse_ytm_music_item(
        {
            "musicResponsiveListItemRenderer": {
                "flexColumns": [
                    {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Deep Tech Pod"}]}}},
                    {
                        "musicResponsiveListItemFlexColumnRenderer": {
                            "text": {
                                "runs": [
                                    {
                                        "text": "Tech Host",
                                        "navigationEndpoint": {"browseEndpoint": {"browseId": "UC1234567890123456789012"}},
                                    }
                                ]
                            }
                        }
                    },
                ],
                "navigationEndpoint": {"browseEndpoint": {"browseId": "MPSPPL_POD_123"}},
            }
        }
    )
    assert pod_show is not None
    assert pod_show.item_type == "playlist"
    assert pod_show.video_id == "PL_POD_123"
    assert pod_show.url == "https://www.youtube.com/playlist?list=PL_POD_123"
    assert pod_show.channel == "Tech Host"

    # 3. Search choices & docs coverage
    codes = [c for c, _lbl in SEARCH_TYPE_CHOICES]
    assert "shorts" in codes and "podcast" in codes
    docs_dir = PROJECT_ROOT / "app" / "docs"
    for lang in ("en", "ru", "tr", "az"):
        assert "1.8.2" in (docs_dir / f"whatsnew_{lang}.html").read_text(encoding="utf-8")

    # 4. SettingsDialog conditional EQ Configure button + defaults + MainFrame handler
    app = wx.App(False)
    try:
        frame = MainFrame(cfg)
        try:
            assert hasattr(frame, "_open_selected_channel_podcasts")
            sdlg = SettingsDialog(frame, cfg)
            try:
                assert sdlg.pb_remember_pos_cb.GetValue() is False
                assert sdlg.pb_remember_speed_cb.GetValue() is False
                assert sdlg.pb_remember_track_cb.GetValue() is False
                assert sdlg.eq_customize_btn.IsShown() is False
            finally:
                sdlg.Destroy()

            cfg.set("playback", "eq_preset", "custom")
            sdlg2 = SettingsDialog(frame, cfg)
            try:
                assert sdlg2.eq_preset_choice.GetSelection() == EQ_PRESET_CODES.index("custom")
                assert sdlg2.eq_customize_btn.IsShown() is True
                assert sdlg2.eq_customize_btn.IsEnabled() is True
            finally:
                sdlg2.Destroy()
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_v183_docs_and_account_guide() -> None:
    from app.i18n import Translator
    from app.version import APP_VERSION

    assert APP_VERSION.startswith(("1.", "2."))
    tr = Translator()
    docs_dir = PROJECT_ROOT / "app" / "docs"
    for lang in ("en", "ru", "tr", "az"):
        guide = tr._strings[lang]["account.guide_text"]
        assert "Microsoft Edge" in guide
        assert "takeout.google.com" in guide
        assert "https://console.cloud.google.com" not in guide

        hp = (docs_dir / f"help_{lang}.html").read_text(encoding="utf-8")
        wn = (docs_dir / f"whatsnew_{lang}.html").read_text(encoding="utf-8")
        assert "Microsoft Edge" in hp
        assert "cookies.txt" in hp or "Takeout" in hp
        assert "1.8.3" in wn


def test_v190_features(tmp_path: Path) -> None:
    import wx

    from app.config import ConfigManager
    from app.innertube_client import find_all_chromium_browsers
    from app.ui.account_dialog import BROWSER_CHOICES, BrowserPickerDialog
    from app.ui.details_dialogs import YTM_SEARCH_MODES, YouTubeMusicSearchDialog
    from app.ui.main_frame import MainFrame
    from app.version import APP_VERSION
    from app.youtube_service import YouTubeService

    assert APP_VERSION.startswith(("1.", "2."))
    assert BROWSER_CHOICES == ["firefox"]
    browsers = find_all_chromium_browsers()
    assert isinstance(browsers, list)

    cfg = ConfigManager(path=tmp_path / "cfg_v190.json")
    cfg.set("speech_announcements", False)
    yt = YouTubeService(cfg)

    # 1. YTM parsers: Song, Album (musicTwoRowItemRenderer), Artist, Track Radio (playlistPanelVideoRenderer)
    song = yt._parse_ytm_music_item(
        {
            "musicResponsiveListItemRenderer": {
                "flexColumns": [
                    {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Veridis Quo"}]}}},
                    {
                        "musicResponsiveListItemFlexColumnRenderer": {
                            "text": {
                                "runs": [
                                    {"text": "Daft Punk"},
                                    {"text": " • "},
                                    {"text": "5:46"},
                                ]
                            }
                        }
                    },
                ],
                "overlay": {
                    "musicItemThumbnailOverlayRenderer": {
                        "content": {
                            "musicPlayButtonRenderer": {
                                "playNavigationEndpoint": {"watchEndpoint": {"videoId": "qe8Q7mjxjig"}}
                            }
                        }
                    }
                },
            }
        }
    )
    assert song is not None and song.item_type == "video" and song.video_id == "qe8Q7mjxjig"
    assert song.duration_str == "5:46"

    album = yt._parse_ytm_music_item(
        {
            "musicTwoRowItemRenderer": {
                "title": {"runs": [{"text": "Discovery"}]},
                "subtitle": {"runs": [{"text": "Album • Daft Punk"}]},
                "navigationEndpoint": {"browseEndpoint": {"browseId": "MPREb_7ltM34kr0mH"}},
                "thumbnailOverlay": {
                    "musicItemThumbnailOverlayRenderer": {
                        "content": {
                            "musicPlayButtonRenderer": {
                                "playNavigationEndpoint": {"watchPlaylistEndpoint": {"playlistId": "OLAK5uy_test123"}}
                            }
                        }
                    }
                },
            }
        }
    )
    assert album is not None and album.item_type == "playlist"
    assert album.url == "https://www.youtube.com/playlist?list=OLAK5uy_test123"

    radio_track = yt._parse_ytm_music_item(
        {
            "playlistPanelVideoRenderer": {
                "videoId": "FGBhQbmPwH8",
                "title": {"runs": [{"text": "One More Time"}]},
                "longBylineText": {"runs": [{"text": "Daft Punk"}]},
                "lengthText": {"runs": [{"text": "5:20"}]},
            }
        }
    )
    assert radio_track is not None and radio_track.video_id == "FGBhQbmPwH8" and radio_track.duration_str == "5:20"

    assert [c for c, _k in YTM_SEARCH_MODES] == ["songs", "albums", "artists", "playlists", "podcast"]

    # 2. Docs coverage
    docs_dir = PROJECT_ROOT / "app" / "docs"
    for lang in ("en", "ru", "tr", "az"):
        wn = (docs_dir / f"whatsnew_{lang}.html").read_text(encoding="utf-8")
        hp = (docs_dir / f"help_{lang}.html").read_text(encoding="utf-8")
        assert "1.9.0" in wn
        assert "YouTube Music" in hp
        assert "Yandex" in hp or "Яндекс" in hp

    # 3. Dialogs + MainFrame YouTube Music menu
    app = wx.App(False)
    try:
        frame = MainFrame(cfg)
        try:
            mb = frame.GetMenuBar()
            titles = [mb.GetMenuLabelText(i) for i in range(mb.GetMenuCount())]
            assert any("YouTube Music" in t for t in titles)
            assert hasattr(frame, "tab_ytm") and frame.tab_ytm.search_ctrl is not None
            assert hasattr(frame, "_open_ytm_radio_for_selected")

            bp = BrowserPickerDialog(frame, [("Yandex Browser", r"C:\Yandex\browser.exe"), ("Chrome", r"C:\Chrome\chrome.exe")])
            assert bp.list_box.GetCount() == 2
            bp.Destroy()

            ydlg = YouTubeMusicSearchDialog(frame, initial_query="daft punk", initial_mode="albums")
            assert ydlg.query_txt.GetValue() == "daft punk"
            ydlg.Destroy()
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_v191_features(tmp_path: Path, monkeypatch) -> None:
    import wx

    from app.config import ConfigManager, DEFAULT_CONFIG
    from app.innertube_client import BrowserLoginError
    from app.ui.account_dialog import AccountDialog
    from app.ui.details_dialogs import AboutDialog, YtmCountriesDialog
    from app.ui.main_frame import MainFrame
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION
    from app.youtube_service import YouTubeService

    assert APP_VERSION.startswith(("1.9.", "2."))
    assert DEFAULT_CONFIG["ytm_countries"] == ["AUTO"]

    cfg = ConfigManager(path=tmp_path / "cfg_v191.json")
    cfg.set("speech_announcements", False)
    yt = YouTubeService(cfg)

    # 1. Fixed duplicate subtitle on musicTwoRowItemRenderer ("İnsaf Elə; Aydin Sani; Single")
    single = yt._parse_ytm_music_item(
        {
            "musicTwoRowItemRenderer": {
                "title": {"runs": [{"text": "İnsaf Elə"}]},
                "subtitle": {"runs": [{"text": "Single • Aydin Sani"}]},
                "navigationEndpoint": {"browseEndpoint": {"browseId": "MPREb_testSingle"}},
                "thumbnailOverlay": {
                    "musicItemThumbnailOverlayRenderer": {
                        "content": {
                            "musicPlayButtonRenderer": {
                                "playNavigationEndpoint": {"watchPlaylistEndpoint": {"playlistId": "OLAK5uy_single"}}
                            }
                        }
                    }
                },
            }
        }
    )
    assert single is not None
    assert single.channel == "Aydin Sani"
    assert single.published == "Single"
    assert single.channel != single.published

    # 2. Localized error formatting (DPAPI & closed window)
    err_dpapi = AccountDialog._format_login_error(BrowserLoginError("dpapi", "Failed to decrypt with DPAPI", browser="chrome"))
    assert "github.com/yt-dlp" not in err_dpapi and "chrome" in err_dpapi.lower()
    err_closed = AccountDialog._format_login_error(BrowserLoginError("login_closed", "Login window was closed or timed out"))
    assert "timed out" not in err_closed.lower() or "try again" in err_closed.lower()

    # 3. Docs + library list + responsibility disclaimer
    docs_dir = PROJECT_ROOT / "app" / "docs"
    for lang in ("en", "ru", "tr", "az"):
        hp = (docs_dir / f"help_{lang}.html").read_text(encoding="utf-8")
        wn = (docs_dir / f"whatsnew_{lang}.html").read_text(encoding="utf-8")
        assert "wxPython" in hp
        assert "1.9.1" in wn

    # 4. Signed-out menu hiding + Accounts single item + YtmCountriesDialog + Settings + About
    app = wx.App(False)
    try:
        frame = MainFrame(cfg)
        monkeypatch.setattr(frame.auth, "is_google_signed_in", lambda: False)
        frame._build_menubar()
        try:
            mb = frame.GetMenuBar()
            # v1.9.2+: No top-level Accounts menu; File menu has Account & Subscriptions Import
            assert mb.GetMenuCount() >= 5
            file_menu = mb.GetMenu(0)
            file_labels = [it.GetItemLabelText() for it in file_menu.GetMenuItems()]
            assert any("Account" in x or "Аккаунт" in x for x in file_labels)

            # View menu keeps Liked Videos visible but disabled & clearly labeled when signed out
            view_menu = mb.GetMenu(1)
            liked_items = [
                it for it in view_menu.GetMenuItems()
                if "Liked Videos" in it.GetItemLabelText() or "Понравившиеся" in it.GetItemLabelText()
            ]
            assert liked_items and not liked_items[0].IsEnabled()

            # YtmCountriesDialog multi-select unchecks AUTO when picking specific countries
            with monkeypatch.context() as m:
                m.setattr(wx.Dialog, "EndModal", lambda self, _code: None)
                cdlg = YtmCountriesDialog(frame, selected_codes=["AUTO"])
                cdlg.list_ctrl.CheckItem(1, True)
                cdlg.list_ctrl.CheckItem(2, True)
                cdlg._on_ok(wx.CommandEvent())
                assert cdlg.selected_codes == ["RU", "TR"]
                cdlg.Destroy()

            sdlg = SettingsDialog(frame, cfg)
            assert hasattr(sdlg, "ytm_countries_btn")
            sdlg.Destroy()

            adlg = AboutDialog(frame)
            assert "wxPython" in adlg.info_ctrl.GetValue()
            adlg.Destroy()
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_v192_features(tmp_path: Path, monkeypatch) -> None:
    import wx

    from app.config import ConfigManager
    from app.i18n import SUPPORTED_LANGUAGES
    from app.youtube_service import VideoItem
    from app.ui.account_dialog import BROWSER_CHOICES, AccountDialog
    from app.ui.details_dialogs import YTM_COUNTRY_CHOICES
    from app.ui.main_frame import MainFrame
    from app.version import APP_VERSION

    assert APP_VERSION.startswith(("1.9.", "2."))
    for lang in ("en", "ru", "tr", "az", "uk", "ar", "de", "fr", "es"):
        assert lang in SUPPORTED_LANGUAGES
    assert "hy" not in SUPPORTED_LANGUAGES

    # Official YouTube Music supported countries only, without AM
    country_codes = [c for c, _ in YTM_COUNTRY_CHOICES]
    assert len(country_codes) >= 95
    assert "AM" not in country_codes
    for expected in ("AUTO", "RU", "TR", "AZ", "DE", "FR", "ES", "UA", "US", "GB"):
        assert expected in country_codes

    assert BROWSER_CHOICES == ["firefox"]

    # Changelog coverage
    docs_dir = PROJECT_ROOT / "app" / "docs"
    for lang in ("en", "ru", "tr", "az"):
        wn = (docs_dir / f"whatsnew_{lang}.html").read_text(encoding="utf-8")
        assert "1.9.2" in wn

    cfg = ConfigManager(path=tmp_path / "cfg_v192.json")
    cfg.set("speech_announcements", False)

    app = wx.App(False)
    try:
        frame = MainFrame(cfg)
        monkeypatch.setattr(frame.auth, "is_google_signed_in", lambda: False)
        frame._build_menubar()
        try:
            mb = frame.GetMenuBar()
            titles = [mb.GetMenuLabelText(i) for i in range(mb.GetMenuCount())]
            assert not any("Accounts" in t or "Аккаунты" in t for t in titles)
            assert mb.GetMenuCount() >= 5

            # YTM menu disables Liked Music / My Library with clear "requires Google account" label, keeps Search/Home enabled
            from app.i18n import i18n
            ytm_menu = mb.GetMenu(2)
            req_tag = i18n.t("menu.requires_google")
            ytm_items = {it.GetItemLabelText(): it.IsEnabled() for it in ytm_menu.GetMenuItems() if not it.IsSeparator()}
            assert any(req_tag in lbl and not en for lbl, en in ytm_items.items())
            assert any(("Charts" in lbl or "Чарт" in lbl or "Home" in lbl or "Главная" in lbl) and en for lbl, en in ytm_items.items())

            # AccountDialog has direct Connect from Firefox button instead of Chromium DPAPI dropdown
            adlg = AccountDialog(frame, cfg, frame.auth)
            assert hasattr(adlg, "grab_browser_btn")
            assert not hasattr(adlg, "grab_browser_combo")
            adlg.Destroy()

            # Auto-playing a 1-track Single release skips entering a 1/1 playlist folder
            played_tracks: list[VideoItem] = []
            single_track = VideoItem(
                item_type="video",
                title="İnsaf Elə",
                url="https://www.youtube.com/watch?v=testSingle1",
                video_id="testSingle1",
                channel="Aydin Sani",
                duration_sec=227,
                duration_str="3:47",
            )
            monkeypatch.setattr(frame, "_fetch_source_page", lambda _src, start=1, limit=100: ([single_track], False))
            monkeypatch.setattr(frame, "_play_video_item", lambda item, audio_only=None, **_kw: played_tracks.append(item))
            monkeypatch.setattr(wx, "CallAfter", lambda fn, *a, **kw: fn(*a, **kw))
            frame._load_playlist_worker(
                "https://www.youtube.com/playlist?list=OLAK5uy_single",
                autoplay_if_single=True,
                audio_only=True,
            )
            assert len(played_tracks) == 1
            assert played_tracks[0].video_id == "testSingle1"
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_v193_features(tmp_path: Path, monkeypatch) -> None:
    import requests
    import wx

    from app.app_updater import check_app_updates
    from app.config import ConfigManager
    from app.i18n import Translator, i18n
    from app.ui.main_frame import MainFrame
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION
    from app.youtube_service import VideoItem, YouTubeService

    assert APP_VERSION.startswith(("1.9.", "2."))

    # 1. Language ordering: system -> az first -> other built-ins + Arabic
    choices = i18n.get_language_choices()
    assert choices[0][0] == "system"
    assert choices[1][0] == "az"
    assert any(c == "ar" for c, _ in choices)

    # 2. Auto-discovery of external custom *.json locales
    custom_loc_dir = tmp_path / "locales"
    custom_loc_dir.mkdir(parents=True)
    (custom_loc_dir / "en.json").write_text(json.dumps({"app.title": "YouTube Client", "settings.lang.system": "System"}), encoding="utf-8")
    (custom_loc_dir / "az.json").write_text(json.dumps({"settings.lang.az": "Azərbaycan"}), encoding="utf-8")
    (custom_loc_dir / "it.json").write_text(json.dumps({"_meta.language_name": "Italiano (Custom)", "app.title": "Ciao Tube"}), encoding="utf-8")
    tr_custom = Translator(locales_dir=custom_loc_dir)
    custom_choices = tr_custom.get_language_choices()
    assert custom_choices[0][0] == "system" and custom_choices[1][0] == "az"
    assert ("it", "Italiano (Custom)") in custom_choices
    assert tr_custom.set_language("it") == "it"
    assert tr_custom.t("app.title") == "Ciao Tube"
    assert tr_custom.t("settings.lang.system") == "System"

    # 3. GitHub API 403 rate limit fallback in check_app_updates
    class _FakeWebResp:
        def __init__(self, url: str, status_code: int = 200, text: str = "", ok: bool = True) -> None:
            self.url = url
            self.status_code = status_code
            self.text = text
            self.ok = ok

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                err = requests.HTTPError(f"{self.status_code} rate limit exceeded")
                err.response = self
                raise err

        def json(self):
            return []

    def _fake_get(url: str, *a, **kw):
        if "api.github.com" in url:
            return _FakeWebResp(url, status_code=403, ok=False)
        if url.endswith("/releases/latest"):
            return _FakeWebResp("https://github.com/neyman1993/YouTubeClient/releases/tag/v9.9.9", status_code=200, ok=True)
        if "expanded_assets" in url:
            return _FakeWebResp(url, status_code=200, text='<a href="/neyman1993/YouTubeClient/releases/download/v9.9.9/YouTubeClient-windows-x64.zip">zip</a>', ok=True)
        if "RELEASE_NOTES.md" in url:
            return _FakeWebResp(url, status_code=200, text="[lang:en]\nWeb fallback works", ok=True)
        return _FakeWebResp(url, status_code=404, ok=False)

    monkeypatch.setattr(requests, "get", _fake_get)
    upd = check_app_updates(channel="stable")
    assert upd.update_available is True
    assert upd.latest_version == "9.9.9"
    assert upd.download_url.endswith("YouTubeClient-windows-x64.zip")
    assert "Web fallback works" in upd.notes

    # 4. fixedColumns duration parsing + unwrapping YTM Singles into tracks before albums
    cfg = ConfigManager(path=tmp_path / "cfg_v193.json")
    cfg.set("speech_announcements", False)
    yt = YouTubeService(cfg)
    parsed_vl = yt._parse_ytm_music_item(
        {
            "musicResponsiveListItemRenderer": {
                "flexColumns": [
                    {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Olsun"}]}}},
                    {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Röya"}]}}},
                ],
                "fixedColumns": [
                    {"musicResponsiveListItemFixedColumnRenderer": {"text": {"runs": [{"text": "3:53"}]}}},
                ],
                "overlay": {
                    "musicItemThumbnailOverlayRenderer": {
                        "content": {
                            "musicPlayButtonRenderer": {
                                "playNavigationEndpoint": {"watchEndpoint": {"videoId": "OKAEv3GkLyY"}}
                            }
                        }
                    }
                },
            }
        }
    )
    assert parsed_vl is not None and parsed_vl.duration_str == "3:53"

    raw_single_pl = VideoItem("OLAK5uy_abc", "Single Song", "https://www.youtube.com/playlist?list=OLAK5uy_abc", channel="Artist", published="Single", item_type="playlist")
    raw_album_pl = VideoItem("OLAK5uy_alb", "Full Album", "https://www.youtube.com/playlist?list=OLAK5uy_alb", channel="Artist", published="Album", item_type="playlist")
    raw_mv = VideoItem("vidMV1", "Music Video", "https://www.youtube.com/watch?v=vidMV1", channel="Artist", item_type="video")
    monkeypatch.setattr(
        yt,
        "_fetch_ytm_browse_single",
        lambda bid, **kw: ([VideoItem("vidSingle1", "Single Song", "https://www.youtube.com/watch?v=vidSingle1", channel="Artist", duration_str="3:53", item_type="video")], False),
    )
    explore_items = yt._unwrap_ytm_explore_singles_and_prioritize_tracks([raw_single_pl, raw_album_pl, raw_mv])
    assert [x.item_type for x in explore_items] == ["video", "video", "playlist"]
    assert explore_items[0].video_id == "vidSingle1"

    # 5. Context menu never shows Delete/Rename Playlist on public YTM Explore albums, only in My Playlists
    app = wx.App(False)
    try:
        frame = MainFrame(cfg)
        monkeypatch.setattr(frame.auth, "is_google_signed_in", lambda: True)
        seen_labels: list[list[str]] = []
        monkeypatch.setattr(frame, "PopupMenu", lambda m: seen_labels.append([it.GetItemLabelText() for it in m.GetMenuItems()]))
        try:
            frame._set_results([raw_album_pl], announce=False, push_history=False, paging_source={"kind": "ytm_browse", "browse_id": "FEmusic_explore"})
            frame._on_results_context_menu(wx.ContextMenuEvent())
            assert seen_labels and not any("Delete Playlist" in x or "Удалить плейлист" in x for x in seen_labels[-1])

            own_pl = VideoItem("PL_MY_OWN_1", "My Favorites", "https://www.youtube.com/playlist?list=PL_MY_OWN_1", item_type="playlist")
            frame._set_results([own_pl], announce=False, push_history=False, paging_source={"kind": "my_playlists"})
            frame._on_results_context_menu(wx.ContextMenuEvent())
            assert any("Delete Playlist" in x or "Удалить плейлист" in x for x in seen_labels[-1])

            sdlg = SettingsDialog(frame, cfg)
            assert sdlg.lang_choice.GetString(1).startswith("Azerbaijani") or "Azərbaycan" in sdlg.lang_choice.GetString(1)
            sdlg.Destroy()
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_v194_features(tmp_path: Path, monkeypatch) -> None:
    import requests
    import wx

    from app.config import DEFAULT_CONFIG, DEFAULT_HOTKEYS, ConfigManager
    from app.hotkeys import ACTION_ORDER
    from app.innertube_client import InnerTubeAuthClient, _extract_videos_from_browse
    from app.ui.details_dialogs import CommentsDialog, PlaylistPrivacyDialog
    from app.ui.main_frame import MainFrame
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION
    from app.youtube_service import VideoItem, YouTubeService

    assert APP_VERSION.startswith(("1.9.", "2."))

    # 1. Default config & hotkeys
    assert DEFAULT_CONFIG["playback"]["sync_watch_history"] is False
    assert DEFAULT_CONFIG["download"]["embed_metadata_thumbnail"] is False
    assert DEFAULT_CONFIG["download"]["skip_downloaded"] is True
    for act in ("home_feed", "shorts_feed", "related_videos"):
        assert act in DEFAULT_HOTKEYS
        assert act in ACTION_ORDER

    # 2. InnerTube playlist privacy / description / track move + comment reply / like + watch history
    client = InnerTubeAuthClient(cookie_header="SAPISID=x; SID=y", sapisid="x", account_label="Me")
    posted: list[tuple[str, dict]] = []
    client._post = lambda ep, body: (posted.append((ep, body)) or {"playbackTracking": {"videostatsPlaybackUrl": {"baseUrl": "https://s.youtube.com/api/stats/playback?a=1"}, "videostatsWatchtimeUrl": {"baseUrl": "https://s.youtube.com/api/stats/watchtime?a=1"}}})  # type: ignore[method-assign]
    client.set_playlist_privacy("PL1", "UNLISTED")
    assert posted[-1][1]["actions"][0]["playlistPrivacy"] == "UNLISTED"
    client.set_playlist_description("PL1", "Desc")
    assert posted[-1][1]["actions"][0]["playlistDescription"] == "Desc"
    client.move_playlist_video("PL1", "SET1", target_set_video_id="SET0")
    assert posted[-1][1]["actions"][0]["action"] == "ACTION_MOVE_VIDEO_BEFORE"
    assert posted[-1][1]["actions"][0]["movedSetVideoIdPredecessor"] == "SET0"
    client.reply_to_comment("RP1", "Nice!")
    assert posted[-1] == ("comment/create_comment_reply", {"createReplyParams": "RP1", "commentText": "Nice!"})
    client.perform_comment_action("ACT1")
    assert posted[-1] == ("comment/perform_comment_action", {"actions": ["ACT1"]})

    get_calls: list[str] = []
    monkeypatch.setattr(requests, "get", lambda u, *a, **kw: get_calls.append(u) or type("R", (), {"status_code": 200})())
    client.report_watch_history("vid123")
    assert any("stats/playback" in u for u in get_calls) and any("stats/watchtime" in u for u in get_calls)

    vlist = _extract_videos_from_browse({"contents": [{"playlistVideoRenderer": {"videoId": "v1", "title": {"runs": [{"text": "T"}]}, "setVideoId": "SVID1"}}]})
    assert vlist and vlist[0].set_video_id == "SVID1"

    # 3. Shorts feed + related videos + comments sort/actions + download_archive / thumbnail embed
    cfg = ConfigManager(path=tmp_path / "cfg_v194.json")
    cfg.set("speech_announcements", False)
    yt = YouTubeService(cfg)

    class _FakeHttpResp:
        def __init__(self, text="", json_data=None, ok=True):
            self.text = text
            self._json = json_data or {}
            self.ok = ok

        def raise_for_status(self):
            return None

        def json(self):
            return self._json

    def _fake_http_get(url, *a, **kw):
        if "/shorts" in url and "oembed" not in url:
            return _FakeHttpResp(text='<script>var ytInitialData = {"sequenceContinuation": "SEQ1"};</script>')
        if "oembed" in url:
            return _FakeHttpResp(json_data={"title": "Cool Short", "author_name": "Creator"})
        return _FakeHttpResp()

    def _fake_http_post(url, *a, **kw):
        payload = kw.get("json") or {}
        if "reel_watch_sequence" in url:
            return _FakeHttpResp(json_data={
                "entries": [{"command": {"reelWatchEndpoint": {"videoId": "sh111"}}}, {"command": {"reelWatchEndpoint": {"videoId": "sh222"}}}],
                "continuationEndpoint": {"continuationCommand": {"token": "SEQ2"}},
            })
        if "youtubei/v1/next" in url:
            return _FakeHttpResp(json_data={
                "contents": {"twoColumnWatchNextResults": {"secondaryResults": {"secondaryResults": {"results": [
                    {"compactVideoRenderer": {"videoId": "rel1", "title": {"simpleText": "Related One"}}},
                ]}}}},
                "video": payload,
            })
        return _FakeHttpResp()

    monkeypatch.setattr(yt._http, "get", _fake_http_get)
    monkeypatch.setattr(yt._http, "post", _fake_http_post)
    shorts, s_more = yt.fetch_shorts_feed_paged(start=1, limit=2)
    assert len(shorts) == 2 and shorts[0].video_id == "sh111" and shorts[0].title == "Cool Short" and s_more is True

    # Test related extraction via videoRenderer fallback
    monkeypatch.setattr(
        yt._http,
        "post",
        lambda url, *a, **kw: _FakeHttpResp(json_data={
            "contents": {"twoColumnWatchNextResults": {"secondaryResults": {"results": [
                {"videoRenderer": {"videoId": "rel1", "title": {"simpleText": "Related 1"}}}
            ]}}}
        }),
    )
    rel_items, _ = yt.fetch_related_videos_paged("dQw4w9WgXcQ", start=1, limit=10)
    assert len(rel_items) == 1 and rel_items[0].video_id == "rel1"

    # Download opts verification: skip_downloaded (download_archive) + embed_metadata_thumbnail
    dl_opts_seen: dict = {}

    class _DummyYDL194:
        def __init__(self, opts):
            dl_opts_seen.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, u, download=True):
            return {"title": "Song", "requested_downloads": [{"filepath": str(tmp_path / "Song.mp3")}]}

        def prepare_filename(self, info):
            return str(tmp_path / "Song.mp3")

    monkeypatch.setattr("yt_dlp.YoutubeDL", _DummyYDL194)
    cfg.set("download", "folder", str(tmp_path / "dl194"))
    cfg.set("download", "embed_metadata_thumbnail", True)
    cfg.set("download", "skip_downloaded", True)
    yt.download_media("https://www.youtube.com/watch?v=dQw4w9WgXcQ", mode="audio")
    assert "download_archive" in dl_opts_seen
    assert dl_opts_seen.get("writethumbnail") is True
    pp_keys = [pp["key"] for pp in dl_opts_seen.get("postprocessors") or []]
    assert "FFmpegMetadata" in pp_keys and "EmbedThumbnail" in pp_keys

    # 4. UI: Feeds submenu, SettingsDialog checkboxes, CommentsDialog sort & action buttons, PlaylistPrivacyDialog
    app = wx.App(False)
    try:
        frame = MainFrame(cfg)
        try:
            mb = frame.GetMenuBar()
            view_menu = mb.GetMenu(1)
            view_top_labels = [it.GetItemLabelText() for it in view_menu.GetMenuItems() if not it.IsSeparator()]
            assert any("Feeds" in x or "Рекомендации и ленты" in x for x in view_top_labels)

            sdlg = SettingsDialog(frame, cfg)
            assert sdlg.pb_sync_history_cb.GetValue() is False
            assert sdlg.dl_embed_meta_cb.GetValue() is True  # matches cfg set above
            assert sdlg.dl_skip_downloaded_cb.GetValue() is True
            sdlg.Destroy()

            with monkeypatch.context() as m:
                m.setattr(frame.yt, "get_video_comments_paged", lambda *a, **kw: ([], None))
                m.setattr(frame.auth, "is_google_signed_in", lambda: True)
                cdlg = CommentsDialog(frame, frame.yt, "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "Test", auth=frame.auth)
                assert cdlg.sort_choice.GetCount() == 2
                assert cdlg.reply_comment_btn.IsShown() is True
                assert cdlg.like_comment_btn.IsShown() is True
                cdlg.Destroy()

            pdlg = PlaylistPrivacyDialog(frame, "My List", initial_privacy="UNLISTED")
            assert pdlg.get_values()[0] == "UNLISTED"
            pdlg.Destroy()
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_v195_features(tmp_path: Path, monkeypatch) -> None:
    """Verify v1.9.5 features: License Agreement gate, About summary/license button, View menu & Shorts context cleanup."""
    import wx

    from app.config import DEFAULT_CONFIG, ConfigManager
    from app.i18n import _
    from app.ui.details_dialogs import AboutDialog, LicenseDialog, ensure_license_accepted
    from app.ui.main_frame import MainFrame
    from app.version import APP_VERSION
    from app.youtube_service import VideoItem

    assert APP_VERSION.startswith(("1.9.", "2."))
    assert DEFAULT_CONFIG["license_accepted"] is False

    cfg = ConfigManager(tmp_path / "cfg_v195.json")
    cfg.set("ui_language", "en")

    app = wx.App(False)
    try:
        # 1. License gate: Disagree returns False and keeps license_accepted=False; Agree persists True
        monkeypatch.setattr(LicenseDialog, "ShowModal", lambda self: wx.ID_CANCEL)
        assert ensure_license_accepted(cfg) is False
        assert bool(cfg.get("license_accepted")) is False

        monkeypatch.setattr(LicenseDialog, "ShowModal", lambda self: wx.ID_OK)
        assert ensure_license_accepted(cfg) is True
        assert bool(cfg.get("license_accepted")) is True
        # Already accepted: skips showing modal
        monkeypatch.setattr(LicenseDialog, "ShowModal", lambda self: (_ for _ in ()).throw(AssertionError("Should not show modal again")))
        assert ensure_license_accepted(cfg) is True

        frame = MainFrame(cfg)
        try:
            # 2. View menu no longer has Show Video Area; Help menu has License Agreement...
            mb = frame.GetMenuBar()
            view_labels = [it.GetItemLabelText() for it in mb.GetMenu(1).GetMenuItems() if not it.IsSeparator()]
            assert not any("Video Area" in lbl or "Область видео" in lbl for lbl in view_labels)
            help_labels = [it.GetItemLabelText() for it in mb.GetMenu(mb.GetMenuCount() - 1).GetMenuItems() if not it.IsSeparator()]
            assert any("License" in lbl or "Лиценз" in lbl for lbl in help_labels)

            # 3. AboutDialog includes program summary and License Agreement button text
            adlg = AboutDialog(frame)
            try:
                assert _("about.summary") in adlg.info_ctrl.GetValue()
                btn_labels = [c.GetLabel() for c in adlg.GetChildren()[0].GetChildren() if isinstance(c, wx.Button)]
                assert _("about.license_btn") in btn_labels
            finally:
                adlg.Destroy()

            # 4. Shorts context menu hides YTM Radio and disables Rate submenu + inner items when signed out
            short_item = VideoItem(
                title="Short Test",
                url="https://www.youtube.com/shorts/abc12345678",
                video_id="abc12345678",
                channel="TestChannel",
                duration_str="Shorts",
            )
            frame._set_results([short_item], announce=False, push_history=False)

            monkeypatch.setattr(frame.auth, "is_google_signed_in", lambda: False)
            captured_labels: list[tuple[str, bool, list[tuple[str, bool]]]] = []

            def _fake_popup(menu: wx.Menu) -> bool:
                for it in menu.GetMenuItems():
                    if it.IsSeparator():
                        continue
                    sub_items: list[tuple[str, bool]] = []
                    sub = it.GetSubMenu()
                    if sub is not None:
                        sub_items = [
                            (sit.GetItemLabelText(), bool(sit.IsEnabled()))
                            for sit in sub.GetMenuItems()
                            if not sit.IsSeparator()
                        ]
                    captured_labels.append((it.GetItemLabelText(), bool(it.IsEnabled()), sub_items))
                return True

            monkeypatch.setattr(frame, "PopupMenu", _fake_popup)
            frame._on_results_context_menu(wx.ContextMenuEvent())

            assert captured_labels
            assert not any(_("ctx.ytm_radio") in lbl for lbl, _en, _sub in captured_labels)
            rate_entries = [(lbl, en, sub) for lbl, en, sub in captured_labels if _("ctx.group_rating") in lbl]
            assert len(rate_entries) == 1
            rate_lbl, rate_enabled, rate_sub_items = rate_entries[0]
            assert _("menu.requires_google") in rate_lbl
            assert rate_enabled is False
            assert rate_sub_items and all(not sub_en and _("menu.requires_google") in sub_lbl for sub_lbl, sub_en in rate_sub_items)
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_v196_features(tmp_path: Path, monkeypatch) -> None:
    """Verify v1.9.6 features: AccessTube rebrand, YouTube/YTM/View menubar split, live feed, dynamic headers, YTM context menu, clean rating labels, engine update prompt."""
    import json as _json
    import wx

    from app.config import DEFAULT_CONFIG, DEFAULT_HOTKEYS, ConfigManager
    from app.hotkeys import ACTION_ORDER
    from app.i18n import _, i18n
    from app.ui.main_frame import MainFrame
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION
    from app.youtube_service import VideoItem, YouTubeService

    assert APP_VERSION.startswith(("1.9.", "2."))
    assert DEFAULT_CONFIG["engine"]["check_engines_on_start"] is True
    assert DEFAULT_CONFIG["engine"]["auto_update_engines_on_start"] is False
    assert "live_feed" in DEFAULT_HOTKEYS
    assert "live_feed" in ACTION_ORDER

    i18n.set_language("ru")
    assert i18n.t("app.title") == "AccessTube"
    assert "Google" not in i18n.t("ctx.like")
    assert "Google" not in i18n.t("ctx.dislike")
    i18n.set_language("en")
    assert i18n.t("app.title") == "AccessTube"
    assert "Google" not in i18n.t("ctx.like")
    assert "Google" not in i18n.t("ctx.dislike")

    cfg = ConfigManager(tmp_path / "cfg_v196.json")
    cfg.set("ui_language", "en")

    # 1. fetch_live_feed_paged extracts live videos from youtube.com/live ytInitialData
    yt = YouTubeService(cfg)
    sample_init = {
        "contents": [
            {"videoRenderer": {"videoId": "live1234567", "title": {"runs": [{"text": "24/7 News Live"}]}, "ownerText": {"runs": [{"text": "NewsCH"}]}}},
        ]
    }
    html = f"<html><script>var ytInitialData = {_json.dumps(sample_init)};</script></html>"
    monkeypatch.setattr(yt._http, "get", lambda *a, **kw: type("R", (), {"text": html, "raise_for_status": lambda s: None})())
    live_items, live_more = yt.fetch_live_feed_paged(start=1, limit=50)
    assert len(live_items) == 1
    assert live_items[0].video_id == "live1234567"
    assert live_items[0].duration_str == "LIVE"
    assert live_more is False

    app = wx.App(False)
    try:
        frame = MainFrame(cfg)
        try:
            assert "AccessTube v" in frame.GetTitle()
            mb = frame.GetMenuBar()
            assert mb.GetMenuCount() == 6
            titles = [mb.GetMenuLabelText(i) for i in range(mb.GetMenuCount())]
            assert "YouTube" in titles[1]
            assert "YouTube Music" in titles[2]

            yt_menu_labels = [it.GetItemLabelText() for it in mb.GetMenu(1).GetMenuItems() if not it.IsSeparator()]
            assert any("Favorites" in lbl for lbl in yt_menu_labels)
            feeds_sub = next(it.GetSubMenu() for it in mb.GetMenu(1).GetMenuItems() if it.GetSubMenu() is not None)
            feeds_labels = [it.GetItemLabelText() for it in feeds_sub.GetMenuItems()]
            assert any("Live Streams" in lbl for lbl in feeds_labels)

            ytm_labels = [it.GetItemLabelText() for it in mb.GetMenu(2).GetMenuItems() if not it.IsSeparator()]
            assert not any("Radio" in lbl or "Радио" in lbl for lbl in ytm_labels)

            view_labels = [it.GetItemLabelText() for it in mb.GetMenu(3).GetMenuItems() if not it.IsSeparator()]
            assert any("Sort" in lbl for lbl in view_labels)
            assert any("Filter" in lbl for lbl in view_labels)
            assert not any("Select All" in lbl or "Отметить" in lbl for lbl in view_labels)

            # 2. Dynamic results_lbl headings
            sample_item = VideoItem(title="Track One", url="https://www.youtube.com/watch?v=vid12345678", video_id="vid12345678", channel="Artist", duration_str="3:30")
            frame._set_results([sample_item], announce=False, push_history=False, paging_source={"kind": "search", "query": "rock", "search_type": "video"})
            assert "YouTube Search: rock" in frame.results_lbl.GetLabel()

            frame._set_results([sample_item], announce=False, push_history=False, paging_source={"kind": "ytm_search", "query": "jazz", "mode": "songs"})
            assert "YouTube Music Search: jazz" in frame.results_lbl.GetLabel()

            frame._set_results([sample_item], announce=False, push_history=False, paging_source={"kind": "live_feed"})
            assert "Live Streams" in frame.results_lbl.GetLabel()

            # 3. Context menu in YTM vs regular YouTube search + clean Like/Dislike when signed in
            monkeypatch.setattr(frame.auth, "is_google_signed_in", lambda: True)
            captured: list[tuple[str, list[str]]] = []

            def _capture_popup(menu: wx.Menu) -> bool:
                for it in menu.GetMenuItems():
                    if it.IsSeparator():
                        continue
                    sub = it.GetSubMenu()
                    sub_lbls = [sit.GetItemLabelText() for sit in sub.GetMenuItems() if not sit.IsSeparator()] if sub else []
                    captured.append((it.GetItemLabelText(), sub_lbls))
                return True

            monkeypatch.setattr(frame, "PopupMenu", _capture_popup)

            # YTM songs context: hides Play Video / Select Audio Track / Comments / Subtitles / Download Video
            frame._set_results([sample_item], announce=False, push_history=False, paging_source={"kind": "ytm_search", "query": "jazz", "mode": "songs"})
            frame._on_results_context_menu(wx.ContextMenuEvent())
            flat_ytm = [lbl for lbl, _ in captured] + [s for _, subs in captured for s in subs]
            assert _("ctx.play") in flat_ytm
            assert _("ctx.play_audio") not in flat_ytm
            assert _("ctx.view_description") in flat_ytm
            assert _("ctx.ytm_radio") in flat_ytm
            assert _("ctx.play_video") not in flat_ytm
            assert _("ctx.select_audio_track") not in flat_ytm
            assert _("ctx.view_comments") not in flat_ytm
            assert _("ctx.view_subtitles") not in flat_ytm
            assert not any("Download Video" in x for x in flat_ytm)
            assert _("ctx.like") in flat_ytm and _("ctx.dislike") in flat_ytm
            assert all("Google" not in x for x in flat_ytm if "Like" in x or "Dislike" in x)

            # Regular YouTube search: keeps Play Video, Audio Track, Comments, Subtitles, Download Video
            captured.clear()
            frame._set_results([sample_item], announce=False, push_history=False, paging_source={"kind": "search", "query": "jazz", "search_type": "video"})
            frame._on_results_context_menu(wx.ContextMenuEvent())
            flat_yt = [lbl for lbl, _ in captured] + [s for _, subs in captured for s in subs]
            assert _("ctx.play_video") in flat_yt
            assert _("ctx.select_audio_track") in flat_yt
            assert _("ctx.view_comments") in flat_yt
            assert _("ctx.view_subtitles") in flat_yt
            assert any("Download Video" in x for x in flat_yt)

            # 4. SettingsDialog exposes check_engines_on_start (True) & auto_update_engines_on_start (False)
            sdlg = SettingsDialog(frame, cfg)
            try:
                assert sdlg.engines_check_cb.GetValue() is True
                assert sdlg.engines_auto_cb.GetValue() is False
            finally:
                sdlg.Destroy()
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_v200_features(tmp_path: Path, monkeypatch) -> None:
    """Verify v2.0.0 AccessTube features: dual tabs, split Favorites/History, Lyrics, Moods, Search Filters, Channel Search, penultimate auto-load, and mpv HTTP headers."""
    import json as _json
    import wx

    from app.config import DEFAULT_CONFIG, ConfigManager
    from app.i18n import _
    from app.player import MpvPlayer
    from app.ui.details_dialogs import LyricsDialog, OpenUrlDialog, SearchFiltersDialog, YtmMoodsDialog
    from app.ui.main_frame import MainFrame
    from app.ui.settings_dialog import SettingsDialog
    from app.version import APP_VERSION
    from app.youtube_service import VideoItem, YouTubeService

    assert tuple(int(x) for x in APP_VERSION.split(".")) >= (2, 0, 0)
    assert DEFAULT_CONFIG["playback"]["ytm_autoplay_radio"] is True

    cfg = ConfigManager(tmp_path / "cfg_v200.json")
    cfg.set("ui_language", "en")
    monkeypatch.setattr("app.auth_service.FAVORITES_FILE", tmp_path / "favs_v200.json")
    monkeypatch.setattr("app.auth_service.WATCH_HISTORY_FILE", tmp_path / "hist_v200.json")
    yt = YouTubeService(cfg)

    # 1. Search Filters protobuf generation & YTM Lyrics / Moods / Channel Search parsing
    sp_default = yt.build_yt_search_sp("video", {})
    sp_filtered = yt.build_yt_search_sp("video", {"sort_by": "views", "upload_date": "week", "duration": "medium"})
    assert sp_default == "EgIQAQ=="
    assert sp_filtered != sp_default

    # Mock channel search
    ch_json = {"contents": {"twoColumnBrowseResultsRenderer": {"tabs": [{"tabRenderer": {"content": {"sectionListRenderer": {"contents": [{"itemSectionRenderer": {"contents": [{"videoRenderer": {"videoId": "chvid123456", "title": {"runs": [{"text": "Channel Mars Hit"}]}}}]}}]}}}}]}}}
    monkeypatch.setattr(yt._http, "post", lambda *a, **kw: type("R", (), {"ok": True, "json": lambda s: ch_json, "raise_for_status": lambda s: None})())
    ch_items, ch_more = yt.search_channel_paged("UCuAXFkgsw1L7xaCfnd5JJOw", "mars", start=1, limit=20)
    assert len(ch_items) == 1 and ch_items[0].video_id == "chvid123456"
    assert ch_more is False

    # Mock YTM Lyrics & Moods
    def _fake_post_ytm(ep, payload, auth_client=None, params=None, gl=None):
        if ep == "next":
            return {"contents": {"singleColumnMusicWatchNextResultsRenderer": {"tabbedRenderer": {"watchNextTabbedResultsRenderer": {"tabs": [{"tabRenderer": {"endpoint": {"browseEndpoint": {"browseId": "MPLYt_test"}}}}]}}}}}
        if ep == "browse" and payload.get("browseId") == "MPLYt_test":
            return {"contents": {"sectionListRenderer": {"contents": [{"musicDescriptionShelfRenderer": {"description": {"runs": [{"text": "Line 1\nLine 2"}]}, "footer": {"runs": [{"text": "Source: LyricTest"}]}}}]}}}
        if ep == "browse" and payload.get("browseId") == "FEmusic_moods_and_genres":
            return {"contents": {"b": [{"musicNavigationButtonRenderer": {"buttonText": {"runs": [{"text": "Focus"}]}, "clickCommand": {"browseEndpoint": {"browseId": "FEmusic_moods_and_genres_category", "params": "P_FOCUS"}}}}]}}
        return {}

    monkeypatch.setattr(yt, "_post_ytm", _fake_post_ytm)
    l_txt, l_foot = yt.fetch_ytm_lyrics("dQw4w9WgXcQ")
    assert "Line 1" in l_txt and "LyricTest" in l_foot
    moods = yt.fetch_ytm_moods_categories()
    assert moods == [("Focus", "FEmusic_moods_and_genres_category", "P_FOCUS")]

    app = wx.App(False)
    try:
        frame = MainFrame(cfg)
        try:
            # 2. Dual independent tabs + YouTube Music Alt menu without Search dialog item
            assert frame.notebook.GetPageCount() == 2
            assert frame._active_tab is frame.tab_yt
            mb = frame.GetMenuBar()
            ytm_labels = [it.GetItemLabelText() for it in mb.GetMenu(2).GetMenuItems() if not it.IsSeparator()]
            assert not any("Search in YouTube Music" in x or "Поиск в YouTube Music" in x for x in ytm_labels)
            assert any("Moods" in x for x in ytm_labels)
            assert any("Favorite Music" in x for x in ytm_labels)
            assert any("Listening History" in x for x in ytm_labels)

            # Separate Favorites & History by tab
            yt_v = VideoItem(video_id="yt_11111111", title="YT Clip", url="https://www.youtube.com/watch?v=yt_11111111")
            ytm_v = VideoItem(video_id="ytm_2222222", title="YTM Song", url="https://www.youtube.com/watch?v=ytm_2222222")
            frame.auth.toggle_favorite(yt_v, tab="yt")
            frame.auth.toggle_favorite(ytm_v, tab="ytm")
            assert [x.video_id for x in frame.auth.get_favorites(tab="yt")] == ["yt_11111111"]
            assert [x.video_id for x in frame.auth.get_favorites(tab="ytm")] == ["ytm_2222222"]

            frame._set_results([yt_v], announce=False, push_history=False, paging_source={"kind": "search", "query": "yt", "search_type": "video"}, tab=frame.tab_yt)
            frame._switch_to_tab(frame.tab_ytm)
            frame._set_results([ytm_v], announce=False, push_history=False, paging_source={"kind": "ytm_search", "query": "song", "mode": "songs"}, tab=frame.tab_ytm)
            assert [x.video_id for x in frame.tab_yt.results] == ["yt_11111111"]
            assert [x.video_id for x in frame.tab_ytm.results] == ["ytm_2222222"]

            # 3. Auto-load next page on penultimate track for ANY paged list
            load_calls: list[tuple[str, bool]] = []
            monkeypatch.setattr(frame, "_on_load_more", lambda tab=None, autoplay_new=False, quiet=False: load_calls.append(((tab or frame._active_tab).tab_key, autoplay_new)))
            three_songs = [VideoItem(video_id=f"s{i}", title=f"S{i}", url=f"https://www.youtube.com/watch?v=s{i}") for i in range(3)]
            frame._set_results(three_songs, announce=False, push_history=False, has_more=True, paging_source={"kind": "ytm_search", "query": "pop", "mode": "songs"}, tab=frame.tab_ytm)
            frame._maybe_auto_load_next_page(frame.tab_ytm, three_songs[1])  # index 1 == len(3) - 2 (penultimate!)
            assert load_calls == [("ytm", False)]

            # 4. Player forwards Cookie and custom HTTP headers into mpv http-header-fields
            fake_mpv_props: dict[str, object] = {}

            class _FakeMpv:
                def __setitem__(self, k, v):
                    fake_mpv_props[k] = v

                def play(self, url):
                    fake_mpv_props["played"] = url

            fake_player = MpvPlayer.__new__(MpvPlayer)
            fake_player._lock = __import__("threading").RLock()
            fake_player._mpv = _FakeMpv()
            fake_player.on_state_change = None
            fake_player.play_stream(
                "https://cdn.example/video.mp4",
                headers={"User-Agent": "UA", "Referer": "https://www.tiktok.com/", "Cookie": "tt_chain_token=abc"},
                audio_only=False,
            )
            assert fake_mpv_props["http-header-fields"] == ["Cookie: tt_chain_token=abc"]

            # 5. Dialogs & Settings
            with OpenUrlDialog(frame) as odlg:
                assert odlg.url_ctrl is not None
            with SearchFiltersDialog(frame, {"sort_by": "views", "upload_date": "week", "duration": "medium"}) as fdlg:
                assert fdlg.get_filters() == {"sort_by": "views", "upload_date": "week", "duration": "medium"}
            with SettingsDialog(frame, cfg) as sdlg:
                assert sdlg.pb_ytm_autoplay_cb.GetValue() is True
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_v201_relative_dates_notebook_arrows_and_tr_about(tmp_path: Path, monkeypatch) -> None:
    import wx

    from app.config import ConfigManager
    from app.i18n import i18n, localize_relative_time
    from app.ui.main_frame import MainFrame
    from app.youtube_service import VideoItem

    prev_lang = i18n.language_setting
    try:
        expectations = {
            "ru": ("4 месяца назад", "1 год назад", "5 лет назад", "Трансляция 2 дня назад", "Премьера 3 часа назад"),
            "uk": ("4 місяці тому", "1 рік тому", "5 років тому", "Трансляція 2 дні тому", "Прем'єра 3 години тому"),
            "tr": ("4 ay önce", "1 yıl önce", "5 yıl önce", "Yayın: 2 gün önce", "İlk gösterim: 3 saat önce"),
            "az": ("4 ay əvvəl", "1 il əvvəl", "5 il əvvəl", "Yayım: 2 gün əvvəl", "Premyera: 3 saat əvvəl"),
            "de": ("vor 4 Monaten", "vor 1 Jahr", "vor 5 Jahren", "Gestreamt vor 2 Tagen", "Premiere vor 3 Stunden"),
            "fr": ("il y a 4 mois", "il y a 1 an", "il y a 5 ans", "Diffusé il y a 2 jours", "Première il y a 3 heures"),
            "es": ("hace 4 meses", "hace 1 año", "hace 5 años", "Emitido hace 2 días", "Estrenado hace 3 horas"),
            "ar": ("قبل 4 أشهر", "قبل سنة", "قبل 5 سنوات", "بُثّ قبل يومين", "عُرض أولاً قبل 3 ساعات"),
            "en": ("4 months ago", "1 year ago", "5 years ago", "Streamed 2 days ago", "Premiered 3 hours ago"),
        }
        for lang_code, (ex_4m, ex_1y, ex_5y, ex_st, ex_pr) in expectations.items():
            i18n.set_language(lang_code)
            assert localize_relative_time("4 months ago") == ex_4m
            assert localize_relative_time("1 year ago") == ex_1y
            assert localize_relative_time("5 years ago") == ex_5y
            assert localize_relative_time("Streamed 2 days ago") == ex_st
            assert localize_relative_time("Premiered 3 hours ago") == ex_pr
            assert localize_relative_time("LIVE") == "LIVE"
            assert localize_relative_time("15.03.2024") == "15.03.2024"

        # Turkish About & Help wording
        i18n.set_language("tr")
        assert "klavyeyle kolayca kullanılabilen" in i18n.t("about.summary")
        assert "klavye gezinmesi" not in i18n.t("about.summary")
        docs_tr = (Path(__file__).resolve().parent.parent / "app" / "docs" / "help_tr.html").read_text(encoding="utf-8")
        assert "klavyeyle kolayca kullanılabilen, NVDA ve JAWS ekran okuyucularla tam uyumlu YouTube ve YouTube Music oynatıcısı ve indiricisi." in docs_tr

        cfg = ConfigManager(tmp_path / "cfg_v201.json")
        cfg.set(True, "legal", "accepted")
        app = wx.App(False)
        try:
            frame = MainFrame(cfg)
            try:
                it1 = VideoItem(
                    video_id="dQw4w9WgXcQ",
                    title="Track 1",
                    url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    channel="Buray",
                    duration_str="3:19",
                    published="4 months ago",
                )
                it2 = VideoItem(
                    video_id="jNQXAC9IVRw",
                    title="Track 2",
                    url="https://www.youtube.com/watch?v=jNQXAC9IVRw",
                    channel="Other",
                    duration_str="2:00",
                    published="Streamed 2 days ago",
                )
                frame._set_results([it1], announce=False, push_history=False, has_more=True)
                assert frame.results_list.GetItemText(0, 3) == "4 ay önce"
                frame._append_results([it2], has_more=False, next_start=3)
                assert frame.results_list.GetItemText(1, 3) == "Yayın: 2 gün önce"
                frame._set_sort_mode("title")
                assert frame.results_list.GetItemText(0, 3) == "4 ay önce"
                assert it1.published == "4 months ago"

                # Left/Right on notebook tab strip must skip instead of invoking seek hotkeys
                dispatched: list[str] = []
                monkeypatch.setattr(frame, "_dispatch_action", lambda act: dispatched.append(act))
                ev_left = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
                ev_left.SetKeyCode(wx.WXK_LEFT)
                monkeypatch.setattr(frame, "FindFocus", lambda: frame.notebook)
                frame._on_char_hook(ev_left)
                assert ev_left.GetSkipped() is True
                assert dispatched == []

                ev_right = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
                ev_right.SetKeyCode(wx.WXK_RIGHT)
                frame._on_char_hook(ev_right)
                assert ev_right.GetSkipped() is True
                assert dispatched == []

                # Outside notebook tab strip, Left/Right still dispatches seek actions
                ev_seek = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
                ev_seek.SetKeyCode(wx.WXK_RIGHT)
                monkeypatch.setattr(frame, "FindFocus", lambda: frame.results_list)
                frame._on_char_hook(ev_seek)
                assert dispatched == ["seek_forward"]
            finally:
                frame._quit_app()
                frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
                frame.Destroy()
        finally:
            app.Destroy()
    finally:
        i18n.set_language(prev_lang)


def test_v202_engine_updates_queue_description_and_ytm_menu(tmp_path: Path, monkeypatch) -> None:
    import sys
    import wx

    from app import paths as app_paths
    from app.config import ConfigManager
    from app.engine_updater import check_ffmpeg_update, get_ytdlp_ejs_version
    from app.i18n import _, i18n
    from app.ui.details_dialogs import DescriptionDialog
    from app.ui.main_frame import MainFrame
    from app.youtube_service import VideoDetails, VideoItem

    # 1. External yt_dlp_ejs overrides sys.path even when yt_dlp itself is not in ytdlp_ext
    ext_dir = tmp_path / "ytdlp_ext"
    ejs_dir = ext_dir / "yt_dlp_ejs"
    ejs_dir.mkdir(parents=True)
    (ejs_dir / "__init__.py").write_text("", encoding="utf-8")
    (ejs_dir / "_version.py").write_text("version = '0.9.9'\n", encoding="utf-8")

    monkeypatch.setattr(app_paths, "YTDLP_EXT_DIR", ext_dir)
    monkeypatch.setattr(app_paths, "BIN_DIR", tmp_path / "bin")
    monkeypatch.setattr(app_paths, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(app_paths, "USER_LOCALES_DIR", tmp_path / "locales")
    monkeypatch.setattr(app_paths, "DEFAULT_DOWNLOADS_DIR", tmp_path / "downloads")
    monkeypatch.setattr("app.engine_updater.YTDLP_EXT_DIR", ext_dir)
    monkeypatch.setattr("app.engine_updater.BIN_DIR", tmp_path / "bin")

    orig_path = list(sys.path)
    try:
        app_paths.setup_portable_environment()
        assert sys.path[0] == str(ext_dir)
        assert get_ytdlp_ejs_version() == "0.9.9"
    finally:
        sys.path[:] = orig_path

    # 2. FFmpeg checker uses GyanD/codexffmpeg GitHub release reliably
    monkeypatch.setattr("app.engine_updater.get_ffmpeg_version", lambda: "9.0.2")
    monkeypatch.setattr(
        "app.engine_updater._get_engine_release",
        lambda *_a, **_kw: {
            "tag_name": "9.1",
            "assets": [
                {"name": "ffmpeg-9.1-essentials_build.zip", "browser_download_url": "https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip"}
            ],
        },
    )
    ff_upd = check_ffmpeg_update()
    assert ff_upd.update_available is True
    assert ff_upd.latest_version == "9.1"
    assert "github.com/GyanD/codexffmpeg" in ff_upd.download_url

    prev_lang = i18n.language_setting
    try:
        i18n.set_language("ru")
        cfg = ConfigManager(tmp_path / "cfg_v202.json")
        cfg.set(True, "legal", "accepted")
        cfg.set(False, "engine", "check_app_updates_on_start")
        cfg.set(False, "engine", "check_engines_on_start")
        app = wx.App(False)
        try:
            frame = MainFrame(cfg)
            try:
                # 3. Localized Views / Likes / Chapters in DescriptionDialog
                class _FakeYt:
                    def get_video_details(self, _u):
                        return VideoDetails(
                            video_id="dQw4w9WgXcQ",
                            title="Test",
                            channel="Chan",
                            channel_url="https://www.youtube.com/@test",
                            duration_str="3:00",
                            upload_date="08.12.2026",
                            webpage_url="https://youtu.be/dQw4w9WgXcQ",
                            view_count=11343,
                            like_count=240,
                            description="Desc body",
                            chapters=[{"start_time": 0, "title": "Intro"}],
                        )

                monkeypatch.setattr("app.accessibility.speaker.say", lambda *_a, **_kw: None)
                monkeypatch.setattr("app.ui.details_dialogs.threading.Thread", lambda *_a, **_kw: type("_Noop", (), {"start": lambda self: None})())
                ddlg = DescriptionDialog(frame, _FakeYt(), "https://youtu.be/dQw4w9WgXcQ", "Test")
                orig_ca = wx.CallAfter
                posted: list[tuple] = []
                wx.CallAfter = lambda fn, *a: posted.append((fn, a))  # type: ignore[method-assign]
                try:
                    ddlg._load_worker()
                finally:
                    wx.CallAfter = orig_ca  # type: ignore[method-assign]
                for fn, a in posted:
                    fn(*a)
                txt = ddlg.text_ctrl.GetValue()
                ddlg.Destroy()
                assert "Просмотры:" in txt and "Лайки:" in txt and "--- Главы ---" in txt
                assert "Views:" not in txt and "Likes:" not in txt

                # 4. YTM context menu omits "Play Audio Only" and shows plain "Play"
                ytm_item = VideoItem(
                    video_id="ytm_abc1234",
                    title="Track",
                    url="https://www.youtube.com/watch?v=ytm_abc1234",
                    channel="Artist",
                    duration_str="3:10",
                )
                frame._set_results([ytm_item], announce=False, push_history=False, paging_source={"kind": "ytm_search", "query": "pop"}, tab=frame.tab_ytm)
                frame._switch_to_tab(frame.tab_ytm)
                frame.tab_ytm.results_list.Select(0)

                popped_labels: list[str] = []

                def _fake_popup(menu):
                    popped_labels.extend(it.GetItemLabelText() for it in menu.GetMenuItems() if not it.IsSeparator())
                    return False

                monkeypatch.setattr(frame, "PopupMenu", _fake_popup)
                frame._on_results_context_menu(wx.ContextMenuEvent(wx.wxEVT_CONTEXT_MENU), tab=frame.tab_ytm)
                assert _("ctx.play") in popped_labels
                assert _("ctx.play_audio") not in popped_labels
                assert _("ctx.play_video") not in popped_labels

                # 5. Serialized startup prompt queue executes one step at a time and offers restart ONLY when need_restart=True
                monkeypatch.setattr(frame, "IsShownOnScreen", lambda: True)
                events: list[str] = []
                pending_done: list[object] = []

                def step1(done):
                    events.append("step1_start")
                    pending_done.append(done)

                def step2(done):
                    events.append("step2_start")
                    done()

                frame._enqueue_startup_step(step1)
                frame._enqueue_startup_step(step2)
                assert events == ["step1_start"]
                orig_ca2 = wx.CallAfter
                wx.CallAfter = lambda fn, *a: fn(*a)  # type: ignore[method-assign]
                try:
                    pending_done[0]()
                finally:
                    wx.CallAfter = orig_ca2  # type: ignore[method-assign]
                assert events == ["step1_start", "step2_start"]

                prompts_seen: list[tuple[str, int]] = []
                monkeypatch.setattr(wx, "MessageBox", lambda msg, cap, style, *_a: (prompts_seen.append((msg, style)), wx.NO)[1])
                frame._on_companion_engines_finished(["FFmpeg 9.1"], [], need_restart=False, notify_ui=True)
                assert len(prompts_seen) == 1
                assert (prompts_seen[0][1] & wx.YES_NO) == 0

                prompts_seen.clear()
                frame._on_companion_engines_finished(["libmpv 2026.12.08"], [], need_restart=True, notify_ui=True)
                assert len(prompts_seen) == 1
                assert (prompts_seen[0][1] & wx.YES_NO) == wx.YES_NO
            finally:
                frame._quit_app()
                frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
                frame.Destroy()
        finally:
            app.Destroy()
    finally:
        i18n.set_language(prev_lang)


def test_tray_ctrl_m_toggle_and_portable_firefox_dir(tmp_path: Path, monkeypatch) -> None:
    import types
    import wx

    from app.config import ConfigManager
    from app.innertube_client import import_cookies_from_installed_browser, resolve_firefox_profile_path
    from app.ui.main_frame import MainFrame

    # 1. Portable Firefox folder resolution
    ff_root = tmp_path / "FirefoxPortable"
    ff_prof = ff_root / "Data" / "profile"
    ff_prof.mkdir(parents=True)
    (ff_prof / "cookies.sqlite").write_bytes(b"SQLite format 3\0")
    assert resolve_firefox_profile_path(ff_root) == str(ff_prof)
    assert resolve_firefox_profile_path(ff_root / "Data") == str(ff_prof)
    assert resolve_firefox_profile_path(ff_prof) == str(ff_prof)
    assert resolve_firefox_profile_path(tmp_path / "empty") is None

    # import_cookies_from_installed_browser forwards resolved portable path to yt_dlp.cookies
    seen_calls: list[tuple[str, str | None]] = []

    def _fake_extract(browser_name, profile=None, **_kw):
        seen_calls.append((browser_name, profile))
        return [types.SimpleNamespace(domain=".youtube.com", path="/", secure=True, expires=0, name="SAPISID", value="x_y")]

    monkeypatch.setattr("yt_dlp.cookies.extract_cookies_from_browser", _fake_extract)
    monkeypatch.setattr("app.innertube_client.InnerTubeAuthClient.fetch_account_name", lambda self: "Tester")
    monkeypatch.setattr("app.innertube_client.InnerTubeAuthClient.save_session", lambda self, **_kw: None)
    lbl = import_cookies_from_installed_browser("firefox", profile=str(ff_root / "Data"))
    assert lbl == "Tester"
    assert seen_calls == [("firefox", str(ff_prof))]

    # 2. Tray Ctrl+M hide / restore toggle via RegisterHotKey
    cfg = ConfigManager(tmp_path / "cfg_tray.json")
    cfg.set(True, "legal", "accepted")
    cfg.set(False, "engine", "check_app_updates_on_start")
    cfg.set(False, "engine", "check_engines_on_start")
    app = wx.App(False)
    try:
        frame = MainFrame(cfg)
        try:
            reg_calls: list[tuple[int, int, int]] = []
            unreg_calls: list[int] = []
            monkeypatch.setattr(frame, "RegisterHotKey", lambda hk_id, mods, vk: (reg_calls.append((hk_id, mods, vk)), True)[1])
            monkeypatch.setattr(frame, "UnregisterHotKey", lambda hk_id: (unreg_calls.append(hk_id), True)[1])

            frame.Show(True)
            assert frame.IsShown() is True
            frame._dispatch_action("minimize_tray")
            assert frame.IsShown() is False
            assert len(reg_calls) == 1 and reg_calls[0][0] == frame._tray_restore_hotkey_id
            assert frame._tray_restore_hotkey_active is True

            ev = wx.KeyEvent(wx.wxEVT_HOTKEY)
            ev.SetId(frame._tray_restore_hotkey_id)
            frame._on_global_media_hotkey(ev)
            assert frame.IsShown() is True
            assert frame._tray_restore_hotkey_active is False
            assert frame._tray_restore_hotkey_id in unreg_calls

            # 3. AccountDialog prompts for portable Firefox Data folder when browser_not_found
            from app.ui.account_dialog import AccountDialog

            adlg = AccountDialog(frame, cfg, frame.auth)
            try:
                class _FakeDirDialog:
                    def __init__(self, *_a, **_kw):
                        pass

                    def __enter__(self):
                        return self

                    def __exit__(self, *_a):
                        return False

                    def ShowModal(self):
                        return wx.ID_OK

                    def GetPath(self):
                        return str(ff_root / "Data")

                grabbed: list[tuple[str | None, bool]] = []
                monkeypatch.setattr(wx, "DirDialog", _FakeDirDialog)
                monkeypatch.setattr(adlg, "_start_grab_browser", lambda profile=None, allow_prompt=True: grabbed.append((profile, allow_prompt)))
                adlg._prompt_portable_firefox_dir()
                assert cfg.get("account", "firefox_profile_dir") == str(ff_root / "Data")
                assert grabbed == [(str(ff_prof), False)]

                # If standard Firefox profile exists without active session, Yes prompts portable Data folder
                from app.innertube_client import BrowserLoginError

                grabbed.clear()
                monkeypatch.setattr(wx, "MessageBox", lambda *_a, **_kw: wx.YES)
                adlg._handle_firefox_missing_or_empty("no_session", BrowserLoginError("no_session", "No active session", browser="firefox"))
                assert grabbed == [(str(ff_prof), False)]
            finally:
                adlg.Destroy()
        finally:
            frame._quit_app()
            frame._on_close(wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW))
            frame.Destroy()
    finally:
        app.Destroy()


def test_signed_in_comments_ignores_youchat_token(tmp_path: Path) -> None:
    from app.config import ConfigManager
    from app.youtube_service import YouTubeService

    cfg = ConfigManager(tmp_path / "cfg_cmt.json")
    yt = YouTubeService(cfg)

    seen_continuations: list[str] = []

    class _FakeAuth:
        def is_valid(self) -> bool:
            return True

        def _post(self, ep: str, payload: dict):
            if "videoId" in payload:
                return {
                    "engagementPanels": [
                        {
                            "engagementPanelSectionListRenderer": {
                                "panelIdentifier": "engagement-panel-structured-description",
                                "header": {"token": "kta-PAyouchat-FAKE-FIRST"},
                            }
                        },
                        {
                            "engagementPanelSectionListRenderer": {
                                "panelIdentifier": "engagement-panel-comments-section",
                                "header": {
                                    "commentsHeaderRenderer": {
                                        "sortMenu": {
                                            "sortFilterSubMenuRenderer": {
                                                "subMenuItems": [
                                                    {"title": "Top", "selected": True, "serviceEndpoint": {"continuationCommand": {"token": "TOK_TOP_COMMENTS"}}},
                                                    {"title": "Newest", "selected": False, "serviceEndpoint": {"continuationCommand": {"token": "TOK_NEW_COMMENTS"}}},
                                                ]
                                            }
                                        }
                                    }
                                },
                            }
                        },
                    ]
                }
            tok = payload.get("continuation", "")
            seen_continuations.append(tok)
            if tok in ("TOK_TOP_COMMENTS", "TOK_NEW_COMMENTS"):
                return {
                    "frameworkUpdates": {
                        "entityBatchUpdate": {
                            "mutations": [
                                {
                                    "entityKey": "c1",
                                    "payload": {
                                        "commentEntityPayload": {
                                            "properties": {"commentId": "c1", "content": {"content": f"Comment via {tok}"}, "publishedTime": "1 day ago"},
                                            "author": {"displayName": "@Tester"},
                                            "toolbar": {"likeCountNotliked": "5"},
                                        }
                                    },
                                }
                            ]
                        }
                    }
                }
            return {}

    ac = _FakeAuth()
    top_items, _ = yt.get_video_comments_paged("https://www.youtube.com/watch?v=dQw4w9WgXcQ", limit=10, sort_mode="top", auth_client=ac)
    new_items, _ = yt.get_video_comments_paged("https://www.youtube.com/watch?v=dQw4w9WgXcQ", limit=10, sort_mode="newest", auth_client=ac)
    assert seen_continuations == ["TOK_TOP_COMMENTS", "TOK_NEW_COMMENTS"]
    assert len(top_items) == 1 and "TOK_TOP_COMMENTS" in top_items[0].text
    assert len(new_items) == 1 and "TOK_NEW_COMMENTS" in new_items[0].text






