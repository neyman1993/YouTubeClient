from __future__ import annotations

import threading

import wx

from app.accessibility import copy_text_to_clipboard, speaker
from app.auth_service import AuthAndSubscriptionsService
from app.config import ConfigManager
from app.i18n import _
from app.innertube_client import (
    BrowserLoginError,
    find_all_chromium_browsers,
    resolve_firefox_profile_path,
)
from app.theme import apply_theme


class TextReadOnlyDialog(wx.Dialog):
    """Accessible read-only multiline text dialog (for User Manual and Import Guide)."""

    def __init__(self, parent: wx.Window, title: str, content: str) -> None:
        super().__init__(
            parent,
            title=title,
            size=(720, 540),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        self.text_ctrl = wx.TextCtrl(
            panel,
            value=content.replace("\r\n", "\n").replace("\n", "\r\n"),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_RICH2 | wx.HSCROLL,
        )
        self.text_ctrl.SetName(title)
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

        copy_btn.Bind(wx.EVT_BUTTON, self._on_copy)
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))
        self.SetEscapeId(wx.ID_CLOSE)
        self.text_ctrl.SetFocus()

    def _on_copy(self, _event: wx.CommandEvent) -> None:
        if copy_text_to_clipboard(self.text_ctrl.GetValue()):
            speaker.say(_("msg.copied"))


class GuideDialog(TextReadOnlyDialog):
    """Step-by-step subscription import & sign-in guide."""

    def __init__(self, parent: wx.Window) -> None:
        super().__init__(parent, _("account.guide_title"), _("account.guide_text"))


class UserGuideDialog(TextReadOnlyDialog):
    """Full user manual for the application."""

    def __init__(self, parent: wx.Window) -> None:
        super().__init__(parent, _("help.user_guide_title"), _("help.user_guide_text"))


BROWSER_CHOICES = ["firefox"]


