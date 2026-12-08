from __future__ import annotations

import os
import queue
import re
import threading
import uuid
import webbrowser
from dataclasses import dataclass, field
from typing import Callable

import wx

from app.accessibility import copy_text_to_clipboard, speaker
from app.app_updater import AppUpdateResult
from app.config import ConfigManager
from app.error_logger import error_logger
from app.i18n import _, i18n
from app.paths import resolve_download_folder
from app.theme import apply_theme
from app.youtube_service import (
    CommentItem,
    VideoDetails,
    VideoItem,
    YouTubeService,
    extract_video_id,
    format_duration,
    format_numbered_prefix,
)


_TIME_UNIT_MAP = {
    "ru": {
        "year": "г. назад",
        "years": "лет назад",
        "month": "мес. назад",
        "months": "мес. назад",
        "week": "нед. назад",
        "weeks": "нед. назад",
        "day": "дн. назад",
        "days": "дн. назад",
        "hour": "ч. назад",
        "hours": "ч. назад",
        "minute": "мин. назад",
        "minutes": "мин. назад",
        "second": "сек. назад",
        "seconds": "сек. назад",
        "edited": "изменено",
    },
    "tr": {
        "year": "yıl önce",
        "years": "yıl önce",
        "month": "ay önce",
        "months": "ay önce",
        "week": "hafta önce",
        "weeks": "hafta önce",
        "day": "gün önce",
        "days": "gün önce",
        "hour": "saat önce",
        "hours": "saat önce",
        "minute": "dakika önce",
        "minutes": "dakika önce",
        "second": "saniye önce",
        "seconds": "saniye önce",
        "edited": "düzenlendi",
    },
    "az": {
        "year": "il əvvəl",
        "years": "il əvvəl",
        "month": "ay əvvəl",
        "months": "ay əvvəl",
        "week": "həftə əvvəl",
        "weeks": "həftə əvvəl",
        "day": "gün əvvəl",
        "days": "gün əvvəl",
        "hour": "saat əvvəl",
        "hours": "saat əvvəl",
        "minute": "dəqiqə əvvəl",
        "minutes": "dəqiqə əvvəl",
        "second": "saniyə əvvəl",
        "seconds": "saniyə əvvəl",
        "edited": "redaktə edilib",
    },
}


def localize_comment_time(raw: str) -> str:
    if not raw:
        return ""
    lang = i18n.active_language
    table = _TIME_UNIT_MAP.get(lang)
    if not table:
        return raw
    txt = raw.strip()
    m = re.match(r"^(\d+)\s+(years?|months?|weeks?|days?|hours?|minutes?|seconds?)\s+ago(.*)$", txt, re.IGNORECASE)
    if m:
        num = m.group(1)
        unit = m.group(2).lower()
        rest = m.group(3)
        unit_txt = table.get(unit, unit)
        if "(edited)" in rest.lower():
            rest = f" ({table['edited']})"
        return f"{num} {unit_txt}{rest}"
    if "(edited)" in txt.lower():
        return re.sub(r"\(edited\)", f"({table['edited']})", txt, flags=re.IGNORECASE)
    return txt


