from __future__ import annotations

from typing import TYPE_CHECKING, Any

import wx

from app.i18n import _

if TYPE_CHECKING:
    from app.ui.main_frame import MainFrame
    from app.youtube_service import VideoItem


class NoFocusVideoSurface(wx.Window):
    """Non-focusable video display surface so Tab never lands on an empty panel."""

    def AcceptsFocus(self) -> bool:
        return False

    def AcceptsFocusFromKeyboard(self) -> bool:
        return False


class CollapsibleActionPanel(wx.Panel):
    """Toolbar panel excluded from keyboard Tab navigation while hidden."""

    def AcceptsFocusFromKeyboard(self) -> bool:
        return bool(self.IsShown() and self.IsEnabled())


class CollapsibleButton(wx.Button):
    """Button excluded from keyboard Tab navigation while hidden."""

    def AcceptsFocusFromKeyboard(self) -> bool:
        return bool(self.IsShown() and self.IsEnabled())


class SearchListTab(wx.Panel):
    """Independent workspace tab owning its own search bar, filters, results list, history, and mark mode."""

    def __init__(
        self,
        parent: wx.Window,
        frame: "MainFrame",
        tab_key: str,
        type_choices: list[tuple[str, str]],
    ) -> None:
        super().__init__(parent)
        self.frame = frame
        self.tab_key = tab_key
        self.type_choices = list(type_choices)

        self.results: list[VideoItem] = []
        self._raw_results: list[VideoItem] = []
        self._history: list[tuple[list[VideoItem], int, dict[str, Any] | None, int, bool]] = []
        self._sort_mode: str = "default"
        self._sort_reverse: bool = False
        self._filter_query: str = ""
        self._search_filters: dict[str, str] = {"sort_by": "relevance", "upload_date": "any", "duration": "any"}
        self._paging_source: dict[str, Any] | None = None
        self._next_start: int = 1
        self._has_more: bool = False
        self._paging_seq: int = 0
        self._marked_indices: set[int] = set()
        self._mark_mode: bool = False
        self._suppress_mark_events: bool = False
        self._autoplay_after_load: bool = False
        self._auto_loading_more: bool = False

        self._build_controls()

    def _build_controls(self) -> None:
        vbox = wx.BoxSizer(wx.VERTICAL)

        search_row = wx.BoxSizer(wx.HORIZONTAL)
        lbl_key = "ytm.search_query_label" if self.tab_key == "ytm" else "main.search_label"
        self.search_lbl = wx.StaticText(self, label=_(lbl_key))
        self.search_ctrl = wx.TextCtrl(self, style=wx.TE_PROCESS_ENTER)
        hint_key = "ytm.search_placeholder" if self.tab_key == "ytm" else "main.search_placeholder"
        self.search_ctrl.SetHint(_(hint_key))
        self.search_ctrl.SetName(_(lbl_key))

        self.search_type_choice = wx.Choice(
            self,
            choices=[_(k) for _code, k in self.type_choices],
        )
        self.search_type_choice.SetSelection(0)
        type_lbl_key = "ytm.search_mode_label" if self.tab_key == "ytm" else "main.search_type_label"
        self.search_type_choice.SetName(_(type_lbl_key))

        self.filters_btn: wx.Button | None = None
        if self.tab_key == "yt":
            self.filters_btn = wx.Button(self, label=_("search.filters_btn"))

        self.search_btn = wx.Button(self, label=_("main.search_btn"))

        search_row.Add(self.search_lbl, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        search_row.Add(self.search_ctrl, 1, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        search_row.Add(self.search_type_choice, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        if self.filters_btn is not None:
            search_row.Add(self.filters_btn, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        search_row.Add(self.search_btn, 0)
        vbox.Add(search_row, 0, wx.ALL | wx.EXPAND, 8)

        self.results_lbl = wx.StaticText(self, label=_("main.results_label"))
        vbox.Add(self.results_lbl, 0, wx.LEFT | wx.RIGHT, 8)

        self.results_list = wx.ListCtrl(self, style=wx.LC_REPORT | wx.LC_SINGLE_SEL)
        self.results_list.SetName(_("main.results_label"))
        self.results_list.InsertColumn(0, _("main.col.title"), width=420)
        self.results_list.InsertColumn(1, _("main.col.channel"), width=200)
        self.results_list.InsertColumn(2, _("main.col.duration"), width=100)
        self.results_list.InsertColumn(3, _("main.col.published"), width=180)
        vbox.Add(self.results_list, 1, wx.ALL | wx.EXPAND, 8)

        self.load_more_btn = CollapsibleButton(self, label=_("main.load_more", count=50))
        self.load_more_btn.Disable()
        self.load_more_btn.Hide()
        vbox.Add(self.load_more_btn, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 8)

        self.selection_panel = CollapsibleActionPanel(self)
        sel_sizer = wx.BoxSizer(wx.HORIZONTAL)
        self.sel_all_btn = wx.Button(self.selection_panel, label=_("batch.select_all"))
        self.unsel_all_btn = wx.Button(self.selection_panel, label=_("batch.unselect_all"))
        self.sel_audio_btn = wx.Button(self.selection_panel, label=_("batch.dl_audio"))
        self.sel_video_btn = wx.Button(self.selection_panel, label=_("batch.dl_video"))
        self.sel_cancel_btn = wx.Button(self.selection_panel, label=_("common.cancel"))
        sel_sizer.Add(self.sel_all_btn, 0, wx.RIGHT, 6)
        sel_sizer.Add(self.unsel_all_btn, 0, wx.RIGHT, 6)
        sel_sizer.Add(self.sel_audio_btn, 0, wx.RIGHT, 6)
        sel_sizer.Add(self.sel_video_btn, 0, wx.RIGHT, 6)
        sel_sizer.AddStretchSpacer(1)
        sel_sizer.Add(self.sel_cancel_btn, 0)
        self.selection_panel.SetSizer(sel_sizer)
        self.selection_panel.Disable()
        self.selection_panel.Hide()
        vbox.Add(self.selection_panel, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 8)

        self.SetSizer(vbox)

        # Bind events forwarding explicit tab=self
        self.search_ctrl.Bind(wx.EVT_TEXT_ENTER, lambda _e: self.frame._start_search(tab=self))
        self.search_btn.Bind(wx.EVT_BUTTON, lambda _e: self.frame._start_search(tab=self))
        if self.filters_btn is not None:
            self.filters_btn.Bind(wx.EVT_BUTTON, lambda _e: self.frame._open_search_filters_dialog())

        self.results_list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda _e: self.frame._play_selected(audio_only=None, tab=self))
        self.results_list.Bind(wx.EVT_LIST_COL_CLICK, lambda e: self.frame._on_results_col_click(e, tab=self))
        self.results_list.Bind(wx.EVT_CONTEXT_MENU, lambda e: self.frame._on_results_context_menu(e, tab=self))
        self.results_list.Bind(wx.EVT_LIST_ITEM_CHECKED, lambda e: self.frame._on_results_item_checked(e, tab=self))
        self.results_list.Bind(wx.EVT_LIST_ITEM_UNCHECKED, lambda e: self.frame._on_results_item_unchecked(e, tab=self))
        self.load_more_btn.Bind(wx.EVT_BUTTON, lambda _e: self.frame._on_load_more(tab=self))

        self.sel_all_btn.Bind(wx.EVT_BUTTON, lambda _e: self.frame._mark_select_all(True, tab=self))
        self.unsel_all_btn.Bind(wx.EVT_BUTTON, lambda _e: self.frame._mark_select_all(False, tab=self))
        self.sel_audio_btn.Bind(wx.EVT_BUTTON, lambda _e: self.frame._download_marked("audio", tab=self))
        self.sel_video_btn.Bind(wx.EVT_BUTTON, lambda _e: self.frame._download_marked("video", tab=self))
        self.sel_cancel_btn.Bind(wx.EVT_BUTTON, lambda _e: self.frame._exit_mark_mode(announce=True, tab=self))

    def has_active_filters(self) -> bool:
        f = self._search_filters or {}
        return (
            f.get("sort_by", "relevance") != "relevance"
            or f.get("upload_date", "any") != "any"
            or f.get("duration", "any") != "any"
        )

    def sync_filters_button_label(self) -> None:
        if self.filters_btn is None:
            return
        lbl = _("search.filters_btn_active") if self.has_active_filters() else _("search.filters_btn")
        self.filters_btn.SetLabel(lbl)
        self.Layout()