class BrowserPickerDialog(wx.Dialog):
    """Accessible dialog allowing the user to pick Edge, Chrome, Yandex, Brave, Opera, Vivaldi, or custom .exe."""

    def __init__(self, parent: wx.Window, browsers: list[tuple[str, str]]) -> None:
        super().__init__(
            parent,
            title=_("account.pick_browser_title"),
            size=(480, 340),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self._browsers = list(browsers)
        self.selected_exe: str = self._browsers[0][1] if self._browsers else ""

        p = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)
        lbl = wx.StaticText(p, label=_("account.pick_browser_prompt"))
        lbl.Wrap(440)
        vbox.Add(lbl, 0, wx.ALL, 10)

        labels = [f"{name} ({exe})" for name, exe in self._browsers]
        self.list_box = wx.ListBox(p, choices=labels, style=wx.LB_SINGLE)
        if labels:
            self.list_box.SetSelection(0)
        vbox.Add(self.list_box, 1, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.browse_btn = wx.Button(p, label=_("account.pick_browser_exe"))
        ok_btn = wx.Button(p, wx.ID_OK, label=_("account.google_signin"))
        cancel_btn = wx.Button(p, wx.ID_CANCEL, label=_("common.cancel"))
        ok_btn.SetDefault()
        btn_row.Add(self.browse_btn, 0, wx.RIGHT, 8)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(ok_btn, 0, wx.RIGHT, 8)
        btn_row.Add(cancel_btn, 0)
        vbox.Add(btn_row, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        p.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()

        self.list_box.Bind(wx.EVT_LISTBOX_DCLICK, lambda _e: self._accept_selected())
        ok_btn.Bind(wx.EVT_BUTTON, lambda _e: self._accept_selected())
        self.browse_btn.Bind(wx.EVT_BUTTON, self._on_browse_exe)
        if not labels:
            ok_btn.Enable(False)
            self.browse_btn.SetFocus()
        else:
            self.list_box.SetFocus()

    def _accept_selected(self) -> None:
        idx = self.list_box.GetSelection()
        if 0 <= idx < len(self._browsers):
            self.selected_exe = self._browsers[idx][1]
            self.EndModal(wx.ID_OK)

    def _on_browse_exe(self, _e: wx.CommandEvent) -> None:
        with wx.FileDialog(
            self,
            message=_("account.pick_browser_exe"),
            wildcard="Executable (*.exe)|*.exe|All (*.*)|*.*",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as fd:
            if fd.ShowModal() == wx.ID_OK:
                self.selected_exe = fd.GetPath()
                self.EndModal(wx.ID_OK)


class AccountDialog(wx.Dialog):
    """Keyless Google/YouTube Sign-In, browser session import, Takeout file import, and cookies."""

    def __init__(
        self,
        parent: wx.Window,
        config: ConfigManager,
        auth_service: AuthAndSubscriptionsService,
    ) -> None:
        super().__init__(
            parent,
            title=_("account.title"),
            size=(660, 560),
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.config = config
        self.auth = auth_service

        panel = wx.Panel(self)
        main_vbox = wx.BoxSizer(wx.VERTICAL)

        intro = wx.StaticText(panel, label=_("account.method_label"))
        main_vbox.Add(intro, 0, wx.ALL, 10)

        # 1. Keyless Google / YouTube Sign-In Box
        google_box = wx.StaticBox(panel, label=_("account.google_box"))
        google_sizer = wx.StaticBoxSizer(google_box, wx.VERTICAL)

        self._panel = panel
        self.google_status_lbl = wx.StaticText(panel, label="")
        google_sizer.Add(self.google_status_lbl, 0, wx.ALL, 6)

        self.hint_lbl = wx.StaticText(panel, label=_("account.google_keyless_hint"))
        self.hint_lbl.Wrap(600)
        google_sizer.Add(self.hint_lbl, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        gbtn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.signin_btn = wx.Button(panel, label=_("account.google_signin"))
        self.grab_browser_btn = wx.Button(panel, label=_("account.grab_firefox_btn"))
        self.sync_btn = wx.Button(panel, label=_("account.google_sync"))
        self.signout_btn = wx.Button(panel, label=_("account.google_signout"))
        gbtn_row.Add(self.signin_btn, 0, wx.RIGHT, 8)
        gbtn_row.Add(self.grab_browser_btn, 0, wx.RIGHT, 8)
        gbtn_row.Add(self.sync_btn, 0, wx.RIGHT, 8)
        gbtn_row.Add(self.signout_btn, 0)
        google_sizer.Add(gbtn_row, 0, wx.ALL, 6)

        self.disclaimer_lbl = wx.StaticText(panel, label=_("account.disclaimer_short"))
        self.disclaimer_lbl.Wrap(600)
        google_sizer.Add(self.disclaimer_lbl, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        main_vbox.Add(google_sizer, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        # 2. Import Subscriptions Box
        imp_box = wx.StaticBox(panel, label=_("account.import_box"))
        imp_sizer = wx.StaticBoxSizer(imp_box, wx.VERTICAL)

        self.local_count_lbl = wx.StaticText(panel, label="")
        imp_sizer.Add(self.local_count_lbl, 0, wx.ALL, 6)

        imp_row = wx.BoxSizer(wx.HORIZONTAL)
        self.import_btn = wx.Button(panel, label=_("account.import_file_btn"))
        self.clear_local_btn = wx.Button(panel, label=_("account.clear_local"))
        self.guide_btn = wx.Button(panel, label=_("account.guide_btn"))
        imp_row.Add(self.import_btn, 0, wx.RIGHT, 8)
        imp_row.Add(self.clear_local_btn, 0, wx.RIGHT, 8)
        imp_row.Add(self.guide_btn, 0)
        imp_sizer.Add(imp_row, 0, wx.ALL, 6)

        main_vbox.Add(imp_sizer, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        # 3. Optional Cookies Box
        ck_box = wx.StaticBox(panel, label=_("account.cookies_box"))
        ck_sizer = wx.StaticBoxSizer(ck_box, wx.VERTICAL)
        self.use_cookies_cb = wx.CheckBox(panel, label=_("account.cookies_enable"))
        self.use_cookies_cb.SetValue(bool(self.config.get("account", "use_cookies", default=False)))
        ck_sizer.Add(self.use_cookies_cb, 0, wx.ALL, 6)

        ck_row = wx.BoxSizer(wx.HORIZONTAL)
        self.cookies_path_txt = wx.TextCtrl(
            panel,
            value=str(self.config.get("account", "cookies_file", default="") or ""),
            style=wx.TE_READONLY,
        )
        self.browse_cookies_btn = wx.Button(panel, label=_("account.cookies_browse"))
        ck_row.Add(self.cookies_path_txt, 1, wx.RIGHT, 6)
        ck_row.Add(self.browse_cookies_btn, 0)
        ck_sizer.Add(ck_row, 0, wx.ALL | wx.EXPAND, 6)

        main_vbox.Add(ck_sizer, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND, 10)

        # Bottom Close button
        bottom = wx.BoxSizer(wx.HORIZONTAL)
        bottom.AddStretchSpacer(1)
        close_btn = wx.Button(panel, wx.ID_CLOSE, label=_("details.close"))
        bottom.Add(close_btn, 0)
        main_vbox.Add(bottom, 0, wx.ALL | wx.EXPAND, 10)

        panel.SetSizer(main_vbox)
        apply_theme(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CLOSE)

        # Bind events
        self.signin_btn.Bind(wx.EVT_BUTTON, self._on_browser_signin)
        self.grab_browser_btn.Bind(wx.EVT_BUTTON, self._on_grab_browser)
        self.sync_btn.Bind(wx.EVT_BUTTON, self._on_google_sync)
        self.signout_btn.Bind(wx.EVT_BUTTON, self._on_google_signout)
        self.import_btn.Bind(wx.EVT_BUTTON, self._on_import_file)
        self.clear_local_btn.Bind(wx.EVT_BUTTON, self._on_clear_local)
        self.guide_btn.Bind(wx.EVT_BUTTON, self._on_open_guide)
        self.use_cookies_cb.Bind(wx.EVT_CHECKBOX, self._on_toggle_cookies)
        self.browse_cookies_btn.Bind(wx.EVT_BUTTON, self._on_browse_cookies)
        close_btn.Bind(wx.EVT_BUTTON, lambda _e: self.EndModal(wx.ID_CLOSE))

        self._refresh_state()

    def _refresh_state(self) -> None:
        signed_in = self.auth.is_google_signed_in()
        if signed_in:
            label = self.auth.get_google_account_label()
            self.google_status_lbl.SetLabel(_("account.google_status_connected", info=label))
        else:
            self.google_status_lbl.SetLabel(_("account.google_status_disconnected"))

        self.hint_lbl.Show(not signed_in)
        self.signin_btn.Show(not signed_in)
        self.signin_btn.Enable(not signed_in)
        self.grab_browser_btn.Show(not signed_in)
        self.grab_browser_btn.Enable(not signed_in)

        self.sync_btn.Show(signed_in)
        self.sync_btn.Enable(signed_in)
        self.signout_btn.Show(signed_in)
        self.signout_btn.Enable(signed_in)

        self.use_cookies_cb.SetValue(bool(self.config.get("account", "use_cookies", default=False)))
        self.cookies_path_txt.SetValue(str(self.config.get("account", "cookies_file", default="") or ""))

        subs_count = len(self.auth.get_subscriptions())
        self.local_count_lbl.SetLabel(_("account.local_count", count=subs_count))
        self._panel.Layout()

    def _on_browser_signin(self, _event: wx.CommandEvent) -> None:
        browsers = find_all_chromium_browsers()
        with BrowserPickerDialog(self, browsers) as picker:
            if picker.ShowModal() != wx.ID_OK or not picker.selected_exe:
                return
            chosen_exe = picker.selected_exe

        self.signin_btn.Enable(False)
        self.grab_browser_btn.Enable(False)
        speaker.say(_("account.signin_opening"))

        def _worker() -> None:
            try:
                self.auth.sign_in_via_browser(browser_exe=chosen_exe)
                subs = self.auth.sync_google_subscriptions()
                wx.CallAfter(self._on_signin_done, len(subs), None)
            except Exception as exc:
                wx.CallAfter(self._on_signin_done, 0, self._format_login_error(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_grab_browser(self, _event: wx.CommandEvent) -> None:
        self._start_grab_browser(profile=None, allow_prompt=True)

    def _start_grab_browser(self, profile: str | None = None, allow_prompt: bool = True) -> None:
        browser = "firefox"
        self.signin_btn.Enable(False)
        self.grab_browser_btn.Enable(False)

        def _worker() -> None:
            try:
                self.auth.import_session_from_browser(browser, profile=profile)
                subs = self.auth.sync_google_subscriptions()
                wx.CallAfter(self._on_signin_done, len(subs), None)
            except Exception as exc:
                code = exc.code if isinstance(exc, BrowserLoginError) else getattr(exc, "code", "")
                if allow_prompt and code in ("browser_not_found", "no_session"):
                    wx.CallAfter(self._handle_firefox_missing_or_empty, code, exc)
                    return
                wx.CallAfter(self._on_signin_done, 0, self._format_login_error(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_firefox_missing_or_empty(self, code: str, exc: Exception) -> None:
        if not self:
            return
        if code == "no_session":
            ans = wx.MessageBox(
                _("account.no_session_ask_portable"),
                _("account.title"),
                wx.YES_NO | wx.ICON_QUESTION,
                self,
            )
            if ans != wx.YES:
                self._on_signin_done(0, self._format_login_error(exc))
                return
        self._prompt_portable_firefox_dir()

    def _prompt_portable_firefox_dir(self) -> None:
        if not self:
            return
        saved = str(self.config.get("account", "firefox_profile_dir", default="") or "").strip()
        with wx.DirDialog(
            self,
            message=_("account.pick_firefox_dir"),
            defaultPath=saved,
            style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                self._refresh_state()
                return
            chosen = dlg.GetPath().strip()

        resolved = resolve_firefox_profile_path(chosen)
        if not resolved:
            msg = _("account.err_firefox_dir_invalid", path=chosen)
            speaker.say(msg)
            wx.MessageBox(msg, _("account.title"), wx.OK | wx.ICON_ERROR, self)
            self._refresh_state()
            return

        self.config.set("account", "firefox_profile_dir", chosen)
        self.config.save()
        self._start_grab_browser(profile=resolved, allow_prompt=False)

    @staticmethod
    def _format_login_error(exc: Exception) -> str:
        raw = str(exc)
        low = raw.lower()
        code = exc.code if isinstance(exc, BrowserLoginError) else getattr(exc, "code", "")
        browser = exc.browser if isinstance(exc, BrowserLoginError) else getattr(exc, "browser", "")
        if code == "dpapi" or "dpapi" in low or "decrypt" in low:
            return _("account.err_dpapi", browser=browser or "browser")
        if code == "login_closed" or "closed or timed out" in low:
            return _("account.err_login_closed")
        if code == "no_browser" or "browser was not found" in low:
            return _("account.err_no_browser")
        if code == "no_session" or "no active youtube sign-in session" in low:
            return _("account.err_no_session", browser=browser or "browser")
        if code == "browser_not_found" or "could not find" in low:
            return _("account.err_browser_not_found", browser=browser or "browser")
        return raw

    def _on_signin_done(self, count: int, err: str | None) -> None:
        if not self:
            return
        self._refresh_state()
        if err:
            speaker.say(err)
            wx.MessageBox(err, _("account.title"), wx.OK | wx.ICON_ERROR, self)
        else:
            msg = _("account.oauth_success", count=count)
            speaker.say(msg)
            wx.MessageBox(msg, _("account.title"), wx.OK | wx.ICON_INFORMATION, self)

    def _on_google_sync(self, _event: wx.CommandEvent) -> None:
        self.sync_btn.Enable(False)

        def _worker() -> None:
            try:
                subs = self.auth.sync_google_subscriptions()
                wx.CallAfter(self._on_signin_done, len(subs), None)
            except Exception as exc:
                wx.CallAfter(self._on_signin_done, 0, str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_google_signout(self, _event: wx.CommandEvent) -> None:
        self.auth.sign_out_google()
        self._refresh_state()

    def _on_import_file(self, _event: wx.CommandEvent) -> None:
        with wx.FileDialog(
            self,
            message=_("account.import_file_btn"),
            wildcard="Subscriptions (*.csv;*.json;*.opml;*.xml)|*.csv;*.json;*.opml;*.xml|All files (*.*)|*.*",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                try:
                    added, total = self.auth.import_subscriptions_file(dlg.GetPath())
                    self._refresh_state()
                    msg = _("account.import_success", added=added, total=total)
                    speaker.say(msg)
                    wx.MessageBox(msg, _("account.title"), wx.OK | wx.ICON_INFORMATION, self)
                except Exception as exc:
                    wx.MessageBox(_("account.import_error", error=str(exc)), _("account.title"), wx.OK | wx.ICON_ERROR, self)

    def _on_clear_local(self, _event: wx.CommandEvent) -> None:
        self.auth.clear_local_subscriptions()
        self._refresh_state()

    def _on_open_guide(self, _event: wx.CommandEvent) -> None:
        with GuideDialog(self) as dlg:
            dlg.ShowModal()

    def _on_toggle_cookies(self, _event: wx.CommandEvent) -> None:
        self.config.set("account", "use_cookies", self.use_cookies_cb.GetValue())

    def _on_browse_cookies(self, _event: wx.CommandEvent) -> None:
        with wx.FileDialog(
            self,
            message=_("account.cookies_browse"),
            wildcard="Cookies (*.txt)|*.txt|All files (*.*)|*.*",
            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
        ) as dlg:
            if dlg.ShowModal() == wx.ID_OK:
                path = dlg.GetPath()
                self.config.set("account", "cookies_file", path)
                self.cookies_path_txt.SetValue(path)
                self.use_cookies_cb.SetValue(True)
                self.config.set("account", "use_cookies", True)