class DescriptionDialog(wx.Dialog):
    """Accessible dialog displaying full video metadata & description."""

    def __init__(self, parent: wx.Window, yt: YouTubeService, url: str, title: str) -> None:
        super().__init__(
            parent,
            title=_("details.desc_title", title=title),
            size=(660, 480),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.yt = yt
        self.url = url

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        self.text_ctrl = wx.TextCtrl(
            panel,
            value=_("details.loading_desc"),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
        )
        self.text_ctrl.SetName(_("details.desc_title", title=title))
        vbox.Add(self.text_ctrl, 1, wx.ALL | wx.EXPAND, 10)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        copy_btn = wx.Button(panel, label=_("details.copy_all"))
        close_btn = wx.Button(panel, wx.ID_CLOSE, label=_("details.close"))
        btn_row.Add(copy_btn, 0, wx.RIGHT, 8)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(close_btn, 0)
        vbox.Add(btn_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        copy_btn.Bind(wx.EVT_BUTTON, self._on_copy)
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        self.text_ctrl.SetFocus()

        threading.Thread(target=self._load_worker, daemon=True).start()

    def _load_worker(self) -> None:
        try:
            details: VideoDetails = self.yt.get_video_details(self.url)
            lines = [
                details.title,
                f"{_('main.col.channel')}: {details.channel}",
                f"{_('main.col.duration')}: {details.duration_str} | {_('main.col.published')}: {details.upload_date}",
                f"URL: {details.webpage_url}",
            ]
            if details.view_count is not None:
                lines.append(f"Views: {details.view_count:,}" + (f" | Likes: {details.like_count:,}" if details.like_count is not None else ""))
            lines.append("")
            lines.append(details.description or "-")
            if details.chapters:
                lines.append("")
                lines.append("--- Chapters ---")
                for ch in details.chapters:
                    start = int(float(ch.get("start_time") or 0))
                    m, s = divmod(start, 60)
                    h, m = divmod(m, 60)
                    ts = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
                    lines.append(f"[{ts}] {ch.get('title', '')}")
            body = "\r\n".join(lines)
            wx.CallAfter(self._apply_text, body)
        except Exception as exc:
            wx.CallAfter(self._apply_text, _("main.status.error", error=str(exc)))

    def _apply_text(self, body: str) -> None:
        if not self:
            return
        self.text_ctrl.SetValue(body)
        self.text_ctrl.SetInsertionPoint(0)
        speaker.say(_("details.desc_title", title=""))

    def _on_copy(self, _event: wx.CommandEvent) -> None:
        if copy_text_to_clipboard(self.text_ctrl.GetValue()):
            speaker.say(_("msg.copied"))


class RepliesDialog(wx.Dialog):
    """Accessible dialog showing replies inside a comment thread."""

    def __init__(
        self,
        parent: wx.Window,
        yt: YouTubeService,
        reply_token: str,
        author: str,
        auth=None,
        parent_comment: CommentItem | None = None,
    ) -> None:
        super().__init__(
            parent,
            title=_("details.replies_title", author=author),
            size=(660, 450),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.yt = yt
        self.reply_token = reply_token
        self.auth = auth
        self.parent_comment = parent_comment
        self.replies: list[CommentItem] = []

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        self.status_lbl = wx.StaticText(panel, label=_("details.loading_comments"))
        vbox.Add(self.status_lbl, 0, wx.ALL, 8)

        self.list_ctrl = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, _("details.col.author"), width=150)
        self.list_ctrl.InsertColumn(1, _("details.col.comment"), width=280)
        self.list_ctrl.InsertColumn(2, _("details.col.time"), width=110)
        self.list_ctrl.InsertColumn(3, _("details.col.likes"), width=60)
        vbox.Add(self.list_ctrl, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)

        self.detail_txt = wx.TextCtrl(panel, value="", size=(-1, 100), style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2)
        vbox.Add(self.detail_txt, 0, wx.ALL | wx.EXPAND, 10)

        signed_in = bool(auth and auth.is_google_signed_in())
        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.reply_btn = wx.Button(panel, label=_("details.reply_comment"))
        self.like_btn = wx.Button(panel, label=_("details.like_comment"))
        self.reply_btn.Show(signed_in)
        self.like_btn.Show(signed_in)
        self.reply_btn.Enable(bool(signed_in and parent_comment and parent_comment.reply_params))
        self.like_btn.Enable(False)
        copy_btn = wx.Button(panel, label=_("details.copy_all"))
        close_btn = wx.Button(panel, wx.ID_CLOSE, label=_("details.close"))
        btn_row.Add(self.reply_btn, 0, wx.RIGHT, 8)
        btn_row.Add(self.like_btn, 0, wx.RIGHT, 8)
        btn_row.Add(copy_btn, 0, wx.RIGHT, 8)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(close_btn, 0)
        vbox.Add(btn_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_sel)
        self.reply_btn.Bind(wx.EVT_BUTTON, self._on_reply)
        self.like_btn.Bind(wx.EVT_BUTTON, self._on_like)
        copy_btn.Bind(wx.EVT_BUTTON, self._on_copy)
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        self.list_ctrl.SetFocus()

        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self) -> None:
        try:
            ac = self.auth._get_innertube() if (self.auth and self.auth.is_google_signed_in()) else None
            items, _next = self.yt.get_comment_replies_paged(self.reply_token, limit=40, auth_client=ac)
            wx.CallAfter(self._populate, items, None)
        except Exception as exc:
            wx.CallAfter(self._populate, [], str(exc))

    def _populate(self, items: list[CommentItem], err: str | None) -> None:
        if not self:
            return
        if err:
            self.status_lbl.SetLabel(_("main.status.error", error=err))
            return
        self.replies = items
        self.list_ctrl.DeleteAllItems()
        self.status_lbl.SetLabel(_("main.status.found", count=len(items)))
        for idx, c in enumerate(items):
            row = self.list_ctrl.InsertItem(idx, c.author)
            self.list_ctrl.SetItem(row, 1, " ".join(c.text.split())[:120])
            self.list_ctrl.SetItem(row, 2, localize_comment_time(c.time_text))
            self.list_ctrl.SetItem(row, 3, c.likes)
        if items:
            self.list_ctrl.Select(0)
            self.list_ctrl.Focus(0)
            self._show(0)

    def _show(self, idx: int) -> None:
        if 0 <= idx < len(self.replies):
            c = self.replies[idx]
            header = _("details.comment_header", author=c.author, likes=c.likes, time=localize_comment_time(c.time_text))
            self.detail_txt.SetValue(f"{header}\r\n\r\n{c.text}")
            if self.auth and self.auth.is_google_signed_in():
                can_like = bool(c.like_action or c.unlike_action)
                self.like_btn.Enable(can_like)
                self.like_btn.SetLabel(_("details.unlike_comment") if c.is_liked else _("details.like_comment"))
                rp = c.reply_params or (self.parent_comment.reply_params if self.parent_comment else "")
                self.reply_btn.Enable(bool(rp))

    def _on_sel(self, e: wx.ListEvent) -> None:
        self._show(e.GetIndex())

    def _on_reply(self, _e: wx.CommandEvent) -> None:
        if not self.auth or not self.auth.is_google_signed_in():
            return
        idx = self.list_ctrl.GetFirstSelected()
        rp = ""
        if 0 <= idx < len(self.replies) and self.replies[idx].reply_params:
            rp = self.replies[idx].reply_params
        elif self.parent_comment and self.parent_comment.reply_params:
            rp = self.parent_comment.reply_params
        if not rp:
            return
        with wx.TextEntryDialog(self, _("details.reply_prompt"), _("details.reply_comment")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            txt = dlg.GetValue().strip()
            if not txt:
                return
        self.reply_btn.Enable(False)

        def _worker() -> None:
            try:
                self.auth.reply_to_comment(rp, txt)
                wx.CallAfter(self._on_replied, txt, None)
            except Exception as exc:
                wx.CallAfter(self._on_replied, txt, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_replied(self, txt: str, err: str | None) -> None:
        if not self:
            return
        self.reply_btn.Enable(True)
        if err:
            wx.MessageBox(_("main.status.error", error=err), _("details.reply_comment"), wx.OK | wx.ICON_ERROR, self)
            return
        author = self.auth.get_google_account_label() or "You"
        c = CommentItem(author=author, text=txt, likes="0", time_text="just now")
        self.replies.append(c)
        row = self.list_ctrl.InsertItem(len(self.replies) - 1, c.author)
        self.list_ctrl.SetItem(row, 1, " ".join(txt.split())[:120])
        self.list_ctrl.SetItem(row, 2, c.time_text)
        self.list_ctrl.SetItem(row, 3, "0")
        self.list_ctrl.Select(row)
        self._show(row)
        speaker.say(_("details.reply_posted"), category="actions")

    def _on_like(self, _e: wx.CommandEvent) -> None:
        idx = self.list_ctrl.GetFirstSelected()
        if not (0 <= idx < len(self.replies)) or not self.auth or not self.auth.is_google_signed_in():
            return
        c = self.replies[idx]
        tok = c.unlike_action if c.is_liked else c.like_action
        if not tok:
            return
        self.like_btn.Enable(False)
        target_liked = not c.is_liked

        def _worker() -> None:
            try:
                self.auth.perform_comment_action(tok)
                wx.CallAfter(self._on_like_done, idx, target_liked, None)
            except Exception as exc:
                wx.CallAfter(self._on_like_done, idx, target_liked, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_like_done(self, idx: int, target_liked: bool, err: str | None) -> None:
        if not self:
            return
        self.like_btn.Enable(True)
        if err:
            wx.MessageBox(_("main.status.error", error=err), _("details.like_comment"), wx.OK | wx.ICON_ERROR, self)
            return
        if 0 <= idx < len(self.replies):
            self.replies[idx].is_liked = target_liked
            self._show(idx)
            speaker.say(_("details.comment_liked" if target_liked else "details.comment_unliked"), category="actions")

    def _on_copy(self, _e: wx.CommandEvent) -> None:
        lines = [
            f"{_('details.comment_header', author=c.author, likes=c.likes, time=localize_comment_time(c.time_text))}\r\n{c.text}\r\n"
            for c in self.replies
        ]
        if copy_text_to_clipboard("\r\n".join(lines)):
            speaker.say(_("msg.copied"))


class CommentsDialog(wx.Dialog):
    """Accessible dialog displaying video comments with sorting, replies, likes, posting, & Load More."""

    def __init__(self, parent: wx.Window, yt: YouTubeService, url: str, title: str, auth=None) -> None:
        super().__init__(
            parent,
            title=_("details.comments_title", title=title),
            size=(760, 580),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.yt = yt
        self.url = url
        self.auth = auth
        self.comments: list[CommentItem] = []
        self._sort_mode: str = "top"
        self._load_seq: int = 0

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        top_row = wx.BoxSizer(wx.HORIZONTAL)
        self.status_lbl = wx.StaticText(panel, label=_("details.loading_comments"))
        top_row.Add(self.status_lbl, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        top_row.Add(wx.StaticText(panel, label=_("details.sort_label")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.sort_choice = wx.Choice(panel, choices=[_("details.sort_top"), _("details.sort_newest")])
        self.sort_choice.SetSelection(0)
        top_row.Add(self.sort_choice, 0)
        vbox.Add(top_row, 0, wx.ALL | wx.EXPAND, 8)

        self.list_ctrl = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, _("details.col.author"), width=150)
        self.list_ctrl.InsertColumn(1, _("details.col.comment"), width=350)
        self.list_ctrl.InsertColumn(2, _("details.col.time"), width=110)
        self.list_ctrl.InsertColumn(3, _("details.col.likes"), width=70)
        vbox.Add(self.list_ctrl, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)

        self.load_more_btn = wx.Button(panel, label=_("main.load_more", count=int(yt.config.get("comments_limit", default=40) or 40)))
        self.load_more_btn.Disable()
        self.load_more_btn.Hide()
        vbox.Add(self.load_more_btn, 0, wx.LEFT | wx.RIGHT | wx.TOP | wx.EXPAND, 10)

        self.detail_txt = wx.TextCtrl(
            panel,
            value="",
            size=(-1, 130),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
        )
        vbox.Add(self.detail_txt, 0, wx.ALL | wx.EXPAND, 10)

        signed_in = bool(auth and auth.is_google_signed_in())
        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.replies_btn = wx.Button(panel, label=_("details.view_replies"))
        self.replies_btn.Enable(False)
        self.reply_comment_btn = wx.Button(panel, label=_("details.reply_comment"))
        self.reply_comment_btn.Show(signed_in)
        self.reply_comment_btn.Enable(False)
        self.like_comment_btn = wx.Button(panel, label=_("details.like_comment"))
        self.like_comment_btn.Show(signed_in)
        self.like_comment_btn.Enable(False)
        self.dislike_comment_btn = wx.Button(panel, label=_("details.dislike_comment"))
        self.dislike_comment_btn.Show(signed_in)
        self.dislike_comment_btn.Enable(False)
        self.add_comment_btn = wx.Button(panel, label=_("details.add_comment"))
        self.add_comment_btn.Show(signed_in)
        copy_btn = wx.Button(panel, label=_("details.copy_all"))
        close_btn = wx.Button(panel, wx.ID_CLOSE, label=_("details.close"))
        btn_row.Add(self.replies_btn, 0, wx.RIGHT, 6)
        btn_row.Add(self.reply_comment_btn, 0, wx.RIGHT, 6)
        btn_row.Add(self.like_comment_btn, 0, wx.RIGHT, 6)
        btn_row.Add(self.dislike_comment_btn, 0, wx.RIGHT, 6)
        btn_row.Add(self.add_comment_btn, 0, wx.RIGHT, 6)
        btn_row.Add(copy_btn, 0, wx.RIGHT, 6)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(close_btn, 0)
        vbox.Add(btn_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        self._panel = panel
        self._next_continuation: str | None = None
        self._loading_more = False

        self.sort_choice.Bind(wx.EVT_CHOICE, self._on_sort_changed)
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_select)
        self.load_more_btn.Bind(wx.EVT_BUTTON, self._on_load_more)
        self.replies_btn.Bind(wx.EVT_BUTTON, self._on_view_replies)
        self.reply_comment_btn.Bind(wx.EVT_BUTTON, self._on_reply_comment)
        self.like_comment_btn.Bind(wx.EVT_BUTTON, lambda _e: self._on_rate_comment(is_like=True))
        self.dislike_comment_btn.Bind(wx.EVT_BUTTON, lambda _e: self._on_rate_comment(is_like=False))
        self.add_comment_btn.Bind(wx.EVT_BUTTON, self._on_add_comment)
        copy_btn.Bind(wx.EVT_BUTTON, self._on_copy)
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        self.list_ctrl.SetFocus()

        self._start_reload()

    def _auth_client(self):
        try:
            if self.auth and self.auth.is_google_signed_in():
                return self.auth._get_innertube()
        except Exception:
            pass
        return None

    def _start_reload(self) -> None:
        self._load_seq += 1
        seq = self._load_seq
        sort_mode = self._sort_mode
        self._next_continuation = None
        self._loading_more = False
        self.status_lbl.SetLabel(_("details.loading_comments"))
        self.list_ctrl.DeleteAllItems()
        self.comments = []
        self.detail_txt.SetValue("")
        self._update_load_more_state()

        def _worker() -> None:
            try:
                items, next_tok = self.yt.get_video_comments_paged(
                    self.url,
                    continuation=None,
                    sort_mode=sort_mode,
                    auth_client=self._auth_client(),
                )
                wx.CallAfter(self._populate_if_seq, seq, items, next_tok, None)
            except Exception as exc:
                wx.CallAfter(self._populate_if_seq, seq, [], None, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _populate_if_seq(self, seq: int, items: list[CommentItem], next_tok: str | None, err: str | None) -> None:
        if not self or seq != self._load_seq:
            return
        self._populate(items, next_tok, err)

    def _on_sort_changed(self, _event: wx.CommandEvent) -> None:
        self._sort_mode = "newest" if self.sort_choice.GetSelection() == 1 else "top"
        self._start_reload()

    def _load_worker(self) -> None:
        try:
            items, next_tok = self.yt.get_video_comments_paged(
                self.url,
                continuation=None,
                sort_mode=self._sort_mode,
                auth_client=self._auth_client(),
            )
            wx.CallAfter(self._populate, items, next_tok, None)
        except Exception as exc:
            wx.CallAfter(self._populate, [], None, str(exc))

    def _update_load_more_state(self) -> None:
        show = bool(self._next_continuation)
        page_sz = int(self.yt.config.get("comments_limit", default=40) or 40)
        if show:
            self.load_more_btn.SetLabel(_("main.load_more", count=page_sz))
            self.load_more_btn.Enable(not self._loading_more)
            self.load_more_btn.Show(True)
        else:
            self.load_more_btn.Disable()
            self.load_more_btn.Hide()
        self._panel.Layout()

    def _populate(self, items: list[CommentItem], next_tok: str | None, err: str | None) -> None:
        if not self:
            return
        if err:
            self.status_lbl.SetLabel(_("main.status.error", error=err))
            return
        self.comments = items
        self._next_continuation = next_tok
        self.list_ctrl.DeleteAllItems()
        if not items:
            self._update_load_more_state()
            self.status_lbl.SetLabel(_("details.no_comments"))
            speaker.say(_("details.no_comments"), category="search")
            return

        self.status_lbl.SetLabel(_("main.status.found", count=len(items)))
        for idx, c in enumerate(items):
            preview = " ".join(c.text.split())
            row = self.list_ctrl.InsertItem(idx, c.author)
            self.list_ctrl.SetItem(row, 1, preview[:120])
            self.list_ctrl.SetItem(row, 2, localize_comment_time(c.time_text))
            self.list_ctrl.SetItem(row, 3, c.likes)

        self._update_load_more_state()
        self.list_ctrl.Select(0)
        self.list_ctrl.Focus(0)
        self._show_comment(0)
        speaker.say(_("main.status.found", count=len(items)), category="search")

    def _on_load_more(self, _event: wx.CommandEvent) -> None:
        if self._loading_more or not self._next_continuation:
            return
        self._loading_more = True
        self.load_more_btn.Disable()
        tok = self._next_continuation
        self.status_lbl.SetLabel(_("main.status.loading_more"))
        speaker.say(_("main.status.loading_more"), category="search")

        def _worker() -> None:
            try:
                more, next_tok = self.yt.get_video_comments_paged(
                    self.url,
                    continuation=tok,
                    sort_mode=self._sort_mode,
                    auth_client=self._auth_client(),
                )
                wx.CallAfter(self._on_more_done, more, next_tok, None)
            except Exception as exc:
                wx.CallAfter(self._on_more_done, [], None, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_more_done(self, more: list[CommentItem], next_tok: str | None, err: str | None) -> None:
        if not self:
            return
        self._loading_more = False
        if err:
            self._update_load_more_state()
            self.status_lbl.SetLabel(_("main.status.error", error=err))
            return
        self._next_continuation = next_tok if more else None
        base_idx = len(self.comments)
        self.comments.extend(more)
        for offset, c in enumerate(more):
            preview = " ".join(c.text.split())
            row = self.list_ctrl.InsertItem(base_idx + offset, c.author)
            self.list_ctrl.SetItem(row, 1, preview[:120])
            self.list_ctrl.SetItem(row, 2, localize_comment_time(c.time_text))
            self.list_ctrl.SetItem(row, 3, c.likes)
        self._update_load_more_state()
        if self._next_continuation:
            msg = _("main.status.loaded_more", added=len(more), total=len(self.comments))
        else:
            msg = _("main.status.all_loaded", total=len(self.comments))
        self.status_lbl.SetLabel(msg)
        if more:
            self.list_ctrl.Select(base_idx)
            self.list_ctrl.Focus(base_idx)
            self._show_comment(base_idx)
            self.list_ctrl.SetFocus()
        speaker.say(msg, category="search")

    def _show_comment(self, idx: int) -> None:
        if 0 <= idx < len(self.comments):
            c = self.comments[idx]
            header = _("details.comment_header", author=c.author, likes=c.likes, time=localize_comment_time(c.time_text))
            self.detail_txt.SetValue(f"{header}\r\n\r\n{c.text}")
            has_rep = bool(c.reply_token)
            self.replies_btn.Enable(has_rep)
            lbl = _("details.view_replies", count=c.reply_count) if c.reply_count else _("details.view_replies", count=0).replace("(0)", "").strip()
            self.replies_btn.SetLabel(lbl)
            if self.auth and self.auth.is_google_signed_in():
                self.reply_comment_btn.Enable(bool(c.reply_params))
                self.like_comment_btn.Enable(bool(c.like_action or c.unlike_action))
                self.like_comment_btn.SetLabel(_("details.unlike_comment") if c.is_liked else _("details.like_comment"))
                self.dislike_comment_btn.Enable(bool(c.dislike_action or c.undislike_action))
                self.dislike_comment_btn.SetLabel(_("details.undislike_comment") if c.is_disliked else _("details.dislike_comment"))

    def _on_view_replies(self, _event: wx.CommandEvent) -> None:
        idx = self.list_ctrl.GetFirstSelected()
        if 0 <= idx < len(self.comments) and self.comments[idx].reply_token:
            c = self.comments[idx]
            with RepliesDialog(self, self.yt, c.reply_token, c.author, auth=self.auth, parent_comment=c) as dlg:
                dlg.ShowModal()

    def _on_reply_comment(self, _event: wx.CommandEvent) -> None:
        idx = self.list_ctrl.GetFirstSelected()
        if not (0 <= idx < len(self.comments)) or not self.auth or not self.auth.is_google_signed_in():
            return
        c = self.comments[idx]
        if not c.reply_params:
            return
        with wx.TextEntryDialog(self, _("details.reply_prompt"), _("details.reply_comment")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            txt = dlg.GetValue().strip()
            if not txt:
                return
        self.reply_comment_btn.Enable(False)

        def _worker() -> None:
            try:
                self.auth.reply_to_comment(c.reply_params, txt)
                wx.CallAfter(self._on_reply_done, idx, None)
            except Exception as exc:
                wx.CallAfter(self._on_reply_done, idx, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_reply_done(self, idx: int, err: str | None) -> None:
        if not self:
            return
        self.reply_comment_btn.Enable(True)
        if err:
            wx.MessageBox(_("main.status.error", error=err), _("details.reply_comment"), wx.OK | wx.ICON_ERROR, self)
            return
        speaker.say(_("details.reply_posted"), category="actions")

    def _on_rate_comment(self, is_like: bool) -> None:
        idx = self.list_ctrl.GetFirstSelected()
        if not (0 <= idx < len(self.comments)) or not self.auth or not self.auth.is_google_signed_in():
            return
        c = self.comments[idx]
        if is_like:
            tok = c.unlike_action if c.is_liked else c.like_action
            new_liked = not c.is_liked
            new_disliked = False if new_liked else c.is_disliked
        else:
            tok = c.undislike_action if c.is_disliked else c.dislike_action
            new_disliked = not c.is_disliked
            new_liked = False if new_disliked else c.is_liked
        if not tok:
            return
        self.like_comment_btn.Enable(False)
        self.dislike_comment_btn.Enable(False)

        def _worker() -> None:
            try:
                self.auth.perform_comment_action(tok)
                wx.CallAfter(self._on_rate_comment_done, idx, new_liked, new_disliked, is_like, None)
            except Exception as exc:
                wx.CallAfter(self._on_rate_comment_done, idx, new_liked, new_disliked, is_like, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_rate_comment_done(
        self, idx: int, new_liked: bool, new_disliked: bool, was_like: bool, err: str | None
    ) -> None:
        if not self:
            return
        if err:
            self._show_comment(idx)
            wx.MessageBox(_("main.status.error", error=err), _("details.like_comment"), wx.OK | wx.ICON_ERROR, self)
            return
        if 0 <= idx < len(self.comments):
            self.comments[idx].is_liked = new_liked
            self.comments[idx].is_disliked = new_disliked
            self._show_comment(idx)
            if was_like:
                speaker.say(_("details.comment_liked" if new_liked else "details.comment_unliked"), category="actions")
            else:
                speaker.say(_("details.comment_disliked" if new_disliked else "details.comment_unliked"), category="actions")

    def _on_add_comment(self, _event: wx.CommandEvent) -> None:
        if not self.auth or not self.auth.is_google_signed_in():
            return
        with wx.TextEntryDialog(self, _("details.comment_prompt"), _("details.add_comment")) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            txt = dlg.GetValue().strip()
            if not txt:
                return
        vid = extract_video_id(self.url)
        if not vid:
            return
        self.add_comment_btn.Enable(False)

        def _worker() -> None:
            try:
                self.auth.post_comment(vid, txt)
                wx.CallAfter(self._on_comment_posted, txt, None)
            except Exception as exc:
                wx.CallAfter(self._on_comment_posted, txt, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_comment_posted(self, txt: str, err: str | None) -> None:
        if not self:
            return
        self.add_comment_btn.Enable(True)
        if err:
            wx.MessageBox(_("main.status.error", error=err), _("details.add_comment"), wx.OK | wx.ICON_ERROR, self)
            return
        author = self.auth.get_google_account_label() or "You"
        c = CommentItem(author=author, text=txt, likes="0", time_text="just now")
        self.comments.insert(0, c)
        row = self.list_ctrl.InsertItem(0, c.author)
        self.list_ctrl.SetItem(row, 1, " ".join(txt.split())[:120])
        self.list_ctrl.SetItem(row, 2, c.time_text)
        self.list_ctrl.SetItem(row, 3, "0")
        self.list_ctrl.Select(0)
        self.list_ctrl.Focus(0)
        self._show_comment(0)
        speaker.say(_("details.comment_posted"), category="actions")

    def _on_select(self, event: wx.ListEvent) -> None:
        self._show_comment(event.GetIndex())

    def _on_copy(self, _event: wx.CommandEvent) -> None:
        lines = [
            f"{_('details.comment_header', author=c.author, likes=c.likes, time=localize_comment_time(c.time_text))}\r\n{c.text}\r\n"
            for c in self.comments
        ]
        if copy_text_to_clipboard("\r\n".join(lines)):
            speaker.say(_("msg.copied"))


def format_bytes(num_bytes: int) -> str:
    if num_bytes <= 0:
        return "0 MB"
    mb = num_bytes / (1024 * 1024)
    if mb >= 1024:
        return f"{mb / 1024:.2f} GB"
    if mb >= 1:
        return f"{mb:.1f} MB"
    return f"{num_bytes / 1024:.0f} KB"


@dataclass
class DownloadTask:
    task_id: str
    title: str
    url: str
    mode: str  # audio | video
    status: str = "queued"
    progress: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int = 0
    speed_bps: float = 0.0
    eta_sec: int | None = None
    item_index: int = 0
    item_total: int = 0
    subfolder: str = ""
    allow_playlist: bool = False
    filename_prefix: str = ""
    start_sec: float | None = None
    end_sec: float | None = None
    output_path: str = ""
    error: str = ""
    cancel_event: threading.Event = field(default_factory=threading.Event)

    @property
    def remaining_bytes(self) -> int:
        if self.total_bytes > 0:
            return max(0, self.total_bytes - self.downloaded_bytes)
        return 0


class DownloadManager:
    """Manages queued yt-dlp audio/video downloads so every item is visible individually."""

    def __init__(self, yt: YouTubeService, on_update: Callable[[DownloadTask, str], None] | None = None) -> None:
        self.yt = yt
        self.on_update = on_update
        self.tasks: list[DownloadTask] = []
        self._lock = threading.Lock()
        self._queue: queue.Queue[DownloadTask] = queue.Queue()
        self._worker_thread = threading.Thread(target=self._queue_loop, daemon=True)
        self._worker_thread.start()

    def _queue_loop(self) -> None:
        while True:
            task = self._queue.get()
            try:
                if task.cancel_event.is_set():
                    task.status = "error"
                    task.error = "Cancelled"
                    if self.on_update:
                        self.on_update(task, "error")
                    continue
                task.status = "downloading"
                if self.on_update:
                    self.on_update(task, "started")

                def _prog(info: dict) -> None:
                    task.status = str(info.get("status") or "downloading")
                    task.progress = float(info.get("percent") or 0.0)
                    task.downloaded_bytes = int(info.get("downloaded_bytes") or 0)
                    task.total_bytes = int(info.get("total_bytes") or 0)
                    task.speed_bps = float(info.get("speed") or 0.0)
                    task.eta_sec = info.get("eta")
                    task.item_index = int(info.get("item_index") or 0)
                    task.item_total = int(info.get("item_total") or 0)
                    if self.on_update:
                        self.on_update(task, "progress")

                out = self.yt.download_media(
                    task.url,
                    task.mode,
                    progress_cb=_prog,
                    cancel_event=task.cancel_event,
                    allow_playlist=task.allow_playlist,
                    subfolder=task.subfolder,
                    filename_prefix=task.filename_prefix,
                    start_sec=task.start_sec,
                    end_sec=task.end_sec,
                )
                task.status = "done"
                task.progress = 100.0
                if task.total_bytes > 0:
                    task.downloaded_bytes = task.total_bytes
                task.eta_sec = 0
                task.output_path = out
                if self.on_update:
                    self.on_update(task, "done")
            except Exception as exc:
                task.status = "error"
                task.error = str(exc)
                error_logger.log_error(f"Download failed ({task.title})", exc)
                if self.on_update:
                    self.on_update(task, "error")
            finally:
                self._queue.task_done()

    def start_download(
        self,
        title: str,
        url: str,
        mode: str,
        allow_playlist: bool = False,
        subfolder: str = "",
        filename_prefix: str = "",
        start_sec: float | None = None,
        end_sec: float | None = None,
    ) -> DownloadTask:
        task = DownloadTask(
            task_id=uuid.uuid4().hex[:8],
            title=title,
            url=url,
            mode=mode,
            status="queued",
            allow_playlist=allow_playlist,
            subfolder=subfolder,
            filename_prefix=filename_prefix,
            start_sec=start_sec,
            end_sec=end_sec,
        )
        with self._lock:
            self.tasks.insert(0, task)
        self._queue.put(task)
        return task

    def start_collection_download(
        self,
        collection_title: str,
        collection_url: str,
        mode: str,
        is_channel: bool = False,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        """Expand a playlist or channel into individual queued DownloadTask rows."""
        speaker.say(_("batch.expanding", title=collection_title), category="downloads")

        def _expand() -> None:
            try:
                if is_channel:
                    items = self.yt.fetch_channel_videos(collection_url, limit=200)
                else:
                    items = self.yt.fetch_url_items(collection_url, limit=200)
                if not items:
                    raise RuntimeError("No videos found.")
                videos = [it for it in items if it.item_type == "video"]
                num_mode = (
                    str(self.yt.config.get("download", "playlist_numbering", default="none") or "none")
                    if not is_channel
                    else "none"
                )
                total = len(videos)
                for idx, it in enumerate(videos, 1):
                    prefix = format_numbered_prefix(num_mode, idx, total)
                    self.start_download(
                        it.title,
                        it.url,
                        mode,
                        allow_playlist=False,
                        subfolder=collection_title,
                        filename_prefix=prefix,
                    )
                speaker.say(_("batch.queued_count", count=total), category="downloads")
            except Exception as exc:
                error_logger.log_error(f"Collection download expansion failed ({collection_title})", exc)
                if on_error:
                    on_error(str(exc))

        threading.Thread(target=_expand, daemon=True).start()

    def retry_task(self, task: DownloadTask) -> bool:
        with self._lock:
            if task.status != "error":
                return False
            task.status = "queued"
            task.error = ""
            task.progress = 0.0
            task.downloaded_bytes = 0
            task.eta_sec = None
            task.cancel_event.clear()
        self._queue.put(task)
        return True

    def clear_finished(self) -> int:
        with self._lock:
            before = len(self.tasks)
            self.tasks = [t for t in self.tasks if t.status not in ("done", "error")]
            return before - len(self.tasks)

    def get_active_summary(self) -> str:
        with self._lock:
            downloading = [t for t in self.tasks if t.status in ("downloading", "converting")]
            queued = [t for t in self.tasks if t.status == "queued"]
            if not downloading and not queued:
                if self.tasks:
                    last = self.tasks[0]
                    st = _(f"downloads.status.{last.status}")
                    return _("downloads.summary_last", title=last.title, status=st)
                return _("downloads.summary_none")

            parts: list[str] = []
            for t in downloading:
                dl_s = format_bytes(t.downloaded_bytes)
                tot_s = format_bytes(t.total_bytes) if t.total_bytes > 0 else "?"
                rem_s = format_bytes(t.remaining_bytes) if t.total_bytes > 0 else "?"
                eta_s = f"{t.eta_sec}s" if t.eta_sec is not None else "?"
                parts.append(
                    _(
                        "downloads.summary_item",
                        title=t.title,
                        mode=t.mode.upper(),
                        pct=f"{t.progress:.0f}",
                        downloaded=dl_s,
                        total=tot_s,
                        remaining=rem_s,
                        eta=eta_s,
                    )
                )
            if queued:
                parts.append(_("downloads.summary_queued", count=len(queued)))
            return " | ".join(parts)


class DownloadsDialog(wx.Dialog):
    """Accessible download queue viewer with downloaded/remaining/ETA details."""

    def __init__(self, parent: wx.Window, manager: DownloadManager, config: ConfigManager) -> None:
        super().__init__(
            parent,
            title=_("downloads.title"),
            size=(780, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.manager = manager
        self.config = config

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        self.list_ctrl = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, _("downloads.col.title"), width=220)
        self.list_ctrl.InsertColumn(1, _("downloads.col.type"), width=65)
        self.list_ctrl.InsertColumn(2, _("downloads.col.status"), width=110)
        self.list_ctrl.InsertColumn(3, _("downloads.col.progress"), width=75)
        self.list_ctrl.InsertColumn(4, _("downloads.col.downloaded"), width=120)
        self.list_ctrl.InsertColumn(5, _("downloads.col.remaining"), width=140)
        vbox.Add(self.list_ctrl, 1, wx.ALL | wx.EXPAND, 10)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        open_btn = wx.Button(panel, label=_("downloads.open_folder"))
        cancel_dl_btn = wx.Button(panel, label=_("downloads.cancel_selected"))
        retry_btn = wx.Button(panel, label=_("downloads.retry_selected"))
        clear_btn = wx.Button(panel, label=_("downloads.clear_finished"))
        close_btn = wx.Button(panel, wx.ID_CLOSE, label=_("details.close"))
        btn_row.Add(open_btn, 0, wx.RIGHT, 6)
        btn_row.Add(cancel_dl_btn, 0, wx.RIGHT, 6)
        btn_row.Add(retry_btn, 0, wx.RIGHT, 6)
        btn_row.Add(clear_btn, 0, wx.RIGHT, 6)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(close_btn, 0)
        vbox.Add(btn_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        open_btn.Bind(wx.EVT_BUTTON, self._on_open_folder)
        cancel_dl_btn.Bind(wx.EVT_BUTTON, self._on_cancel_task)
        retry_btn.Bind(wx.EVT_BUTTON, self._on_retry_task)
        clear_btn.Bind(wx.EVT_BUTTON, self._on_clear_finished)
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))

        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda _e: self.refresh_list(), self.timer)
        self.timer.Start(700)
        self.Bind(wx.EVT_CLOSE, self._on_close)

        self.refresh_list()
        self.list_ctrl.SetFocus()

    def _on_close(self, event: wx.CloseEvent) -> None:
        self.timer.Stop()
        event.Skip()

    def refresh_list(self) -> None:
        sel = self.list_ctrl.GetFirstSelected()
        self.list_ctrl.DeleteAllItems()
        for idx, t in enumerate(self.manager.tasks):
            title_disp = f"[{t.item_index}/{t.item_total}] {t.title}" if t.item_total > 1 else t.title
            row = self.list_ctrl.InsertItem(idx, title_disp)
            self.list_ctrl.SetItem(row, 1, t.mode.upper())
            st_key = f"downloads.status.{t.status}"
            st_label = _(st_key)
            if t.status == "error" and t.error:
                st_label = f"{st_label}: {t.error[:40]}"
            self.list_ctrl.SetItem(row, 2, st_label)
            self.list_ctrl.SetItem(row, 3, f"{t.progress:.0f}%")
            dl_txt = f"{format_bytes(t.downloaded_bytes)} / {format_bytes(t.total_bytes)}" if t.total_bytes > 0 else format_bytes(t.downloaded_bytes)
            self.list_ctrl.SetItem(row, 4, dl_txt)
            rem_txt = f"{format_bytes(t.remaining_bytes)}" + (f" ({t.eta_sec}s)" if t.eta_sec else "") if t.total_bytes > 0 else "-"
            self.list_ctrl.SetItem(row, 5, rem_txt)
        if 0 <= sel < len(self.manager.tasks):
            self.list_ctrl.Select(sel)

    def _on_open_folder(self, _event: wx.CommandEvent) -> None:
        folder = resolve_download_folder(str(self.config.get("download", "folder", default="downloads") or "downloads"))
        folder.mkdir(parents=True, exist_ok=True)
        os.startfile(str(folder))  # type: ignore[attr-defined]

    def _on_cancel_task(self, _event: wx.CommandEvent) -> None:
        sel = self.list_ctrl.GetFirstSelected()
        if 0 <= sel < len(self.manager.tasks):
            self.manager.tasks[sel].cancel_event.set()

    def _on_retry_task(self, _event: wx.CommandEvent) -> None:
        sel = self.list_ctrl.GetFirstSelected()
        if 0 <= sel < len(self.manager.tasks):
            if self.manager.retry_task(self.manager.tasks[sel]):
                speaker.say(_("downloads.retrying"), category="downloads")
                self.refresh_list()

    def _on_clear_finished(self, _event: wx.CommandEvent) -> None:
        removed = self.manager.clear_finished()
        if removed:
            speaker.say(_("downloads.cleared_count", count=removed), category="downloads")
        self.refresh_list()


class BatchSelectDownloadDialog(wx.Dialog):
    """Accessible ListCtrl-with-checkboxes dialog to select specific videos or playlists for download."""

    def __init__(
        self,
        parent: wx.Window,
        yt: YouTubeService,
        manager: DownloadManager,
        title: str,
        items: list[VideoItem] | None = None,
        fetch_url: str | None = None,
        is_channel_playlists: bool = False,
        subfolder: str = "",
        auth=None,
    ) -> None:
        super().__init__(
            parent,
            title=_("batch.title", title=title),
            size=(740, 520),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.yt = yt
        self.manager = manager
        self.items: list[VideoItem] = list(items or [])
        self.fetch_url = fetch_url
        self.is_channel_playlists = is_channel_playlists
        self.subfolder = subfolder
        self.auth = auth

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        self.status_lbl = wx.StaticText(panel, label=_("batch.hint"))
        vbox.Add(self.status_lbl, 0, wx.ALL, 8)

        self.check_list = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.check_list.EnableCheckBoxes(True)
        self.check_list.InsertColumn(0, _("main.col.title"), width=480)
        self.check_list.InsertColumn(1, _("main.col.duration"), width=100)
        self.check_list.SetName(_("batch.title", title=title))
        vbox.Add(self.check_list, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)

        sel_row = wx.BoxSizer(wx.HORIZONTAL)
        self.select_all_btn = wx.Button(panel, label=_("batch.select_all"))
        self.unselect_all_btn = wx.Button(panel, label=_("batch.unselect_all"))
        sel_row.Add(self.select_all_btn, 0, wx.RIGHT, 8)
        sel_row.Add(self.unselect_all_btn, 0)
        vbox.Add(sel_row, 0, wx.ALL, 10)

        dl_row = wx.BoxSizer(wx.HORIZONTAL)
        self.dl_audio_btn = wx.Button(panel, label=_("batch.dl_audio"))
        self.dl_video_btn = wx.Button(panel, label=_("batch.dl_video"))
        close_btn = wx.Button(panel, wx.ID_CLOSE, label=_("details.close"))
        dl_row.Add(self.dl_audio_btn, 0, wx.RIGHT, 8)
        dl_row.Add(self.dl_video_btn, 0, wx.RIGHT, 8)
        dl_row.AddStretchSpacer(1)
        dl_row.Add(close_btn, 0)
        vbox.Add(dl_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        self.check_list.Bind(wx.EVT_LIST_ITEM_CHECKED, self._on_item_checked)
        self.check_list.Bind(wx.EVT_LIST_ITEM_UNCHECKED, self._on_item_unchecked)
        self.check_list.Bind(wx.EVT_KEY_DOWN, self._on_list_key)
        self.select_all_btn.Bind(wx.EVT_BUTTON, lambda _e: self._set_all(True))
        self.unselect_all_btn.Bind(wx.EVT_BUTTON, lambda _e: self._set_all(False))
        self.dl_audio_btn.Bind(wx.EVT_BUTTON, lambda _e: self._download_checked("audio"))
        self.dl_video_btn.Bind(wx.EVT_BUTTON, lambda _e: self._download_checked("video"))
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))

        if self.items:
            self._populate(self.items)
        elif self.fetch_url:
            self.status_lbl.SetLabel(_("batch.loading"))
            threading.Thread(target=self._fetch_worker, daemon=True).start()

        self.check_list.SetFocus()

    def _checked_total(self) -> int:
        return sum(1 for i in range(self.check_list.GetItemCount()) if self.check_list.IsItemChecked(i))

    def _on_item_checked(self, event: wx.ListEvent) -> None:
        idx = event.GetIndex()
        if 0 <= idx < len(self.items):
            speaker.say(_("batch.checked_count", title=self.items[idx].title, count=self._checked_total()))

    def _on_item_unchecked(self, event: wx.ListEvent) -> None:
        idx = event.GetIndex()
        if 0 <= idx < len(self.items):
            speaker.say(_("batch.unchecked_item", title=self.items[idx].title))

    def _on_list_key(self, event: wx.KeyEvent) -> None:
        if event.GetKeyCode() == wx.WXK_SPACE and not event.AltDown():
            idx = self.check_list.GetFirstSelected()
            if 0 <= idx < self.check_list.GetItemCount():
                self.check_list.CheckItem(idx, not self.check_list.IsItemChecked(idx))
                return
        event.Skip()

    def _fetch_worker(self) -> None:
        try:
            if self.is_channel_playlists:
                loaded = self.yt.fetch_channel_playlists(self.fetch_url or "", limit=100)
            else:
                loaded = []
                last_err: Exception | None = None
                try:
                    loaded = self.yt.fetch_url_items(self.fetch_url or "", limit=200)
                except Exception as exc:
                    last_err = exc
                if not loaded and self.auth and self.auth.is_google_signed_in():
                    try:
                        loaded = self.auth.fetch_playlist_videos(self.fetch_url or "", limit=200)
                    except Exception as exc2:
                        if last_err is None:
                            last_err = exc2
                if not loaded and last_err is not None:
                    raise last_err
            wx.CallAfter(self._populate, loaded)
        except Exception as exc:
            wx.CallAfter(self._on_fetch_error, str(exc))

    def _on_fetch_error(self, err: str) -> None:
        if not self:
            return
        self.status_lbl.SetLabel(_("main.status.error", error=err))

    def _populate(self, items: list[VideoItem]) -> None:
        if not self:
            return
        self.items = items
        self.check_list.DeleteAllItems()
        for idx, it in enumerate(items):
            row = self.check_list.InsertItem(idx, it.title)
            self.check_list.SetItem(row, 1, it.duration_str)
        self.status_lbl.SetLabel(_("batch.hint"))
        if items:
            self.check_list.Select(0)
            self.check_list.Focus(0)
        speaker.say(_("main.status.found", count=len(items)))

    def _set_all(self, checked: bool) -> None:
        for i in range(self.check_list.GetItemCount()):
            self.check_list.CheckItem(i, checked)
        speaker.say(_("batch.all_checked") if checked else _("batch.all_unchecked"))

    def _download_checked(self, mode: str) -> None:
        checked_indices = [i for i in range(self.check_list.GetItemCount()) if self.check_list.IsItemChecked(i)]
        if not checked_indices:
            wx.MessageBox(_("batch.none_selected"), self.GetTitle(), wx.OK | wx.ICON_INFORMATION, self)
            return
        is_pl_source = bool(self.subfolder and ("list=" in (self.fetch_url or "") or not self.is_channel_playlists))
        num_mode = (
            str(self.yt.config.get("download", "playlist_numbering", default="none") or "none")
            if is_pl_source
            else "none"
        )
        total = len(self.items)
        queued_total = 0
        for idx in checked_indices:
            item = self.items[idx]
            if item.item_type == "playlist":
                self.manager.start_collection_download(item.title, item.url, mode, is_channel=False)
                queued_total += 1
            elif item.item_type == "channel":
                self.manager.start_collection_download(item.title, item.channel_url or item.url, mode, is_channel=True)
                queued_total += 1
            else:
                prefix = format_numbered_prefix(num_mode, idx + 1, total)
                self.manager.start_download(
                    item.title,
                    item.url,
                    mode,
                    allow_playlist=False,
                    subfolder=self.subfolder,
                    filename_prefix=prefix,
                )
                queued_total += 1
        speaker.say(_("batch.queued_count", count=queued_total), category="downloads")
        self.EndModal(wx.ID_OK)


class AppUpdateDialog(wx.Dialog):
    """Accessible dialog displaying localized 'What's new' release notes and automatic self-update."""

    def __init__(self, parent: wx.Window, res: AppUpdateResult) -> None:
        super().__init__(
            parent,
            title=_("settings.app_upd_box"),
            size=(640, 480),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.res = res
        self._last_pct = -1

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        header = (
            _("settings.app_upd_available", latest=res.latest_version, current=res.current_version)
            if res.update_available
            else _("settings.upd_up_to_date", version=res.current_version)
        )
        vbox.Add(wx.StaticText(panel, label=header), 0, wx.ALL, 10)

        notes_text = res.notes or header
        self.notes_ctrl = wx.TextCtrl(
            panel,
            value=notes_text.replace("\r\n", "\n").replace("\n", "\r\n"),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
        )
        self.notes_ctrl.SetName(_("settings.app_upd_notes_label"))
        vbox.Add(self.notes_ctrl, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)

        self.progress_lbl = wx.StaticText(panel, label="")
        self.progress_lbl.Hide()
        vbox.Add(self.progress_lbl, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)

        self.gauge = wx.Gauge(panel, range=100)
        self.gauge.Hide()
        vbox.Add(self.gauge, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.auto_btn = wx.Button(panel, label=_("settings.app_upd_auto_btn"))
        self.auto_btn.Enable(bool(res.update_available and res.download_url))
        self.open_btn = wx.Button(panel, label=_("settings.app_upd_open_btn"))
        self.open_btn.Enable(bool(res.download_url or res.release_url))
        self.close_btn = wx.Button(panel, wx.ID_CLOSE, label=_("details.close"))
        btn_row.Add(self.auto_btn, 0, wx.RIGHT, 8)
        btn_row.Add(self.open_btn, 0, wx.RIGHT, 8)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(self.close_btn, 0)
        vbox.Add(btn_row, 0, wx.ALL | wx.EXPAND, 10)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        self.auto_btn.Bind(wx.EVT_BUTTON, self._on_auto_update)
        self.open_btn.Bind(wx.EVT_BUTTON, self._on_open)
        self.close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        if self.auto_btn.IsEnabled():
            self.auto_btn.SetDefault()
        self.notes_ctrl.SetFocus()

    def _on_auto_update(self, _event: wx.CommandEvent) -> None:
        import sys
        from app.app_updater import download_and_prepare_app_update, launch_self_update_script

        if not getattr(sys, "frozen", False):
            wx.MessageBox(_("settings.app_upd_frozen_only"), _("settings.app_upd_box"), wx.OK | wx.ICON_INFORMATION, self)
            self._on_open(_event)
            return

        self.auto_btn.Enable(False)
        self.open_btn.Enable(False)
        self.close_btn.Enable(False)
        self.progress_lbl.Show()
        self.gauge.Show()
        self.gauge.SetValue(0)
        self.Layout()
        self._last_pct = -1

        def _progress(done: int, total: int, stage: str) -> None:
            if stage == "extracting":
                wx.CallAfter(self._update_status_ui, 100, _("settings.app_upd_extracting"), True)
                return
            pct = int(done * 100 / total) if total > 0 else 0
            if pct != self._last_pct and (pct % 5 == 0 or pct >= 99):
                self._last_pct = pct
                msg = _(
                    "settings.app_upd_downloading",
                    version=self.res.latest_version,
                    pct=pct,
                    done=format_bytes(done),
                    total=format_bytes(total) if total else "?",
                )
                wx.CallAfter(self._update_status_ui, pct, msg, False)

        def _worker() -> None:
            try:
                from app.app_updater import download_and_extract_app_update

                src_root, tmp_root = download_and_extract_app_update(self.res.download_url, progress_cb=_progress)
                wx.CallAfter(self._finish_self_update, src_root, tmp_root)
            except Exception as exc:
                wx.CallAfter(self._on_self_update_error, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _update_status_ui(self, pct: int, msg: str, speak: bool) -> None:
        if not self:
            return
        self.gauge.SetValue(max(0, min(100, pct)))
        self.progress_lbl.SetLabel(msg)
        if speak:
            speaker.say(msg)

    def _finish_self_update(self, src_root, tmp_root) -> None:
        if not self:
            return
        import os
        import sys
        from pathlib import Path
        from app.app_updater import build_self_update_script, launch_self_update_script
        from app.paths import APP_DIR

        ans = wx.MessageBox(
            _("settings.app_upd_restart_prompt", version=self.res.latest_version),
            _("settings.app_upd_box"),
            wx.YES_NO | wx.ICON_QUESTION,
            self,
        )
        relaunch_now = ans == wx.YES
        script_path = build_self_update_script(
            pid=os.getpid(),
            src_root=src_root,
            app_dir=APP_DIR,
            exe_path=Path(sys.executable).resolve(),
            temp_root=tmp_root,
            relaunch=relaunch_now,
        )
        launch_self_update_script(script_path)

        if relaunch_now:
            speaker.say(_("settings.app_upd_restarting"))
            self.EndModal(wx.ID_OK)
            app = wx.GetApp()
            top = app.GetTopWindow() if app else None
            if top:
                if hasattr(top, "_quit_app"):
                    wx.CallAfter(top._quit_app)
                else:
                    wx.CallAfter(top.Close)
        else:
            msg = _("settings.app_upd_deferred")
            self.progress_lbl.SetLabel(msg)
            speaker.say(msg)
            wx.MessageBox(msg, _("settings.app_upd_box"), wx.OK | wx.ICON_INFORMATION, self)
            self.EndModal(wx.ID_OK)

    def _on_self_update_error(self, err: str) -> None:
        if not self:
            return
        self.auto_btn.Enable(bool(self.res.update_available and self.res.download_url))
        self.open_btn.Enable(bool(self.res.download_url or self.res.release_url))
        self.close_btn.Enable(True)
        msg = _("settings.upd_failed", error=err)
        self.progress_lbl.SetLabel(msg)
        speaker.say(msg)
        wx.MessageBox(msg, _("settings.app_upd_box"), wx.OK | wx.ICON_ERROR, self)

    def _on_open(self, _event: wx.CommandEvent) -> None:
        target = self.res.download_url or self.res.release_url
        if target:
            webbrowser.open(target)
        self.EndModal(wx.ID_OK)


class AboutDialog(wx.Dialog):
    """Accessible About dialog with live version, developer contact, and changelog shortcut."""

    DEVELOPER_NAME = "Neyman Agayev"
    DEVELOPER_EMAIL = "neyman.agayev@gmail.com"

    def __init__(self, parent: wx.Window) -> None:
        from app.paths import DOCS_DIR
        from app.version import APP_VERSION
        from app.ytdlp_updater import get_current_ytdlp_info

        super().__init__(
            parent,
            title=_("menu.help.about"),
            size=(560, 340),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )

        ver, _src = get_current_ytdlp_info()
        info_lines = [
            f"{_('app.title')} v{APP_VERSION}",
            _("about.summary"),
            "",
            _("about.developer", name=self.DEVELOPER_NAME),
            _("about.email", email=self.DEVELOPER_EMAIL),
            f"yt-dlp: {ver}",
            _("about.components"),
            _("about.libraries"),
            _("about.disclaimer"),
        ]

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        self.info_ctrl = wx.TextCtrl(
            panel,
            value="\r\n".join(info_lines),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
        )
        self.info_ctrl.SetName(_("menu.help.about"))
        vbox.Add(self.info_ctrl, 1, wx.ALL | wx.EXPAND, 12)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        copy_btn = wx.Button(panel, label=_("about.copy_email"))
        whatsnew_btn = wx.Button(panel, label=_("menu.help.whatsnew"))
        license_btn = wx.Button(panel, label=_("about.license_btn"))
        close_btn = wx.Button(panel, wx.ID_CLOSE, label=_("details.close"))
        btn_row.Add(copy_btn, 0, wx.RIGHT, 8)
        btn_row.Add(whatsnew_btn, 0, wx.RIGHT, 8)
        btn_row.Add(license_btn, 0, wx.RIGHT, 8)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(close_btn, 0)
        vbox.Add(btn_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        def _on_copy(_e: wx.CommandEvent) -> None:
            if copy_text_to_clipboard(self.DEVELOPER_EMAIL):
                speaker.say(_("about.email_copied", email=self.DEVELOPER_EMAIL))

        def _on_whatsnew(_e: wx.CommandEvent) -> None:
            lang = i18n.active_language
            p = DOCS_DIR / f"whatsnew_{lang}.html"
            if not p.is_file():
                p = DOCS_DIR / "whatsnew_en.html"
            if p.is_file():
                webbrowser.open(p.as_uri())

        def _on_license(_e: wx.CommandEvent) -> None:
            with LicenseDialog(self, require_accept=False) as ldlg:
                ldlg.ShowModal()

        copy_btn.Bind(wx.EVT_BUTTON, _on_copy)
        whatsnew_btn.Bind(wx.EVT_BUTTON, _on_whatsnew)
        license_btn.Bind(wx.EVT_BUTTON, _on_license)
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        self.info_ctrl.SetFocus()


class LicenseDialog(wx.Dialog):
    """Accessible first-launch & viewable End-User License / As-Is Terms dialog."""

    def __init__(self, parent: wx.Window | None, require_accept: bool = True) -> None:
        super().__init__(
            parent,
            title=_("license.title"),
            size=(620, 440),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        intro = wx.StaticText(p, label=_("license.intro"))
        intro.Wrap(580)
        vbox.Add(intro, 0, wx.ALL, 12)

        self.body_ctrl = wx.TextCtrl(
            p,
            value=_("license.body").replace("\n", "\r\n"),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
        )
        self.body_ctrl.SetName(_("license.title"))
        vbox.Add(self.body_ctrl, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        btns.AddStretchSpacer(1)
        if require_accept:
            self.agree_btn = wx.Button(p, wx.ID_OK, label=_("license.agree_btn"))
            self.disagree_btn = wx.Button(p, wx.ID_CANCEL, label=_("license.disagree_btn"))
            self.agree_btn.SetDefault()
            btns.Add(self.agree_btn, 0, wx.RIGHT, 8)
            btns.Add(self.disagree_btn, 0)
            self.SetEscapeId(wx.ID_CANCEL)
        else:
            close_btn = wx.Button(p, wx.ID_CLOSE, label=_("details.close"))
            close_btn.SetDefault()
            btns.Add(close_btn, 0)
            close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
            self.SetEscapeId(wx.ID_CLOSE)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

        p.SetSizer(vbox)
        apply_theme(self)
        self.Centre()
        self.body_ctrl.SetFocus()
        speaker.say(_("license.intro"), category="actions")


def ensure_license_accepted(config, parent: wx.Window | None = None) -> bool:
    """Show License & As-Is Agreement on first launch until accepted."""
    if bool(config.get("license_accepted", default=False)):
        return True
    with LicenseDialog(parent, require_accept=True) as dlg:
        res = dlg.ShowModal()
    if res == wx.ID_OK:
        config.set("license_accepted", True)
        return True
    return False


class OpenUrlDialog(wx.Dialog):
    """Accessible dialog for pasting a YouTube URL to open or directly download as audio/video."""

    def __init__(self, parent: wx.Window, initial_url: str = "") -> None:
        super().__init__(
            parent,
            title=_("msg.open_url_title"),
            size=(560, 200),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.action = "open"
        self.url_value = ""

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        vbox.Add(wx.StaticText(panel, label=_("msg.enter_url")), 0, wx.ALL, 10)
        self.url_ctrl = wx.TextCtrl(panel, value=initial_url, style=wx.TE_PROCESS_ENTER)
        self.url_ctrl.SetName(_("msg.enter_url"))
        vbox.Add(self.url_ctrl, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        open_btn = wx.Button(panel, wx.ID_OK, label=_("openurl.open_btn"))
        play_audio_btn = wx.Button(panel, label=_("openurl.play_audio_btn"))
        play_video_btn = wx.Button(panel, label=_("openurl.play_video_btn"))
        dl_audio_btn = wx.Button(panel, label=_("openurl.dl_audio_btn"))
        dl_video_btn = wx.Button(panel, label=_("openurl.dl_video_btn"))
        cancel_btn = wx.Button(panel, wx.ID_CANCEL, label=_("common.cancel"))
        btn_row.Add(open_btn, 0, wx.RIGHT, 6)
        btn_row.Add(play_audio_btn, 0, wx.RIGHT, 6)
        btn_row.Add(play_video_btn, 0, wx.RIGHT, 6)
        btn_row.Add(dl_audio_btn, 0, wx.RIGHT, 6)
        btn_row.Add(dl_video_btn, 0, wx.RIGHT, 6)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(cancel_btn, 0)
        vbox.Add(btn_row, 0, wx.ALL | wx.EXPAND, 10)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        open_btn.SetDefault()

        def _finish(action: str) -> None:
            self.url_value = self.url_ctrl.GetValue().strip()
            self.action = action
            self.EndModal(wx.ID_OK)

        self.url_ctrl.Bind(wx.EVT_TEXT_ENTER, lambda _e: _finish("open"))
        open_btn.Bind(wx.EVT_BUTTON, lambda _e: _finish("open"))
        play_audio_btn.Bind(wx.EVT_BUTTON, lambda _e: _finish("play_audio"))
        play_video_btn.Bind(wx.EVT_BUTTON, lambda _e: _finish("play_video"))
        dl_audio_btn.Bind(wx.EVT_BUTTON, lambda _e: _finish("download_audio"))
        dl_video_btn.Bind(wx.EVT_BUTTON, lambda _e: _finish("download_video"))
        self.url_ctrl.SetFocus()
        self.url_ctrl.SelectAll()


class OnlinePlaylistDialog(wx.Dialog):
    """Accessible dialog to add/remove a video from online YouTube playlists or create a new one."""

    def __init__(self, parent: wx.Window, auth, video_id: str, video_title: str) -> None:
        super().__init__(
            parent,
            title=_("playlist.dlg_title"),
            size=(620, 440),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.auth = auth
        self.video_id = video_id
        self.video_title = video_title
        self.options: list[dict] = []
        self._suppress_check = False

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        self.status_lbl = wx.StaticText(panel, label=_("batch.loading"))
        vbox.Add(self.status_lbl, 0, wx.ALL, 10)

        self.list_ctrl = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.EnableCheckBoxes(True)
        self.list_ctrl.InsertColumn(0, _("main.col.title"), width=480)
        self.list_ctrl.SetName(_("playlist.dlg_title"))
        vbox.Add(self.list_ctrl, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.create_btn = wx.Button(panel, label=_("playlist.create_new"))
        close_btn = wx.Button(panel, wx.ID_CLOSE, label=_("details.close"))
        btn_row.Add(self.create_btn, 0, wx.RIGHT, 8)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(close_btn, 0)
        vbox.Add(btn_row, 0, wx.ALL | wx.EXPAND, 10)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_CHECKED, lambda e: self._on_check_changed(e.GetIndex(), True))
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_UNCHECKED, lambda e: self._on_check_changed(e.GetIndex(), False))
        self.list_ctrl.Bind(wx.EVT_KEY_DOWN, self._on_key)
        self.create_btn.Bind(wx.EVT_BUTTON, self._on_create_playlist)
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        self.list_ctrl.SetFocus()

        threading.Thread(target=self._load_worker, daemon=True).start()

    def _on_key(self, event: wx.KeyEvent) -> None:
        if event.GetKeyCode() == wx.WXK_SPACE and not event.AltDown():
            idx = self.list_ctrl.GetFirstSelected()
            if 0 <= idx < self.list_ctrl.GetItemCount():
                self.list_ctrl.CheckItem(idx, not self.list_ctrl.IsItemChecked(idx))
                return
        event.Skip()

    def _load_worker(self) -> None:
        try:
            opts = self.auth.get_online_playlist_options(self.video_id)
            wx.CallAfter(self._populate, opts, None)
        except Exception as exc:
            wx.CallAfter(self._populate, [], str(exc))

    def _populate(self, opts: list[dict], err: str | None) -> None:
        if not self:
            return
        if err:
            self.status_lbl.SetLabel(_("main.status.error", error=err))
            return
        self.options = opts
        self._suppress_check = True
        try:
            self.list_ctrl.DeleteAllItems()
            for idx, opt in enumerate(opts):
                row = self.list_ctrl.InsertItem(idx, str(opt.get("title") or opt.get("playlist_id")))
                if opt.get("contains"):
                    self.list_ctrl.CheckItem(row, True)
        finally:
            self._suppress_check = False
        self.status_lbl.SetLabel(_("playlist.dlg_hint", title=self.video_title))
        if opts:
            self.list_ctrl.Select(0)
            self.list_ctrl.Focus(0)

    def _on_check_changed(self, idx: int, add: bool) -> None:
        if self._suppress_check or not (0 <= idx < len(self.options)):
            return
        opt = self.options[idx]
        pid = str(opt.get("playlist_id") or "")
        ptitle = str(opt.get("title") or pid)

        def _worker() -> None:
            try:
                self.auth.set_video_in_online_playlist(pid, self.video_id, add=add)
                key = "playlist.added_ok" if add else "playlist.removed_ok"
                wx.CallAfter(self._announce_edit, _(key, playlist=ptitle))
            except Exception as exc:
                wx.CallAfter(self._revert_check, idx, not add, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _announce_edit(self, msg: str) -> None:
        if not self:
            return
        self.status_lbl.SetLabel(msg)
        speaker.say(msg)

    def _revert_check(self, idx: int, prev_val: bool, err: str) -> None:
        if not self:
            return
        self._suppress_check = True
        try:
            if 0 <= idx < self.list_ctrl.GetItemCount():
                self.list_ctrl.CheckItem(idx, prev_val)
        finally:
            self._suppress_check = False
        wx.MessageBox(_("main.status.error", error=err), _("playlist.dlg_title"), wx.OK | wx.ICON_ERROR, self)

    def _on_create_playlist(self, _event: wx.CommandEvent) -> None:
        dlg = wx.Dialog(self, title=_("playlist.create_new"), size=(460, 210))
        p = wx.Panel(dlg)
        v = wx.BoxSizer(wx.VERTICAL)
        v.Add(wx.StaticText(p, label=_("playlist.name_label")), 0, wx.ALL, 8)
        name_txt = wx.TextCtrl(p)
        v.Add(name_txt, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 8)
        v.Add(wx.StaticText(p, label=_("playlist.privacy_label")), 0, wx.ALL, 8)
        priv_modes = [("PRIVATE", _("playlist.priv_private")), ("UNLISTED", _("playlist.priv_unlisted")), ("PUBLIC", _("playlist.priv_public"))]
        priv_choice = wx.Choice(p, choices=[lbl for _c, lbl in priv_modes])
        priv_choice.SetSelection(0)
        v.Add(priv_choice, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 8)
        btns = wx.BoxSizer(wx.HORIZONTAL)
        btns.AddStretchSpacer(1)
        btns.Add(wx.Button(p, wx.ID_OK, label=_("common.ok")), 0, wx.RIGHT, 8)
        btns.Add(wx.Button(p, wx.ID_CANCEL, label=_("common.cancel")), 0)
        v.Add(btns, 0, wx.ALL | wx.EXPAND, 10)
        p.SetSizer(v)
        apply_theme(dlg)
        dlg.CentreOnParent()
        name_txt.SetFocus()
        if dlg.ShowModal() == wx.ID_OK:
            new_title = name_txt.GetValue().strip()
            priv = priv_modes[priv_choice.GetSelection()][0]
            dlg.Destroy()
            if not new_title:
                return
            self.create_btn.Enable(False)

            def _worker() -> None:
                try:
                    pid = self.auth.create_online_playlist(new_title, privacy_status=priv, video_id=self.video_id)
                    wx.CallAfter(self._on_created, pid, new_title, None)
                except Exception as exc:
                    wx.CallAfter(self._on_created, "", new_title, str(exc))

            threading.Thread(target=_worker, daemon=True).start()
        else:
            dlg.Destroy()

    def _on_created(self, pid: str, title: str, err: str | None) -> None:
        if not self:
            return
        self.create_btn.Enable(True)
        if err:
            wx.MessageBox(_("main.status.error", error=err), _("playlist.create_new"), wx.OK | wx.ICON_ERROR, self)
            return
        self.options.append({"playlist_id": pid, "title": title, "contains": True})
        self._suppress_check = True
        try:
            row = self.list_ctrl.InsertItem(self.list_ctrl.GetItemCount(), title)
            self.list_ctrl.CheckItem(row, True)
            self.list_ctrl.Select(row)
            self.list_ctrl.Focus(row)
        finally:
            self._suppress_check = False
        msg = _("playlist.added_ok", playlist=title)
        self.status_lbl.SetLabel(msg)
        speaker.say(msg)


class AudioTrackDialog(wx.Dialog):
    """Accessible dialog to pick original or translated/dubbed YouTube audio track."""

    def __init__(self, parent: wx.Window, yt: YouTubeService, url: str, title: str) -> None:
        super().__init__(
            parent,
            title=_("audiotrack.title", title=title),
            size=(620, 400),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.yt = yt
        self.url = url
        self.tracks: list[dict] = []
        self.selected_format_id: str | None = None
        self.selected_label: str = ""

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        self.status_lbl = wx.StaticText(panel, label=_("batch.loading"))
        vbox.Add(self.status_lbl, 0, wx.ALL, 10)

        self.list_ctrl = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, _("audiotrack.col_lang"), width=180)
        self.list_ctrl.InsertColumn(1, _("audiotrack.col_note"), width=260)
        self.list_ctrl.InsertColumn(2, _("audiotrack.col_bitrate"), width=110)
        self.list_ctrl.SetName(_("audiotrack.title", title=title))
        vbox.Add(self.list_ctrl, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.ok_btn = wx.Button(panel, wx.ID_OK, label=_("audiotrack.play_btn"))
        self.ok_btn.Enable(False)
        close_btn = wx.Button(panel, wx.ID_CANCEL, label=_("common.cancel"))
        btn_row.Add(self.ok_btn, 0, wx.RIGHT, 8)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(close_btn, 0)
        vbox.Add(btn_row, 0, wx.ALL | wx.EXPAND, 10)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.ok_btn.SetDefault()

        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda _e: self._choose())
        self.ok_btn.Bind(wx.EVT_BUTTON, lambda _e: self._choose())
        self.list_ctrl.SetFocus()

        threading.Thread(target=self._load_worker, daemon=True).start()

    def _load_worker(self) -> None:
        try:
            tracks = self.yt.get_audio_tracks(self.url)
            wx.CallAfter(self._populate, tracks, None)
        except Exception as exc:
            wx.CallAfter(self._populate, [], str(exc))

    def _populate(self, tracks: list[dict], err: str | None) -> None:
        if not self:
            return
        if err:
            self.status_lbl.SetLabel(_("main.status.error", error=err))
            return
        self.tracks = tracks
        self.list_ctrl.DeleteAllItems()
        for idx, tr in enumerate(tracks):
            lang_lbl = str(tr.get("language") or "default")
            note_lbl = str(tr.get("note") or "")
            if tr.get("is_original") and "original" not in note_lbl.lower():
                note_lbl = f"{_('audiotrack.original_tag')} {note_lbl}".strip()
            abr = float(tr.get("abr") or 0.0)
            abr_lbl = f"{int(round(abr))} kbps" if abr > 0 else ""
            row = self.list_ctrl.InsertItem(idx, lang_lbl)
            self.list_ctrl.SetItem(row, 1, note_lbl or lang_lbl)
            self.list_ctrl.SetItem(row, 2, abr_lbl)
        self.status_lbl.SetLabel(_("main.status.found", count=len(tracks)))
        self.ok_btn.Enable(bool(tracks))
        if tracks:
            self.list_ctrl.Select(0)
            self.list_ctrl.Focus(0)

    def _choose(self) -> None:
        idx = self.list_ctrl.GetFirstSelected()
        if 0 <= idx < len(self.tracks):
            tr = self.tracks[idx]
            self.selected_format_id = str(tr.get("format_id") or "")
            self.selected_label = str(tr.get("note") or tr.get("language") or "")
            self.EndModal(wx.ID_OK)


def parse_time_str(raw: str) -> float:
    """Parse seconds from SS, MM:SS, or HH:MM:SS."""
    s = (raw or "").strip()
    if not s:
        raise ValueError("Empty time")
    parts = [float(p) for p in s.split(":")]
    if len(parts) == 1:
        return max(0.0, parts[0])
    if len(parts) == 2:
        return max(0.0, parts[0] * 60.0 + parts[1])
    if len(parts) == 3:
        return max(0.0, parts[0] * 3600.0 + parts[1] * 60.0 + parts[2])
    raise ValueError("Invalid time format")


class ChaptersDialog(wx.Dialog):
    """Accessible list of video chapters allowing direct timestamp navigation."""

    def __init__(self, parent: wx.Window, chapters: list[dict], title: str) -> None:
        super().__init__(
            parent,
            title=_("chapters.title", title=title),
            size=(560, 400),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.chapters = list(chapters or [])
        self.selected_start_sec: float | None = None

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        self.list_ctrl = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, _("chapters.col_time"), width=100)
        self.list_ctrl.InsertColumn(1, _("main.col.title"), width=400)
        for idx, ch in enumerate(self.chapters):
            sec = float(ch.get("start_time") or 0.0)
            ts = format_duration(sec) or "0:00"
            row = self.list_ctrl.InsertItem(idx, ts)
            self.list_ctrl.SetItem(row, 1, str(ch.get("title") or ts))
        vbox.Add(self.list_ctrl, 1, wx.ALL | wx.EXPAND, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        go_btn = wx.Button(panel, wx.ID_OK, label=_("chapters.go_btn"))
        cancel_btn = wx.Button(panel, wx.ID_CANCEL, label=_("common.cancel"))
        btns.Add(go_btn, 0, wx.RIGHT, 8)
        btns.AddStretchSpacer(1)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        go_btn.SetDefault()

        if self.chapters:
            self.list_ctrl.Select(0)
            self.list_ctrl.Focus(0)
        else:
            go_btn.Enable(False)

        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda _e: self._choose())
        go_btn.Bind(wx.EVT_BUTTON, lambda _e: self._choose())
        self.list_ctrl.SetFocus()

    def _choose(self) -> None:
        idx = self.list_ctrl.GetFirstSelected()
        if 0 <= idx < len(self.chapters):
            self.selected_start_sec = float(self.chapters[idx].get("start_time") or 0.0)
            self.EndModal(wx.ID_OK)


class SubtitlesDialog(wx.Dialog):
    """Accessible dialog to view, copy, or save video subtitles / captions."""

    def __init__(self, parent: wx.Window, yt: YouTubeService, url: str, title: str) -> None:
        super().__init__(
            parent,
            title=_("subs.title", title=title),
            size=(680, 500),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.yt = yt
        self.url = url
        self.tracks: list[dict] = []
        self.lines: list[tuple[str, str]] = []

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        self.status_lbl = wx.StaticText(panel, label=_("batch.loading"))
        vbox.Add(self.status_lbl, 0, wx.ALL, 8)

        top_row = wx.BoxSizer(wx.HORIZONTAL)
        top_row.Add(wx.StaticText(panel, label=_("audiotrack.col_lang")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.track_choice = wx.Choice(panel, choices=[])
        top_row.Add(self.track_choice, 1)
        vbox.Add(top_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        self.list_ctrl = wx.ListCtrl(panel, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, _("chapters.col_time"), width=90)
        self.list_ctrl.InsertColumn(1, _("main.col.title"), width=530)
        vbox.Add(self.list_ctrl, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.copy_btn = wx.Button(panel, label=_("details.copy_all"))
        self.save_btn = wx.Button(panel, label=_("subs.save_btn"))
        close_btn = wx.Button(panel, wx.ID_CLOSE, label=_("details.close"))
        self.copy_btn.Enable(False)
        self.save_btn.Enable(False)
        btns.Add(self.copy_btn, 0, wx.RIGHT, 8)
        btns.Add(self.save_btn, 0, wx.RIGHT, 8)
        btns.AddStretchSpacer(1)
        btns.Add(close_btn, 0)
        vbox.Add(btns, 0, wx.ALL | wx.EXPAND, 10)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        self.track_choice.Bind(wx.EVT_CHOICE, self._on_select_track)
        self.copy_btn.Bind(wx.EVT_BUTTON, self._on_copy)
        self.save_btn.Bind(wx.EVT_BUTTON, self._on_save)
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        self.list_ctrl.SetFocus()

        threading.Thread(target=self._load_tracks_worker, daemon=True).start()

    def _load_tracks_worker(self) -> None:
        try:
            tracks = self.yt.get_subtitles_list(self.url)
            wx.CallAfter(self._populate_tracks, tracks, None)
        except Exception as exc:
            wx.CallAfter(self._populate_tracks, [], str(exc))

    def _populate_tracks(self, tracks: list[dict], err: str | None) -> None:
        if not self:
            return
        if err:
            self.status_lbl.SetLabel(_("main.status.error", error=err))
            return
        self.tracks = tracks
        if not tracks:
            self.status_lbl.SetLabel(_("subs.none"))
            return
        labels = [
            f"{t['lang']} — {t['label']} ({_('subs.auto_tag') if t['is_auto'] else _('subs.manual_tag')})"
            for t in tracks
        ]
        self.track_choice.Set(labels)
        self.track_choice.SetSelection(0)
        self._load_selected_track(0)

    def _on_select_track(self, _e: wx.CommandEvent) -> None:
        idx = self.track_choice.GetSelection()
        if 0 <= idx < len(self.tracks):
            self._load_selected_track(idx)

    def _load_selected_track(self, idx: int) -> None:
        tr = self.tracks[idx]
        self.status_lbl.SetLabel(_("batch.loading"))
        self.list_ctrl.DeleteAllItems()
        self.copy_btn.Enable(False)
        self.save_btn.Enable(False)

        def _worker() -> None:
            try:
                rows = self.yt.fetch_subtitle_lines(tr["url"], ext=tr.get("ext", "vtt"))
                wx.CallAfter(self._populate_lines, rows, None)
            except Exception as exc:
                wx.CallAfter(self._populate_lines, [], str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _populate_lines(self, rows: list[tuple[str, str]], err: str | None) -> None:
        if not self:
            return
        if err:
            self.status_lbl.SetLabel(_("main.status.error", error=err))
            return
        self.lines = rows
        self.list_ctrl.DeleteAllItems()
        for i, (ts, text) in enumerate(rows):
            r = self.list_ctrl.InsertItem(i, ts)
            self.list_ctrl.SetItem(r, 1, text)
        self.status_lbl.SetLabel(_("main.status.found", count=len(rows)))
        has = bool(rows)
        self.copy_btn.Enable(has)
        self.save_btn.Enable(has)
        if has:
            self.list_ctrl.Select(0)
            self.list_ctrl.Focus(0)

    def _on_copy(self, _e: wx.CommandEvent) -> None:
        txt = "\r\n".join(f"[{ts}] {line}" for ts, line in self.lines)
        if copy_text_to_clipboard(txt):
            speaker.say(_("msg.copied"), category="actions")

    def _on_save(self, _e: wx.CommandEvent) -> None:
        with wx.FileDialog(
            self,
            message=_("subs.save_btn"),
            defaultFile="subtitles.txt",
            wildcard="Text file (*.txt)|*.txt|SubRip (*.srt)|*.srt",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            out_path = dlg.GetPath()
            if out_path.lower().endswith(".srt"):
                blocks = [f"{i}\n{ts} --> {ts}\n{txt}\n" for i, (ts, txt) in enumerate(self.lines, 1)]
                content = "\n".join(blocks)
            else:
                content = "\n".join(f"[{ts}] {txt}" for ts, txt in self.lines)
            with open(out_path, "w", encoding="utf-8") as fh:
                fh.write(content)
            speaker.say(_("subs.saved_ok"), category="actions")


class ClipDownloadDialog(wx.Dialog):
    """Accessible dialog to download a specific start..end clip of a video/audio."""

    def __init__(self, parent: wx.Window, title: str) -> None:
        super().__init__(parent, title=_("clip.title", title=title), size=(440, 250))
        self.start_sec = 0.0
        self.end_sec = 30.0
        self.mode = "audio"

        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        grid = wx.FlexGridSizer(cols=2, vgap=10, hgap=10)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(p, label=_("clip.start")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.start_txt = wx.TextCtrl(p, value="0:00")
        grid.Add(self.start_txt, 0, wx.EXPAND)

        grid.Add(wx.StaticText(p, label=_("clip.end")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.end_txt = wx.TextCtrl(p, value="1:00")
        grid.Add(self.end_txt, 0, wx.EXPAND)

        grid.Add(wx.StaticText(p, label=_("clip.format")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.mode_choice = wx.Choice(p, choices=[_("clip.audio"), _("clip.video")])
        self.mode_choice.SetSelection(0)
        grid.Add(self.mode_choice, 0, wx.EXPAND)

        vbox.Add(grid, 1, wx.ALL | wx.EXPAND, 12)
        btns = wx.BoxSizer(wx.HORIZONTAL)
        ok_btn = wx.Button(p, wx.ID_OK, label=_("common.ok"))
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        btns.AddStretchSpacer(1)
        btns.Add(ok_btn, 0, wx.RIGHT, 8)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)
        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        ok_btn.SetDefault()
        ok_btn.Bind(wx.EVT_BUTTON, self._on_ok)
        self.start_txt.SetFocus()

    def _on_ok(self, _e: wx.CommandEvent) -> None:
        try:
            s = parse_time_str(self.start_txt.GetValue())
            e = parse_time_str(self.end_txt.GetValue())
            if e <= s:
                raise ValueError(_("clip.invalid_range"))
        except Exception as exc:
            wx.MessageBox(str(exc), self.GetTitle(), wx.OK | wx.ICON_ERROR, self)
            return
        self.start_sec = s
        self.end_sec = e
        self.mode = "audio" if self.mode_choice.GetSelection() == 0 else "video"
        self.EndModal(wx.ID_OK)


class SleepTimerDialog(wx.Dialog):
    """Accessible dialog to set or cancel playback / app exit sleep timer."""

    def __init__(self, parent: wx.Window, active_remaining_sec: int = 0) -> None:
        super().__init__(parent, title=_("sleep.title"), size=(440, 230))
        self.minutes = 30
        self.action = "stop"  # stop | exit | cancel

        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        if active_remaining_sec > 0:
            lbl_txt = _("sleep.active_status", time=format_duration(active_remaining_sec) or "0:00")
        else:
            lbl_txt = _("sleep.prompt")
        vbox.Add(wx.StaticText(p, label=lbl_txt), 0, wx.ALL, 10)

        grid = wx.FlexGridSizer(cols=2, vgap=10, hgap=10)
        grid.AddGrowableCol(1, 1)
        grid.Add(wx.StaticText(p, label=_("sleep.minutes")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.min_spin = wx.SpinCtrl(p, min=1, max=480, initial=30)
        grid.Add(self.min_spin, 0)

        grid.Add(wx.StaticText(p, label=_("sleep.action")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.act_choice = wx.Choice(p, choices=[_("sleep.act_stop"), _("sleep.act_exit")])
        self.act_choice.SetSelection(0)
        grid.Add(self.act_choice, 0, wx.EXPAND)
        vbox.Add(grid, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 12)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        start_btn = wx.Button(p, wx.ID_OK, label=_("sleep.start_btn"))
        stop_timer_btn = wx.Button(p, label=_("sleep.cancel_timer_btn"))
        stop_timer_btn.Enable(active_remaining_sec > 0)
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        btns.Add(start_btn, 0, wx.RIGHT, 6)
        btns.Add(stop_timer_btn, 0, wx.RIGHT, 6)
        btns.AddStretchSpacer(1)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.ALL | wx.EXPAND, 12)
        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        start_btn.SetDefault()

        start_btn.Bind(wx.EVT_BUTTON, self._on_start)
        stop_timer_btn.Bind(wx.EVT_BUTTON, self._on_cancel_timer)
        self.min_spin.SetFocus()

    def _on_start(self, _e: wx.CommandEvent) -> None:
        self.minutes = self.min_spin.GetValue()
        self.action = "stop" if self.act_choice.GetSelection() == 0 else "exit"
        self.EndModal(wx.ID_OK)

    def _on_cancel_timer(self, _e: wx.CommandEvent) -> None:
        self.action = "cancel"
        self.EndModal(wx.ID_OK)


class SearchHistoryDialog(wx.Dialog):
    """Accessible dialog listing previous search queries."""

    def __init__(self, parent: wx.Window, queries: list[str], on_clear: Callable[[], None]) -> None:
        super().__init__(parent, title=_("search_hist.title"), size=(480, 360), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.queries = list(queries)
        self.selected_query = ""
        self._on_clear_cb = on_clear

        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        self.listbox = wx.ListBox(p, choices=self.queries)
        vbox.Add(self.listbox, 1, wx.ALL | wx.EXPAND, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        use_btn = wx.Button(p, wx.ID_OK, label=_("search_hist.use_btn"))
        clear_btn = wx.Button(p, label=_("search_hist.clear_btn"))
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        use_btn.Enable(bool(self.queries))
        clear_btn.Enable(bool(self.queries))
        btns.Add(use_btn, 0, wx.RIGHT, 6)
        btns.Add(clear_btn, 0, wx.RIGHT, 6)
        btns.AddStretchSpacer(1)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        use_btn.SetDefault()

        if self.queries:
            self.listbox.SetSelection(0)
        self.listbox.SetFocus()

        self.listbox.Bind(wx.EVT_LISTBOX_DCLICK, lambda _e: self._pick())
        use_btn.Bind(wx.EVT_BUTTON, lambda _e: self._pick())

        def _clear(_e) -> None:
            self._on_clear_cb()
            self.listbox.Clear()
            self.queries = []
            use_btn.Enable(False)
            clear_btn.Enable(False)

        clear_btn.Bind(wx.EVT_BUTTON, _clear)

    def _pick(self) -> None:
        idx = self.listbox.GetSelection()
        if 0 <= idx < len(self.queries):
            self.selected_query = self.queries[idx]
            self.EndModal(wx.ID_OK)


EQ_PRESET_CODES: tuple[str, ...] = (
    "flat",
    "speech",
    "bass_boost",
    "treble",
    "podcast",
    "music",
    "night",
    "custom",
)


class EqualizerDialog(wx.Dialog):
    """NVDA/JAWS-accessible 10-band graphic equalizer & volume normalization dialog with live preview."""

    def __init__(
        self,
        parent: wx.Window | None,
        preset: str = "flat",
        bands: list[int] | None = None,
        normalize: bool = False,
        player: Any | None = None,
    ) -> None:
        from app.config import EQ_BANDS, EQ_PRESETS

        super().__init__(
            parent,
            title=_("eq.title"),
            size=(600, 430),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self._eq_bands = EQ_BANDS
        self._eq_presets = EQ_PRESETS
        self._player = player
        self._orig_preset = preset if preset in EQ_PRESET_CODES else "flat"
        self._orig_bands = list((bands or [0] * len(EQ_BANDS))[: len(EQ_BANDS)])
        while len(self._orig_bands) < len(EQ_BANDS):
            self._orig_bands.append(0)
        self._orig_normalize = bool(normalize)

        self.preset: str = self._orig_preset
        self.bands: list[int] = (
            list(self._orig_bands)
            if self.preset == "custom"
            else list(EQ_PRESETS.get(self.preset, EQ_PRESETS["flat"]))
        )
        self.normalize: bool = self._orig_normalize
        self._suppress_spin = False

        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        top_row = wx.BoxSizer(wx.HORIZONTAL)
        top_row.Add(wx.StaticText(p, label=_("eq.preset_label")), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        self.preset_choice = wx.Choice(p, choices=[_(f"eq.preset.{c}") for c in EQ_PRESET_CODES])
        self.preset_choice.SetSelection(EQ_PRESET_CODES.index(self.preset))
        top_row.Add(self.preset_choice, 1)
        vbox.Add(top_row, 0, wx.ALL | wx.EXPAND, 12)

        grid = wx.FlexGridSizer(cols=4, vgap=10, hgap=12)
        grid.AddGrowableCol(1, 1)
        grid.AddGrowableCol(3, 1)
        self.band_spins: list[wx.SpinCtrl] = []
        for idx, freq in enumerate(EQ_BANDS):
            freq_lbl = f"{freq // 1000} kHz" if freq >= 1000 else f"{freq} Hz"
            lbl = wx.StaticText(p, label=_("eq.band_label", freq=freq_lbl))
            init_g = max(-12, min(12, int(self.bands[idx])))
            spin = wx.SpinCtrl(p, min=-12, max=12, initial=init_g)
            spin.SetName(_("eq.band_label", freq=freq_lbl))
            grid.Add(lbl, 0, wx.ALIGN_CENTER_VERTICAL)
            grid.Add(spin, 0, wx.EXPAND)
            self.band_spins.append(spin)
        vbox.Add(grid, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 12)

        self.normalize_cb = wx.CheckBox(p, label=_("eq.normalize"))
        self.normalize_cb.SetValue(self.normalize)
        vbox.Add(self.normalize_cb, 0, wx.ALL, 12)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        reset_btn = wx.Button(p, label=_("eq.reset_btn"))
        ok_btn = wx.Button(p, wx.ID_OK, label=_("common.save"))
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        btns.Add(reset_btn, 0, wx.RIGHT, 8)
        btns.AddStretchSpacer(1)
        btns.Add(ok_btn, 0, wx.RIGHT, 8)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        ok_btn.SetDefault()

        self.preset_choice.Bind(wx.EVT_CHOICE, self._on_preset_changed)
        for spin in self.band_spins:
            spin.Bind(wx.EVT_SPINCTRL, self._on_band_changed)
            spin.Bind(wx.EVT_TEXT, self._on_band_changed)
        self.normalize_cb.Bind(wx.EVT_CHECKBOX, self._on_norm_changed)
        reset_btn.Bind(wx.EVT_BUTTON, self._on_reset)
        ok_btn.Bind(wx.EVT_BUTTON, self._on_save)
        cancel_btn.Bind(wx.EVT_BUTTON, self._on_cancel)
        self.Bind(wx.EVT_CLOSE, self._on_window_close)

        self.preset_choice.SetFocus()

    def _preview(self) -> None:
        if self._player is not None and hasattr(self._player, "apply_audio_effects"):
            self._player.apply_audio_effects(self.preset, self.bands, self.normalize)

    def _on_preset_changed(self, _e: wx.CommandEvent) -> None:
        idx = self.preset_choice.GetSelection()
        if not (0 <= idx < len(EQ_PRESET_CODES)):
            return
        self.preset = EQ_PRESET_CODES[idx]
        if self.preset != "custom":
            gains = list(self._eq_presets.get(self.preset, self._eq_presets["flat"]))
            self._suppress_spin = True
            try:
                for i, sp in enumerate(self.band_spins):
                    sp.SetValue(gains[i])
            finally:
                self._suppress_spin = False
            self.bands = gains
        self._preview()

    def _on_band_changed(self, _e: wx.Event) -> None:
        if self._suppress_spin:
            return
        self.bands = [max(-12, min(12, sp.GetValue())) for sp in self.band_spins]
        self.preset = "custom"
        self.preset_choice.SetSelection(EQ_PRESET_CODES.index("custom"))
        self._preview()

    def _on_norm_changed(self, _e: wx.CommandEvent) -> None:
        self.normalize = bool(self.normalize_cb.GetValue())
        self._preview()

    def _on_reset(self, _e: wx.CommandEvent) -> None:
        self.preset = "flat"
        self.bands = [0] * len(self._eq_bands)
        self.normalize = False
        self._suppress_spin = True
        try:
            self.preset_choice.SetSelection(EQ_PRESET_CODES.index("flat"))
            for sp in self.band_spins:
                sp.SetValue(0)
            self.normalize_cb.SetValue(False)
        finally:
            self._suppress_spin = False
        self._preview()
        speaker.say(_("eq.reset_done"), category="player")

    def _on_save(self, _e: wx.CommandEvent) -> None:
        self.bands = [max(-12, min(12, sp.GetValue())) for sp in self.band_spins]
        self.normalize = bool(self.normalize_cb.GetValue())
        self.EndModal(wx.ID_OK)

    def _restore_original(self) -> None:
        if self._player is not None and hasattr(self._player, "apply_audio_effects"):
            self._player.apply_audio_effects(self._orig_preset, self._orig_bands, self._orig_normalize)

    def _on_cancel(self, _e: wx.CommandEvent) -> None:
        self._restore_original()
        self.EndModal(wx.ID_CANCEL)

    def _on_window_close(self, event: wx.CloseEvent) -> None:
        self._restore_original()
        event.Skip()


class GoToTimeDialog(wx.Dialog):
    """Accessible dialog allowing the user to jump directly to HH:MM:SS or minutes."""

    def __init__(self, parent: wx.Window | None, current_sec: float = 0.0, duration_sec: float = 0.0) -> None:
        super().__init__(parent, title=_("goto.title"), size=(400, 190))
        self.target_sec: float = 0.0
        self._duration_sec = max(0.0, float(duration_sec or 0.0))

        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        total_s = format_duration(self._duration_sec) or "?"
        cur_s = format_duration(current_sec) or "0:00"
        vbox.Add(wx.StaticText(p, label=_("goto.prompt", total=total_s)), 0, wx.ALL, 10)
        self.time_txt = wx.TextCtrl(p, value=cur_s, style=wx.TE_PROCESS_ENTER)
        vbox.Add(self.time_txt, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        ok_btn = wx.Button(p, wx.ID_OK, label=_("goto.go_btn"))
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        btns.AddStretchSpacer(1)
        btns.Add(ok_btn, 0, wx.RIGHT, 8)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        ok_btn.SetDefault()

        ok_btn.Bind(wx.EVT_BUTTON, self._on_ok)
        self.time_txt.Bind(wx.EVT_TEXT_ENTER, self._on_ok)
        self.time_txt.SelectAll()
        self.time_txt.SetFocus()

    def _on_ok(self, _e: wx.CommandEvent) -> None:
        try:
            sec = parse_time_str(self.time_txt.GetValue())
            if self._duration_sec > 0 and sec > self._duration_sec:
                sec = self._duration_sec
        except Exception as exc:
            wx.MessageBox(str(exc), self.GetTitle(), wx.OK | wx.ICON_ERROR, self)
            return
        self.target_sec = max(0.0, sec)
        self.EndModal(wx.ID_OK)


class BookmarksDialog(wx.Dialog):
    """Accessible list of saved video timestamp bookmarks."""

    def __init__(self, parent: wx.Window | None, auth) -> None:
        super().__init__(
            parent,
            title=_("bookmarks.title"),
            size=(680, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.auth = auth
        self.selected_bookmark: dict[str, Any] | None = None
        self._items: list[dict[str, Any]] = []

        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        self.list_ctrl = wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.InsertColumn(0, _("main.col.title"), width=260)
        self.list_ctrl.InsertColumn(1, _("chapters.col_time"), width=80)
        self.list_ctrl.InsertColumn(2, _("bookmarks.col_note"), width=180)
        self.list_ctrl.InsertColumn(3, _("main.col.channel"), width=120)
        vbox.Add(self.list_ctrl, 1, wx.ALL | wx.EXPAND, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        self.go_btn = wx.Button(p, wx.ID_OK, label=_("bookmarks.go_btn"))
        self.del_btn = wx.Button(p, label=_("bookmarks.delete_btn"))
        close_btn = wx.Button(p, wx.ID_CANCEL, label=_("details.close"))
        btns.Add(self.go_btn, 0, wx.RIGHT, 8)
        btns.Add(self.del_btn, 0, wx.RIGHT, 8)
        btns.AddStretchSpacer(1)
        btns.Add(close_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)
        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.go_btn.SetDefault()

        self._refresh()
        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda _e: self._on_go())
        self.go_btn.Bind(wx.EVT_BUTTON, lambda _e: self._on_go())
        self.del_btn.Bind(wx.EVT_BUTTON, self._on_delete)
        self.list_ctrl.SetFocus()

    def _refresh(self, select_idx: int = 0) -> None:
        self._items = self.auth.get_bookmarks()
        self.list_ctrl.DeleteAllItems()
        for idx, bm in enumerate(self._items):
            r = self.list_ctrl.InsertItem(idx, str(bm.get("title") or ""))
            self.list_ctrl.SetItem(r, 1, str(bm.get("time_str") or "0:00"))
            self.list_ctrl.SetItem(r, 2, str(bm.get("note") or ""))
            self.list_ctrl.SetItem(r, 3, str(bm.get("channel") or ""))
        has = bool(self._items)
        self.go_btn.Enable(has)
        self.del_btn.Enable(has)
        if has:
            target = max(0, min(select_idx, len(self._items) - 1))
            self.list_ctrl.Select(target)
            self.list_ctrl.Focus(target)

    def _on_go(self) -> None:
        idx = self.list_ctrl.GetFirstSelected()
        if 0 <= idx < len(self._items):
            self.selected_bookmark = self._items[idx]
            self.EndModal(wx.ID_OK)

    def _on_delete(self, _e: wx.CommandEvent) -> None:
        idx = self.list_ctrl.GetFirstSelected()
        if 0 <= idx < len(self._items) and self.auth.remove_bookmark(idx):
            speaker.say(_("bookmarks.deleted"), category="actions")
            self._refresh(min(idx, max(0, len(self._items) - 2)))


YTM_SEARCH_MODES: list[tuple[str, str]] = [
    ("songs", "ytm.mode.songs"),
    ("albums", "ytm.mode.albums"),
    ("artists", "ytm.mode.artists"),
    ("playlists", "ytm.mode.playlists"),
    ("podcast", "ytm.mode.podcasts"),
]


class YouTubeMusicSearchDialog(wx.Dialog):
    """Accessible dialog for searching YouTube Music tracks, albums, artists, playlists, and podcasts."""

    def __init__(self, parent: wx.Window, initial_query: str = "", initial_mode: str = "songs") -> None:
        super().__init__(
            parent,
            title=_("ytm.search_title"),
            size=(480, 210),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.query_value: str = initial_query
        self.mode_value: str = initial_mode

        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        grid = wx.FlexGridSizer(cols=2, vgap=10, hgap=10)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(p, label=_("ytm.search_query_label")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.query_txt = wx.TextCtrl(p, value=initial_query, style=wx.TE_PROCESS_ENTER)
        grid.Add(self.query_txt, 1, wx.EXPAND)

        grid.Add(wx.StaticText(p, label=_("ytm.search_mode_label")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.mode_choice = wx.Choice(p, choices=[_(k) for _c, k in YTM_SEARCH_MODES])
        sel = next((i for i, (c, _k) in enumerate(YTM_SEARCH_MODES) if c == initial_mode), 0)
        self.mode_choice.SetSelection(sel)
        grid.Add(self.mode_choice, 1, wx.EXPAND)

        vbox.Add(grid, 0, wx.ALL | wx.EXPAND, 14)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        btns.AddStretchSpacer(1)
        search_btn = wx.Button(p, wx.ID_OK, label=_("main.search_btn"))
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        search_btn.SetDefault()
        btns.Add(search_btn, 0, wx.RIGHT, 8)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 14)

        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()

        self.query_txt.Bind(wx.EVT_TEXT_ENTER, self._on_ok)
        search_btn.Bind(wx.EVT_BUTTON, self._on_ok)
        self.query_txt.SetFocus()

    def _on_ok(self, _e: wx.CommandEvent) -> None:
        q = self.query_txt.GetValue().strip()
        if not q:
            return
        idx = self.mode_choice.GetSelection()
        self.query_value = q
        self.mode_value = YTM_SEARCH_MODES[idx][0] if 0 <= idx < len(YTM_SEARCH_MODES) else "songs"
        self.EndModal(wx.ID_OK)


YTM_COUNTRY_CHOICES: list[tuple[str, str]] = [
    ("AUTO", "Automatic (System / YouTube default)"),
    ("RU", "Russia"),
    ("TR", "Turkey"),
    ("AZ", "Azerbaijan"),
    ("US", "United States"),
    ("GB", "United Kingdom"),
    ("DE", "Germany"),
    ("FR", "France"),
    ("ES", "Spain"),
    ("UA", "Ukraine"),
    ("BY", "Belarus"),
    ("KZ", "Kazakhstan"),
    ("GE", "Georgia"),
    ("DZ", "Algeria"),
    ("AR", "Argentina"),
    ("AU", "Australia"),
    ("AT", "Austria"),
    ("BH", "Bahrain"),
    ("BD", "Bangladesh"),
    ("BE", "Belgium"),
    ("BO", "Bolivia"),
    ("BA", "Bosnia & Herzegovina"),
    ("BR", "Brazil"),
    ("BG", "Bulgaria"),
    ("KH", "Cambodia"),
    ("CL", "Chile"),
    ("CO", "Colombia"),
    ("CR", "Costa Rica"),
    ("HR", "Croatia"),
    ("CY", "Cyprus"),
    ("CZ", "Czech Republic"),
    ("DK", "Denmark"),
    ("DO", "Dominican Republic"),
    ("EC", "Ecuador"),
    ("EG", "Egypt"),
    ("SV", "El Salvador"),
    ("EE", "Estonia"),
    ("FI", "Finland"),
    ("GH", "Ghana"),
    ("GR", "Greece"),
    ("GT", "Guatemala"),
    ("HN", "Honduras"),
    ("HK", "Hong Kong"),
    ("HU", "Hungary"),
    ("IS", "Iceland"),
    ("IN", "India"),
    ("ID", "Indonesia"),
    ("IQ", "Iraq"),
    ("IE", "Ireland"),
    ("IL", "Israel"),
    ("IT", "Italy"),
    ("JM", "Jamaica"),
    ("JP", "Japan"),
    ("JO", "Jordan"),
    ("KE", "Kenya"),
    ("KR", "South Korea"),
    ("KW", "Kuwait"),
    ("LA", "Laos"),
    ("LV", "Latvia"),
    ("LB", "Lebanon"),
    ("LY", "Libya"),
    ("LI", "Liechtenstein"),
    ("LT", "Lithuania"),
    ("LU", "Luxembourg"),
    ("MY", "Malaysia"),
    ("MT", "Malta"),
    ("MX", "Mexico"),
    ("MA", "Morocco"),
    ("NP", "Nepal"),
    ("NL", "Netherlands"),
    ("NZ", "New Zealand"),
    ("NI", "Nicaragua"),
    ("NG", "Nigeria"),
    ("MK", "North Macedonia"),
    ("NO", "Norway"),
    ("OM", "Oman"),
    ("PK", "Pakistan"),
    ("PA", "Panama"),
    ("PG", "Papua New Guinea"),
    ("PY", "Paraguay"),
    ("PE", "Peru"),
    ("PH", "Philippines"),
    ("PL", "Poland"),
    ("PT", "Portugal"),
    ("PR", "Puerto Rico"),
    ("QA", "Qatar"),
    ("RO", "Romania"),
    ("SA", "Saudi Arabia"),
    ("SN", "Senegal"),
    ("RS", "Serbia"),
    ("SG", "Singapore"),
    ("SK", "Slovakia"),
    ("SI", "Slovenia"),
    ("ZA", "South Africa"),
    ("LK", "Sri Lanka"),
    ("SE", "Sweden"),
    ("CH", "Switzerland"),
    ("TW", "Taiwan"),
    ("TZ", "Tanzania"),
    ("TH", "Thailand"),
    ("TN", "Tunisia"),
    ("UG", "Uganda"),
    ("AE", "United Arab Emirates"),
    ("UY", "Uruguay"),
    ("VE", "Venezuela"),
    ("VN", "Vietnam"),
    ("YE", "Yemen"),
    ("ZW", "Zimbabwe"),
]


def format_ytm_country_label(code: str, fallback_name: str = "") -> str:
    key = f"settings.ytm_country.{code.lower()}"
    loc = _(key)
    if loc != key:
        return loc
    name = fallback_name or dict(YTM_COUNTRY_CHOICES).get(code, code)
    return name if code == "AUTO" else f"{name} ({code})"


class YtmCountriesDialog(wx.Dialog):
    """Accessible checkbox dialog to select one or multiple countries for YouTube Music recommendations."""

    def __init__(self, parent: wx.Window, selected_codes: list[str] | None = None) -> None:
        super().__init__(
            parent,
            title=_("settings.ytm_countries_title"),
            size=(440, 460),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        codes = [str(c).upper() for c in (selected_codes or ["AUTO"]) if c]
        if not codes:
            codes = ["AUTO"]
        self.selected_codes: list[str] = codes

        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        hint = wx.StaticText(p, label=_("settings.ytm_countries_hint"))
        hint.Wrap(400)
        vbox.Add(hint, 0, wx.ALL, 10)

        self.list_ctrl = wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.list_ctrl.EnableCheckBoxes(True)
        self.list_ctrl.InsertColumn(0, _("settings.ytm_countries_col"), width=370)
        for idx, (code, en_name) in enumerate(YTM_COUNTRY_CHOICES):
            row = self.list_ctrl.InsertItem(idx, format_ytm_country_label(code, en_name))
            if code in codes:
                self.list_ctrl.CheckItem(row, True)
        if self.list_ctrl.GetItemCount() > 0:
            self.list_ctrl.Select(0)
            self.list_ctrl.Focus(0)
        vbox.Add(self.list_ctrl, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        btns.AddStretchSpacer(1)
        ok_btn = wx.Button(p, wx.ID_OK, label=_("common.ok"))
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        ok_btn.SetDefault()
        btns.Add(ok_btn, 0, wx.RIGHT, 8)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()

        self.list_ctrl.Bind(wx.EVT_LIST_ITEM_CHECKED, self._on_check_changed)
        ok_btn.Bind(wx.EVT_BUTTON, self._on_ok)
        self.list_ctrl.SetFocus()

    def _on_check_changed(self, evt: wx.ListEvent) -> None:
        idx = evt.GetIndex()
        if idx == 0:
            for i in range(1, len(YTM_COUNTRY_CHOICES)):
                if self.list_ctrl.IsItemChecked(i):
                    self.list_ctrl.CheckItem(i, False)
        elif idx > 0 and self.list_ctrl.IsItemChecked(0):
            self.list_ctrl.CheckItem(0, False)

    def _on_ok(self, _e: wx.CommandEvent) -> None:
        picked: list[str] = []
        for idx, (code, _lbl) in enumerate(YTM_COUNTRY_CHOICES):
            if self.list_ctrl.IsItemChecked(idx) and code != "AUTO":
                picked.append(code)
        self.selected_codes = picked if picked else ["AUTO"]
        self.EndModal(wx.ID_OK)


class PlaylistPrivacyDialog(wx.Dialog):
    """Accessible dialog to update privacy level and optional description for an owned playlist."""

    PRIVACY_CODES = ("PRIVATE", "UNLISTED", "PUBLIC")

    def __init__(self, parent: wx.Window, title: str, initial_privacy: str = "PRIVATE") -> None:
        super().__init__(
            parent,
            title=_("playlist.edit_privacy_title", title=title),
            size=(440, 270),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        vbox.Add(wx.StaticText(p, label=_("playlist.privacy_label")), 0, wx.LEFT | wx.TOP | wx.RIGHT, 12)
        labels = [_("playlist.priv_private"), _("playlist.priv_unlisted"), _("playlist.priv_public")]
        self.privacy_choice = wx.Choice(p, choices=labels)
        init_upper = str(initial_privacy or "PRIVATE").upper()
        sel = self.PRIVACY_CODES.index(init_upper) if init_upper in self.PRIVACY_CODES else 0
        self.privacy_choice.SetSelection(sel)
        vbox.Add(self.privacy_choice, 0, wx.ALL | wx.EXPAND, 12)

        vbox.Add(wx.StaticText(p, label=_("playlist.description_label")), 0, wx.LEFT | wx.RIGHT, 12)
        self.desc_txt = wx.TextCtrl(p, value="", size=(-1, 75), style=wx.TE_MULTILINE)
        vbox.Add(self.desc_txt, 1, wx.ALL | wx.EXPAND, 12)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        btns.AddStretchSpacer(1)
        ok_btn = wx.Button(p, wx.ID_OK, label=_("common.save"))
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        ok_btn.SetDefault()
        btns.Add(ok_btn, 0, wx.RIGHT, 8)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.privacy_choice.SetFocus()

    def get_values(self) -> tuple[str, str]:
        idx = self.privacy_choice.GetSelection()
        priv = self.PRIVACY_CODES[idx] if 0 <= idx < len(self.PRIVACY_CODES) else "PRIVATE"
        return priv, self.desc_txt.GetValue().strip()


class LyricsDialog(wx.Dialog):
    """Accessible dialog to display song lyrics from YouTube Music."""

    def __init__(self, parent: wx.Window, yt: YouTubeService, url: str, title: str, auth_client=None) -> None:
        super().__init__(
            parent,
            title=_("ytm.lyrics_title", title=title),
            size=(580, 480),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        self.text_ctrl = wx.TextCtrl(
            p,
            value=_("batch.loading"),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2,
        )
        self.text_ctrl.SetName(_("ytm.lyrics_title", title=title))
        vbox.Add(self.text_ctrl, 1, wx.ALL | wx.EXPAND, 12)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        copy_btn = wx.Button(p, label=_("details.copy_all"))
        close_btn = wx.Button(p, wx.ID_CLOSE, label=_("details.close"))
        btns.Add(copy_btn, 0)
        btns.AddStretchSpacer(1)
        btns.Add(close_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 12)

        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        copy_btn.Bind(wx.EVT_BUTTON, lambda _e: copy_text_to_clipboard(self.text_ctrl.GetValue()))
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        self.text_ctrl.SetFocus()

        def _worker() -> None:
            try:
                txt, footer = yt.fetch_ytm_lyrics(url, auth_client=auth_client)
                body = f"{txt}\r\n\r\n{footer}".strip() if txt else _("ytm.lyrics_unavailable")
            except Exception as exc:
                body = str(exc)
            wx.CallAfter(self._apply_lyrics, body)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_lyrics(self, body: str) -> None:
        if not self:
            return
        self.text_ctrl.SetValue(body.replace("\n", "\r\n"))
        self.text_ctrl.SetInsertionPoint(0)
        speaker.say(_("ytm.lyrics_loaded"), category="actions")


class SearchFiltersDialog(wx.Dialog):
    """Accessible server-side YouTube search filter dialog (Sort, Upload Date, Duration)."""

    SORT_CODES = ("relevance", "date", "views", "rating")
    DATE_CODES = ("any", "hour", "today", "week", "month", "year")
    DUR_CODES = ("any", "short", "medium", "long")

    def __init__(self, parent: wx.Window, current_filters: dict[str, str] | None = None) -> None:
        super().__init__(
            parent,
            title=_("search.filters_title"),
            size=(440, 260),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        cur = current_filters or {}
        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        grid = wx.FlexGridSizer(cols=2, vgap=10, hgap=10)
        grid.AddGrowableCol(1, 1)

        grid.Add(wx.StaticText(p, label=_("search.filter_sort_label")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.sort_choice = wx.Choice(p, choices=[_(f"search.filter_sort.{c}") for c in self.SORT_CODES])
        s_val = str(cur.get("sort_by") or "relevance").lower()
        self.sort_choice.SetSelection(self.SORT_CODES.index(s_val) if s_val in self.SORT_CODES else 0)
        grid.Add(self.sort_choice, 1, wx.EXPAND)

        grid.Add(wx.StaticText(p, label=_("search.filter_date_label")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.date_choice = wx.Choice(p, choices=[_(f"search.filter_date.{c}") for c in self.DATE_CODES])
        d_val = str(cur.get("upload_date") or "any").lower()
        self.date_choice.SetSelection(self.DATE_CODES.index(d_val) if d_val in self.DATE_CODES else 0)
        grid.Add(self.date_choice, 1, wx.EXPAND)

        grid.Add(wx.StaticText(p, label=_("search.filter_dur_label")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.dur_choice = wx.Choice(p, choices=[_(f"search.filter_dur.{c}") for c in self.DUR_CODES])
        du_val = str(cur.get("duration") or "any").lower()
        self.dur_choice.SetSelection(self.DUR_CODES.index(du_val) if du_val in self.DUR_CODES else 0)
        grid.Add(self.dur_choice, 1, wx.EXPAND)

        vbox.Add(grid, 0, wx.ALL | wx.EXPAND, 14)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        reset_btn = wx.Button(p, label=_("search.filters_reset"))
        ok_btn = wx.Button(p, wx.ID_OK, label=_("common.save"))
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        ok_btn.SetDefault()
        btns.Add(reset_btn, 0)
        btns.AddStretchSpacer(1)
        btns.Add(ok_btn, 0, wx.RIGHT, 8)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 14)

        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()

        def _on_reset(_e: wx.CommandEvent) -> None:
            self.sort_choice.SetSelection(0)
            self.date_choice.SetSelection(0)
            self.dur_choice.SetSelection(0)

        reset_btn.Bind(wx.EVT_BUTTON, _on_reset)
        self.sort_choice.SetFocus()

    def get_filters(self) -> dict[str, str]:
        return {
            "sort_by": self.SORT_CODES[max(0, self.sort_choice.GetSelection())],
            "upload_date": self.DATE_CODES[max(0, self.date_choice.GetSelection())],
            "duration": self.DUR_CODES[max(0, self.dur_choice.GetSelection())],
        }


class YtmMoodsDialog(wx.Dialog):
    """Accessible dialog for choosing a YouTube Music Mood / Genre category."""

    def __init__(self, parent: wx.Window, yt: YouTubeService, auth_client=None) -> None:
        super().__init__(
            parent,
            title=_("menu.ytm.moods"),
            size=(460, 420),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.categories: list[tuple[str, str, str]] = []
        self.selected: tuple[str, str, str] | None = None

        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        self.status_lbl = wx.StaticText(p, label=_("batch.loading"))
        vbox.Add(self.status_lbl, 0, wx.ALL, 10)

        self.listbox = wx.ListBox(p, style=wx.LB_SINGLE)
        self.listbox.SetName(_("menu.ytm.moods"))
        vbox.Add(self.listbox, 1, wx.LEFT | wx.RIGHT | wx.EXPAND, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        btns.AddStretchSpacer(1)
        self.open_btn = wx.Button(p, wx.ID_OK, label=_("openurl.open_btn"))
        self.open_btn.Disable()
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        self.open_btn.SetDefault()
        btns.Add(self.open_btn, 0, wx.RIGHT, 8)
        btns.Add(cancel_btn, 0)
        vbox.Add(btns, 0, wx.ALL | wx.EXPAND, 10)

        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()

        self.listbox.Bind(wx.EVT_LISTBOX_DCLICK, lambda _e: self._on_pick())
        self.open_btn.Bind(wx.EVT_BUTTON, lambda _e: self._on_pick())

        def _worker() -> None:
            try:
                cats = yt.fetch_ytm_moods_categories(auth_client=auth_client)
                wx.CallAfter(self._on_loaded, cats, None)
            except Exception as exc:
                wx.CallAfter(self._on_loaded, [], str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_loaded(self, cats: list[tuple[str, str, str]], err: str | None) -> None:
        if not self:
            return
        if err:
            self.status_lbl.SetLabel(err)
            return
        self.categories = cats
        self.listbox.Clear()
        for lbl, _bid, _prms in cats:
            self.listbox.Append(lbl)
        if cats:
            self.listbox.SetSelection(0)
            self.open_btn.Enable()
            self.status_lbl.SetLabel(_("main.status.found", count=len(cats)))
            self.listbox.SetFocus()
        else:
            self.status_lbl.SetLabel(_("batch.empty"))

    def _on_pick(self) -> None:
        sel = self.listbox.GetSelection()
        if 0 <= sel < len(self.categories):
            self.selected = self.categories[sel]
            self.EndModal(wx.ID_OK)
