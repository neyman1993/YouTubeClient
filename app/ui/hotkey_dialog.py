from __future__ import annotations

import wx

from app.accessibility import speaker
from app.hotkeys import format_shortcut_display, key_event_to_shortcut
from app.i18n import _
from app.theme import apply_theme


class HotkeyCaptureDialog(wx.Dialog):
    """Accessible dialog to capture a new keyboard shortcut or clear it."""

    def __init__(self, parent: wx.Window, action_label: str, current_shortcut: str) -> None:
        super().__init__(parent, title=_("settings.hk_prompt_title"), size=(460, 210))
        self.shortcut = current_shortcut

        panel = wx.Panel(self)
        vbox = wx.BoxSizer(wx.VERTICAL)

        prompt = wx.StaticText(panel, label=_("settings.hk_prompt_msg", action=action_label))
        prompt.Wrap(420)
        vbox.Add(prompt, 0, wx.ALL | wx.EXPAND, 12)

        self.display_ctrl = wx.TextCtrl(
            panel,
            value=format_shortcut_display(current_shortcut) or _("settings.hk_empty_text"),
            style=wx.TE_READONLY | wx.TE_CENTER,
        )
        self.display_ctrl.SetName(_("settings.hk_prompt_title"))
        vbox.Add(self.display_ctrl, 0, wx.LEFT | wx.RIGHT | wx.EXPAND, 12)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        self.clear_btn = wx.Button(panel, label=_("settings.hk_clear"))
        self.ok_btn = wx.Button(panel, wx.ID_OK, label=_("common.ok"))
        self.cancel_btn = wx.Button(panel, wx.ID_CANCEL, label=_("common.cancel"))
        btn_row.Add(self.clear_btn, 0, wx.RIGHT, 8)
        btn_row.AddStretchSpacer(1)
        btn_row.Add(self.ok_btn, 0, wx.RIGHT, 8)
        btn_row.Add(self.cancel_btn, 0)
        vbox.Add(btn_row, 0, wx.ALL | wx.EXPAND, 12)

        panel.SetSizer(vbox)
        apply_theme(self)
        self.CentreOnParent()

        self.clear_btn.Bind(wx.EVT_BUTTON, self._on_clear)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
        self.display_ctrl.SetFocus()

    def _on_clear(self, _event: wx.CommandEvent) -> None:
        self.shortcut = ""
        self.display_ctrl.SetValue(_("settings.hk_empty_text"))
        speaker.say(_("settings.hk_empty_text"))

    def _on_char_hook(self, event: wx.KeyEvent) -> None:
        keycode = event.GetKeyCode()
        if keycode == wx.WXK_ESCAPE and not event.ControlDown() and not event.AltDown() and not event.ShiftDown():
            self.EndModal(wx.ID_CANCEL)
            return

        if keycode in (wx.WXK_DELETE, wx.WXK_BACK) and not event.ControlDown() and not event.AltDown() and not event.ShiftDown():
            self._on_clear(event)  # type: ignore[arg-type]
            return

        # Allow tabbing between buttons if Tab is pressed without modifiers? No, capture keys when display_ctrl has focus
        if self.FindFocus() is not self.display_ctrl:
            event.Skip()
            return

        captured = key_event_to_shortcut(event)
        if not captured:
            return
        self.shortcut = captured
        disp = format_shortcut_display(captured)
        self.display_ctrl.SetValue(disp)
        speaker.say(_("settings.hk_current", key=disp))
