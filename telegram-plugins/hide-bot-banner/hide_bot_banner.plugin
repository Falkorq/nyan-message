# -*- coding: utf-8 -*-
"""Hide Bot Banner — скрывает панель управления бизнес-ботом (Chat Automation) в чатах."""

from base_plugin import BasePlugin, MethodHook, MethodReplacement

try:
    import hook_utils
except Exception:  # exDesktop может не поставлять Android-хелперы рефлексии
    hook_utils = None

try:
    import client_utils
except Exception:
    client_utils = None

__id__ = "hide_bot_banner"
__name__ = "Hide Bot Banner"
__description__ = "Скрывает панель Chat Automation (управление бизнес-ботом) в чатах."
__author__ = "@Falkorq"
__version__ = "1.0.0"
__icon__ = "exteraPlugins/1"
__permissions__ = ["hooks"]
__category__ = ["appearance"]

# exDesktop выставляет client_utils.IS_DESKTOP = True; в Android-клиентах этого атрибута нет.
DESKTOP = bool(getattr(client_utils, "IS_DESKTOP", False))

_CHAT_ACTIVITY_CLASS = "org.telegram.ui.ChatActivity"
_CREATE_BIZ_BOT_BUTTON_METHOD = "createBizBotButton"
_TOP_PANEL_LAYOUT_CLASS = "org.telegram.ui.Components.AnimatedLinearLayout"
_SET_VIEW_VISIBLE_METHOD = "setViewVisible"


def _resolve_android_method():
    """Найти ChatActivity.createBizBotButton(): get_method из SDK, иначе Java-рефлексия.

    В некоторых сборках AyuGram hook_utils не содержит get_method; тогда пробуем
    Class.forName + getDeclaredMethod. Возвращаем (method | None, текст ошибок).
    """
    errors = []
    get_method = getattr(hook_utils, "get_method", None) if hook_utils is not None else None
    if callable(get_method):
        try:
            method = get_method(_CHAT_ACTIVITY_CLASS, _CREATE_BIZ_BOT_BUTTON_METHOD)
            if method is not None:
                return method, ""
        except Exception as error:
            errors.append(str(error))

    try:
        from java.lang import Class

        clazz = Class.forName(_CHAT_ACTIVITY_CLASS)
        try:
            method = clazz.getDeclaredMethod(_CREATE_BIZ_BOT_BUTTON_METHOD)
        except Exception:
            method = clazz.getDeclaredMethod(_CREATE_BIZ_BOT_BUTTON_METHOD, [])
        method.setAccessible(True)
        return method, ""
    except Exception as error:
        errors.append(str(error))
    return None, "; ".join(part for part in errors if part)


def _has_unsupported_handle(unhooks):
    """exDesktop возвращает UnhookIdList с 'exd_unsupported', если алиас не установлен."""
    try:
        return any(str(handle).startswith("exd_unsupported") for handle in unhooks)
    except Exception:
        return False


class _CreateBizBotButtonReplacement(MethodReplacement):
    """Заглушка вместо ChatActivity.createBizBotButton(): возвращает None (void)."""

    def replace_hooked_method(self, param):
        return None


class _SuppressBizBotBarShow(MethodHook):
    """exDesktop: отменяет вызов HistoryView::BusinessBotStatus::show (алиас setViewVisible)."""

    def before_hooked_method(self, param):
        param.setResult(None)


class HideBotBannerPlugin(BasePlugin):
    def __init__(self):
        super().__init__()
        self._unhook = None

    def _release_unhook(self):
        unhook = self._unhook
        self._unhook = None
        if unhook is not None:
            self.unhook_method(unhook)

    def on_plugin_load(self):
        self._release_unhook()
        try:
            if DESKTOP:
                self._load_desktop()
            else:
                method, resolve_error = _resolve_android_method()
                if method is None:
                    detail = f" ({resolve_error})" if resolve_error else ""
                    self.log(
                        "Warning: org.telegram.ui.ChatActivity.createBizBotButton() "
                        f"was not found; the Chat Automation bar will stay visible.{detail}"
                    )
                    return
                unhook = self.hook_method(method, _CreateBizBotButtonReplacement())
                if unhook is None:
                    self.log(
                        "Warning: hook_method() returned no handle for "
                        "ChatActivity.createBizBotButton(); the Chat Automation bar will stay visible."
                    )
                    return
                self._unhook = unhook
                self.log(
                    "ChatActivity.createBizBotButton() hooked; the Chat Automation bar is hidden."
                )
        except Exception as error:
            self._unhook = None
            self.log(f"Warning: failed to hide the Chat Automation bar: {error}")

    def _load_desktop(self):
        # exDesktop: Xposed-алиас AnimatedLinearLayout.setViewVisible -> HistoryView::BusinessBotStatus::show
        unhooks = self.hook_all_methods(
            "org.telegram.ui.Components.AnimatedLinearLayout",
            "setViewVisible",
            _SuppressBizBotBarShow(),
        )
        if not unhooks or _has_unsupported_handle(unhooks):
            if unhooks:
                try:
                    self.unhook_method(unhooks)
                except Exception:
                    pass
            self.log(
                "Warning: exDesktop alias AnimatedLinearLayout.setViewVisible was not hooked; "
                "the Chat Automation bar will stay visible."
            )
            return

        self._unhook = unhooks
        self.log("exDesktop BusinessBotStatus::show alias hooked; the Chat Automation bar is hidden.")

    def on_plugin_unload(self):
        self._release_unhook()
