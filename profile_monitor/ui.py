from bot_design import premium_button,menu_keyboard
import base64
import functools
import logging
import time
from datetime import datetime, timezone, timedelta
from html import escape
from pathlib import Path

from telebot import types
from telebot.asyncio_helper import ApiTelegramException
from ui_banners import banner_for, banner_cache
from ui_messages import edit_text_screen,edit_photo_screen,call_ui

from .service import FIELD_NAMES, display_value
from .style import icon, styled_button, truncate_html, split_html, TEXT_EMOJI_IDS
from ui_text import telegram_length


log = logging.getLogger(__name__)
PAGE_SIZE = 6
PLACEHOLDER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)

def button(text, data):
    label, icon_id = styled_button(text)
    if not icon_id:
        key = ('back' if data in ('pm:nav:home','pm:nav:main') else
               'profiles' if data.startswith(('pm:nav:profiles','pm:list:')) else
               'add' if data=='pm:add' else 'watch' if data=='pm:nav:watch' else
               'history' if data.startswith(('pm:nav:events','pm:hist:','pm:recent:')) else
               'photos' if data.startswith('pm:photos:') else
               'check' if data.startswith('pm:check:') else
               'notifications' if data.startswith('pm:settings:notify') else
               'settings' if data.startswith(('pm:nav:settings','pm:settings:','pm:set:')) else
               'watch_disabled' if data.startswith('pm:askoff:') else None)
        if key:
            icon_id = TEXT_EMOJI_IDS[key][0]
    return premium_button(
        label, callback_data=data, icon_custom_emoji_id=icon_id,preserve_user_label=data.startswith('pm:user:')
    )


def keyboard(*rows):
    markup = types.InlineKeyboardMarkup()
    for row in rows:
        markup.row(*row)
    return menu_keyboard(markup)


def guarded_callback(bot):
    """Dismiss the loading indicator even when rendering fails, and never crash on forged data."""
    def decorator(handler):
        @functools.wraps(handler)
        async def wrapper(call):
            text = None
            try:
                return await handler(call)
            except (ValueError, IndexError, KeyError):
                text = "Некорректные данные кнопки. Открой раздел заново через /menu"
            except Exception:
                log.exception("Ошибка обработки кнопки %r", call.data)
                text = "Не удалось обновить экран. Открой раздел заново через /menu"
            finally:
                if not getattr(call, "_answered", False):
                    call._answered = True
                    try:
                        await bot.answer_callback_query(call.id, text, show_alert=bool(text))
                    except Exception:
                        log.exception("Не удалось ответить на callback %s", call.id)
        return wrapper
    return decorator


def stamp(value, full=False):
    if not value:
        return "ещё не проверялся"
    return datetime.fromtimestamp(value, timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M" if full else "%H:%M")


class ProfileUI:
    def __init__(self, bot, service, repository, owner_routes, placeholder_dir, banner_path=None,
                 access_policy=None):
        self.bot = bot
        self.banners = banner_cache(bot)
        self.service = service
        self.repo = repository
        self.owner_routes = owner_routes
        self.access_policy = access_policy
        self.pending_add = {}
        requested_banner = Path(banner_path) if banner_path else None
        if requested_banner and requested_banner.is_file():
            self.placeholder = requested_banner
        else:
            self.placeholder = Path(placeholder_dir) / "profile_ui.png"
            self.placeholder.parent.mkdir(parents=True, exist_ok=True)
            if not self.placeholder.exists():
                self.placeholder.write_bytes(PLACEHOLDER_PNG)

    def register(self):
        bot = self.bot

        @bot.message_handler(commands=["menu"])
        async def menu_command(msg):
            if msg.from_user:
                self.pending_add.pop(msg.from_user.id, None)
            if self.authorized_message(msg):
                await self.send_main(msg.chat.id)

        @bot.message_handler(commands=["watch", "unwatch", "watchlist", "profile_history", "username_history"])
        async def profile_commands(msg):
            if self.authorized_message(msg):
                if self.profile_access(msg.from_user.id):
                    await self.handle_command(msg)
                else:
                    await self.send_html(msg.chat.id, "Мониторинг профилей доступен только выбранным пользователям.")

        def _active_pending(user_id):
            state = self.pending_add.get(user_id)
            if not state:
                return False
            if time.monotonic() - state.get("at", 0) > 300:
                self.pending_add.pop(user_id, None)
                return False
            return True

        # Commands must fall through to handlers registered later (e.g. /mute in
        # business_tools), so this handler never matches messages starting with "/".
        @bot.message_handler(func=lambda m: m.from_user and _active_pending(m.from_user.id)
                                     and not (m.text or "").startswith("/"),
                             content_types=["text"])
        async def add_input(msg):
            state = self.pending_add.pop(msg.from_user.id, None)
            if not state or time.monotonic() - state.get("at", 0) > 300 or not self.authorized_message(msg) or not self.profile_access(msg.from_user.id):
                return
            try:
                snapshot, added = await self.service.watch(self.owner(msg.from_user.id), msg.text)
                result = "добавлен.\nБудем сообщать об изменениях с этого момента." if added else "уже отслеживается."
                result_icon = icon("success" if added else "add")
                label = f"@{escape(snapshot.username)}" if snapshot.username else f"ID <code>{snapshot.user_id}</code>"
                await self.render_watch(state["chat_id"], state["message_id"],
                                        f"{result_icon} {label} {result}")
            except Exception as exc:
                await self.render_watch(state["chat_id"], state["message_id"], f"{icon('error')} Не удалось добавить профиль. Проверь @username и повтори позже.")

        guard = guarded_callback(bot)

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:nav:"))
        @guard
        async def navigation(call):
            if not await self.authorized_callback(call): return
            self.pending_add.pop(call.from_user.id, None)
            page = call.data[7:]
            if page in ("main", "home"): await self.render_main(call.message.chat.id, call.message.message_id)
            elif page == "watch": await self.render_watch(call.message.chat.id, call.message.message_id)
            elif page == "settings": await self.render_settings(call.message.chat.id, call.message.message_id)
            elif page == "events": await self.render_recent(call.message.chat.id, call.message.message_id, 0, "main")
            elif page == "profiles": await self.render_list(call.message.chat.id, call.message.message_id, 0, "main")
            elif page == "tools": await self.render_tools(call.message.chat.id, call.message.message_id)

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:settings:"))
        @guard
        async def settings_navigation(call):
            if not await self.authorized_callback(call): return
            await self.render_setting(call.message.chat.id, call.message.message_id, call.data.split(":")[2])

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:add"))
        @guard
        async def add_callback(call):
            if not await self.authorized_callback(call): return
            self.pending_add[call.from_user.id] = {
                "chat_id": call.message.chat.id,
                "message_id": call.message.message_id,
                "at": time.monotonic(),
            }
            if len(self.pending_add) > 512:
                now = time.monotonic()
                self.pending_add = {k: v for k, v in self.pending_add.items() if now - v.get("at", 0) <= 300}
            await self.edit_text(call.message.chat.id, call.message.message_id,
                f"{icon('add')} <b>Добавление профиля</b>\n\n{icon('info')} Отправь следующим сообщением "
                "<code>@username</code> или числовой ID.",
                keyboard([button("◀ Назад", "pm:nav:watch")]))

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:list:"))
        @guard
        async def list_callback(call):
            if not await self.authorized_callback(call): return
            parts = call.data.split(":")
            if len(parts) != 4:
                raise ValueError("bad callback data")
            await self.render_list(call.message.chat.id, call.message.message_id, int(parts[2]), parts[3])

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:user:"))
        @guard
        async def user_callback(call):
            if not await self.authorized_callback(call): return
            parts = call.data.split(":")
            if len(parts) != 5:
                raise ValueError("bad callback data")
            _, _, user_id, page, source = parts
            await self.render_user(call.message.chat.id, call.message.message_id, int(user_id), int(page), source)

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:hist:"))
        @guard
        async def history_callback(call):
            if not await self.authorized_callback(call): return
            parts = call.data.split(":")
            if len(parts) != 6:
                raise ValueError("bad callback data")
            _, _, user_id, page, list_page, source = parts
            await self.render_history(call.message.chat.id, call.message.message_id, int(user_id), int(page), int(list_page), source)

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:recent:"))
        @guard
        async def recent_callback(call):
            if not await self.authorized_callback(call): return
            parts = call.data.split(":")
            if len(parts) != 4:
                raise ValueError("bad callback data")
            await self.render_recent(call.message.chat.id, call.message.message_id, int(parts[2]), parts[3])

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:photos:"))
        @guard
        async def photos_callback(call):
            if not await self.authorized_callback(call): return
            parts = call.data.split(":")
            if len(parts) != 6:
                raise ValueError("bad callback data")
            _, _, user_id, index, list_page, source = parts
            await self.render_photos(call.message.chat.id, call.message.message_id, int(user_id), int(index), int(list_page), source)

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:check:"))
        @guard
        async def check_callback(call):
            if not await self.authorized_callback(call): return
            parts = call.data.split(":")
            if len(parts) != 5:
                raise ValueError("bad callback data")
            _, _, user_id, page, source = parts
            try:
                changes = await self.service.check(self.owner(call.from_user.id), int(user_id))
                note = (f"{icon('changed')} Изменения найдены" if changes
                        else f"{icon('success')} Проверено. Новых изменений нет")
            except Exception as exc:
                note = f"{icon('warning')} Сейчас проверить не удалось. Повтори позже."
            await self.render_user(call.message.chat.id, call.message.message_id, int(user_id), int(page), source, note)

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:askoff:"))
        @guard
        async def ask_disable(call):
            if not await self.authorized_callback(call): return
            parts = call.data.split(":")
            if len(parts) != 5:
                raise ValueError("bad callback data")
            _, _, user_id, page, source = parts
            row = self.repo.get(self.owner(call.from_user.id), int(user_id))
            name = "@" + row["username"] if row and row["username"] else str(user_id)
            await self.edit_text(call.message.chat.id, call.message.message_id,
                f"{icon('info')} Остановить наблюдение за {escape(name)}? Новых проверок и уведомлений не будет. Сохранённая история останется.",
                keyboard([button("Остановить наблюдение", f"pm:off:{user_id}:{page}:{source}"), button("Отмена", f"pm:user:{user_id}:{page}:{source}")]))

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:off:"))
        @guard
        async def disable_callback(call):
            if not await self.authorized_callback(call): return
            parts = call.data.split(":")
            if len(parts) != 5:
                raise ValueError("bad callback data")
            _, _, user_id, page, source = parts
            self.service.unwatch(self.owner(call.from_user.id), user_id)
            await self.render_list(call.message.chat.id, call.message.message_id, int(page), source)
            call._answered = True
            await bot.answer_callback_query(call.id, "Отслеживание отключено")

        @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pm:set:"))
        @guard
        async def setting_callback(call):
            if not await self.authorized_callback(call): return
            parts = call.data.split(":")
            if len(parts) != 4:
                raise ValueError("bad callback data")
            _, _, field, value = parts
            owner_id = self.owner(call.from_user.id)
            if field == "interval":
                seconds = int(value)
                if seconds < 300:
                    raise ValueError("Интервал не может быть меньше 5 минут")
                self.repo.set_setting(owner_id, "interval_seconds", seconds)
            elif field == "notify": self.repo.set_setting(owner_id, "notifications", int(value))
            elif field == "photos": self.repo.set_setting(owner_id, "keep_photos", int(value))
            elif field == "format":
                if value not in ("compact", "detailed"):
                    raise ValueError("Неизвестный формат")
                self.repo.set_setting(owner_id, "notification_format", value)
            await self.render_setting(call.message.chat.id, call.message.message_id, field)
            call._answered = True
            await bot.answer_callback_query(call.id, "Сохранено")

    def _resolve_owner(self, actor_id):
        if actor_id in self.owner_routes:
            return self.owner_routes[actor_id]
        if self.access_policy is not None and hasattr(self.access_policy, "owner_for"):
            return self.access_policy.owner_for(actor_id)
        return None

    def authorized_message(self, msg):
        return msg.chat.type == "private" and msg.from_user and self._resolve_owner(msg.from_user.id) is not None

    async def authorized_callback(self, call):
        public_navigation = call.data in ("ny:menu", "pm:nav:main", "pm:nav:tools")
        if (self._resolve_owner(call.from_user.id) is not None and call.message.chat.id == call.from_user.id
                and (public_navigation or self.profile_access(call.from_user.id))):
            if not (call.data and call.data.startswith("pm:add")):
                self.pending_add.pop(call.from_user.id, None)
            return True
        call._answered = True
        try:
            await self.bot.answer_callback_query(call.id, "Нет доступа", show_alert=True)
        except Exception:
            log.exception("Не удалось ответить на callback %s", call.id)
        return False

    def profile_access(self, actor_id):
        return bool(self.access_policy and self.access_policy.actor(actor_id))

    async def handle_command(self, msg):
        self.pending_add.pop(msg.from_user.id, None)
        owner_id = self.owner(msg.from_user.id)
        command, *args = (msg.text or "").split(maxsplit=1)
        command = command.split("@")[0]
        if command == "/watch":
            if not args:
                await self.send_html(msg.chat.id, f"{icon('question')} Использование: <code>/watch @username</code> или <code>/watch user_id</code>")
                return
            try:
                snapshot, added = await self.service.watch(owner_id, args[0])
                result = "добавлен. Будем сообщать об изменениях с этого момента." if added else "уже отслеживается."
                result_icon = icon("success" if added else "add")
                label = f"@{escape(snapshot.username)}" if snapshot.username else f"ID <code>{snapshot.user_id}</code>"
                await self.send_html(msg.chat.id, f"{result_icon} Профиль {label} {result}")
            except Exception as exc:
                await self.send_html(msg.chat.id, f"{icon('error')} Не удалось добавить профиль. Проверь @username и повтори позже.")
        elif command == "/unwatch":
            ok = bool(args) and self.service.unwatch(owner_id, args[0])
            await self.send_html(msg.chat.id, (f"{icon('watch_disabled')} Отслеживание отключено" if ok
                                                else f"{icon('warning')} Пользователь не найден"))
        elif command == "/watchlist":
            rows = self.repo.list(owner_id)
            text = "\n".join(f"{icon('username_info')} {escape(self.row_name(row))}" for row in rows) or f"{icon('empty_list')} Список пуст"
            await self.send_html(msg.chat.id, text)
        else:
            field = "username" if command == "/username_history" else None
            target = self.repo.find(owner_id, args[0]) if args else None
            rows = self.repo.history(owner_id, target["user_id"] if target else None, field=field)
            await self.send_html(msg.chat.id, self.history_text(rows) or f"{icon('empty_history')} История пуста")

    async def send_main(self, chat_id):
        text=f"{icon('profiles')} <b>Профили</b>\n\nИмя, username, описание и фото — изменения выбранных людей собраны здесь.\n\n<b>Начни с добавления профиля.</b>"
        return await call_ui(self.bot,chat_id,self.bot.send_message,chat_id,text,parse_mode='HTML',reply_markup=self.main_keyboard(chat_id))

    async def render_main(self, chat_id, message_id):
        text=f"{icon('profiles')} <b>Профили</b>\n\nИмя, username, описание и фото — изменения выбранных людей собраны здесь.\n\n<b>Начни с добавления профиля.</b>"
        return await edit_text_screen(self.bot,chat_id,message_id,text,self.main_keyboard(chat_id))

    def main_keyboard(self, actor_id=None):
        if not self.profile_access(actor_id):
            return keyboard([button("В меню", "ny:menu")])
        return keyboard(
            [button("Мои профили", "pm:nav:profiles"), button("Добавить профиль", "pm:add")],
            [button("Управление наблюдением", "pm:nav:watch")],
            [button("Последние изменения", "pm:nav:events")],
            [button("Настройки наблюдения", "pm:nav:settings")],
            [button("В меню", "ny:menu")],
        )

    async def render_watch(self, chat_id, message_id, notice=None):
        owner_id = self.owner(chat_id)
        rows = self.repo.list(owner_id)
        recent = self.repo.history(owner_id, limit=1)
        changed_icon = icon("success" if recent else "error")
        text = (f"{icon('watch')} <b>Наблюдение</b>\n\n{icon('count')} Отслеживается: {len(rows)}"
                f"\n{icon('recent_changes')} Последние изменения: {changed_icon} {'Есть' if recent else 'Нет'}")
        if notice: text += "\n\n" + notice
        await self.edit_text(chat_id, message_id, text, keyboard(
            [button("Добавить профиль", "pm:add"), button("Открыть список", "pm:list:0:watch")],
            [button("Последние изменения", "pm:recent:0:watch")], [button("К разделу профилей", "pm:nav:home")]))

    async def render_list(self, chat_id, message_id, page, source="watch"):
        owner_id = self.owner(chat_id)
        rows = self.repo.list(owner_id); total = len(rows); page = max(0, min(page, max(0, (total-1)//PAGE_SIZE)))
        shown = rows[page*PAGE_SIZE:(page+1)*PAGE_SIZE]
        lines = [f"{icon('list')} <b>Мои профили</b>\nОткрой профиль, чтобы увидеть историю или остановить наблюдение.", ""]
        buttons = []
        for row in shown:
            changed = self.repo.history(owner_id, row["user_id"], limit=1)
            state_icon = icon("success" if changed else "error")
            lines.append(f"{icon('profiles')} {escape(self.row_name(row))}\n{icon('check')} Проверка: {stamp(row['last_checked_at'])}"
                         f"\n{icon('history')} Изменения: {state_icon} {'Есть' if changed else 'Нет'}")
            buttons.append([button(self.row_name(row)[:32], f"pm:user:{row['user_id']}:{page}:{source}")])
        if not shown: lines.append("Пока нет профилей. Нажми «Добавить профиль», чтобы начать.")
        nav = []
        if page: nav.append(button("◀", f"pm:list:{page-1}:{source}"))
        if (page+1)*PAGE_SIZE < total: nav.append(button("▶", f"pm:list:{page+1}:{source}"))
        if nav: buttons.append(nav)
        buttons.append([button("Добавить профиль", "pm:add")])
        buttons.append([button("◀ Назад", f"pm:nav:{'home' if source == 'main' else source}")])
        await self.edit_text(chat_id, message_id, "\n".join(lines), keyboard(*buttons))

    async def render_user(self, chat_id, message_id, user_id, page, source="watch", notice=None):
        row = self.repo.get(self.owner(chat_id), user_id)
        if not row: return await self.render_list(chat_id, message_id, page)
        name = " ".join(x for x in (row["first_name"], row["last_name"]) if x)
        name_line = f"{icon('card')} <b>{escape(name)}</b>" if name else f"{icon('no_name')} Без имени"
        username_line = f"{icon('username_info')} @{escape(row['username'])}" if row["username"] else f"{icon('no_username')} Без username"
        bio = row["bio"]
        bio_line = escape(bio[:300]) if bio else f"{icon('unknown_value')} Не указано или недоступно"
        text = (f"{name_line}\n{username_line}\n\n{icon('info')} Статус: "
                f"{'отслеживается' if row['enabled'] else 'отключён'}\n{icon('tools')} Описание: {bio_line}"
                f"\n{icon('history')} Последняя проверка: {stamp(row['last_checked_at'])}"
                f"\n{icon('date')} Дата добавления: {stamp(row['added_at'], True)}")
        if row["last_error"]: text += "\nПоследняя проверка не удалась. Попробуй «Проверить сейчас» позже."
        if notice: text += "\n\n" + notice
        await self.edit_text(chat_id, message_id, text, keyboard(
            [button("История изменений", f"pm:hist:{user_id}:0:{page}:{source}"), button("Сохранённые фото", f"pm:photos:{user_id}:0:{page}:{source}")],
            [button("Проверить сейчас", f"pm:check:{user_id}:{page}:{source}")],
            [button("Остановить наблюдение", f"pm:askoff:{user_id}:{page}:{source}")], [button("◀ Назад", f"pm:list:{page}:{source}")]))

    async def render_history(self, chat_id, message_id, user_id, page, list_page=0, source="watch"):
        title=f"{icon('history')} <b>История профиля</b>\n\n"
        content,more=self.history_caption_page(self.owner(chat_id),user_id,page,900-telegram_length(title,'HTML'))
        text = title + (content or f"{icon('empty_history')} История пуста")
        nav = []
        if page: nav.append(button("◀", f"pm:hist:{user_id}:{page-1}:{list_page}:{source}"))
        if more: nav.append(button("▶", f"pm:hist:{user_id}:{page+1}:{list_page}:{source}"))
        buttons = [nav] if nav else []
        buttons.append([button("◀ Назад", f"pm:user:{user_id}:{list_page}:{source}")])
        await self.edit_text(chat_id, message_id, text, keyboard(*buttons))

    async def render_recent(self, chat_id, message_id, page, source="watch"):
        title=f"{icon('history')} <b>Последние изменения</b>\n\n"
        content,more=self.history_caption_page(self.owner(chat_id),None,page,900-telegram_length(title,'HTML'))
        text = title + (content or f"{icon('empty_history')} История пуста")
        nav = []
        if page: nav.append(button("◀", f"pm:recent:{page-1}:{source}"))
        if more: nav.append(button("▶", f"pm:recent:{page+1}:{source}"))
        buttons = [nav] if nav else []
        buttons.append([button("◀ Назад", f"pm:nav:{'home' if source == 'main' else source}")])
        await self.edit_text(chat_id, message_id, text, keyboard(*buttons), banner='events')

    async def render_photos(self, chat_id, message_id, user_id, index, list_page=0, source="watch"):
        photos = self.repo.photos(self.owner(chat_id), user_id)
        if not photos:
            return await self.edit_text(chat_id, message_id, f"{icon('no_photos')} Сохранённых аватарок нет.", keyboard([button("◀ Назад", f"pm:user:{user_id}:{list_page}:{source}")]))
        index = max(0, min(index, len(photos)-1)); row = photos[index]
        caption = (f"{icon('photos')} <b>Аватарки</b>\n{icon('info')} Версия {index+1} из {len(photos)}"
                   f"\n{icon('time')} Обнаружена: {stamp(row['created_at'], True)}")
        nav = []
        if index: nav.append(button("Предыдущее фото", f"pm:photos:{user_id}:{index-1}:{list_page}:{source}"))
        if index+1 < len(photos): nav.append(button("Следующее фото", f"pm:photos:{user_id}:{index+1}:{list_page}:{source}"))
        buttons = [nav] if nav else []
        buttons.append([button("◀ К профилю", f"pm:user:{user_id}:{list_page}:{source}")])
        path = row["local_path"]
        if path and Path(path).exists():
            with open(path, "rb") as image:
                media = types.InputMediaPhoto(image, caption=caption, parse_mode="HTML")
                await edit_photo_screen(self.bot,chat_id,message_id,media,keyboard(*buttons))
        else:
            await self.edit_text(chat_id, message_id, caption + f"\n{icon('warning')} Файл недоступен.", keyboard(*buttons))

    async def render_settings(self, chat_id, message_id):
        row = self.repo.settings(self.owner(chat_id))
        mins = max(1, row['interval_seconds'] // 60)
        if mins < 60:
            interval = f'{mins} мин'
        elif mins % 60 == 0:
            hours = mins // 60
            interval = '1 час' if hours == 1 else f'{hours} ч'
        else:
            interval = f'{mins // 60} ч {mins % 60} мин'
        format_name = 'кратко' if row['notification_format']=='compact' else 'подробно'
        text = (f"{icon('settings')} <b>Настройки наблюдения</b>\n\n"
                f"<b>Уведомления о профилях:</b> {'включены' if row['notifications'] else 'выключены'}\n"
                f"<b>Проверка:</b> каждые {interval}\n"
                f"<b>Новые фото:</b> {'сохраняются' if row['keep_photos'] else 'не сохраняются'}\n"
                f"<b>Текст уведомлений:</b> {format_name}\n\n"
                'Эти настройки относятся к профилям. Уведомления о сообщениях настраиваются в главном меню бота.')
        await self.edit_text(chat_id, message_id, text, keyboard(
            [button('Уведомления о профилях', 'pm:settings:notify')],
            [button('Как часто проверять', 'pm:settings:interval')],
            [button('Сохранять новые фото', 'pm:settings:photos')],
            [button('Вид уведомлений', 'pm:settings:format')],
            [button('К разделу профилей', 'pm:nav:home')]), banner='settings')

    async def render_setting(self, chat_id, message_id, field):
        from ui_text import menu_html
        row = self.repo.settings(self.owner(chat_id))
        if field == 'notify':
            text = ('Уведомления о профилях\n\n'
                    + ('Сейчас включены.' if row['notifications'] else 'Сейчас выключены.')
                    + ' При выключении наблюдение продолжится, но бот не будет присылать найденные изменения.')
            rows = [[button('Присылать изменения', 'pm:set:notify:1')], [button('Не присылать изменения', 'pm:set:notify:0')]]
        elif field == 'interval':
            text = 'Как часто проверять профили\n\nВыбери промежуток между проверками. Если Telegram ограничит запросы, проверка может произойти позже.'
            rows = [[button('Каждые 5 минут', 'pm:set:interval:300'), button('Каждые 15 минут', 'pm:set:interval:900')],
                    [button('Каждые 30 минут', 'pm:set:interval:1800'), button('Каждый час', 'pm:set:interval:3600')]]
        elif field == 'photos':
            text = ('Сохранение фото профилей\n\n'
                    + ('Новые фото сохраняются.' if row['keep_photos'] else 'Новые фото не сохраняются.')
                    + ' Выключение остановит сохранение новых версий. Уже сохранённые фото останутся до истечения срока хранения или удаления твоих данных.')
            rows = [[button('Сохранять новые фото', 'pm:set:photos:1')], [button('Не сохранять новые фото', 'pm:set:photos:0')]]
        elif field == 'format':
            text = 'Вид уведомлений о профилях\n\nКратко: только изменившиеся поля. Подробно: больше сведений о профиле и изменениях.'
            rows = [[button('Кратко', 'pm:set:format:compact'), button('Подробно', 'pm:set:format:detailed')]]
        else:
            return await self.render_settings(chat_id, message_id)
        rows.append([button('К настройкам наблюдения', 'pm:nav:settings')])
        await self.edit_text(chat_id, message_id, menu_html(text), keyboard(*rows), banner='notifications' if field=='notify' else 'settings')

    async def render_tools(self, chat_id, message_id):
        text = f"{icon('tools')} <b>Инструменты</b>"
        if self.profile_access(chat_id):
            rows = self.repo.list(self.owner(chat_id)); errors = sum(bool(r["last_error"]) for r in rows)
            text += f"\n\n{icon('list')} Профилей: {len(rows)}\n{icon('warning')} Ошибок проверки: {errors}"
        await self.edit_text(chat_id, message_id, text, keyboard(
                                 [button("Статистика", "bt:stats:0")],
                                 [button("К разделу профилей", "pm:nav:home")]))

    async def send_html(self, chat_id, text):
        for part in split_html(text,4096):
            await call_ui(self.bot,chat_id,self.bot.send_message,chat_id,part,parse_mode='HTML',reply_markup=menu_keyboard(None))

    def history_caption_page(self, owner, user_id, page, budget):
        # Stream one batch at a time, retaining every field. An oversized batch
        # can continue on the next caption with balanced HTML and no truncation.
        current='';index=0;batch=0
        while True:
            rows=self.repo.history_page(owner,user_id,page=batch,batches=1)
            if not rows:break
            batch+=1
            for part in split_html(self.history_text(rows),budget):
                combined=current+'\n\n'+part if current else part
                if current and telegram_length(combined,'HTML')>budget:
                    if index==page:return current,True
                    index+=1;current=part
                else:current=combined
        return (current,False) if index==page else ('',False)

    async def edit_text(self, chat_id, message_id, text, markup, banner=None):
        return await edit_text_screen(self.bot,chat_id,message_id,truncate_html(text,3800),markup)

    @staticmethod
    def row_name(row):
        name = " ".join(x for x in (row["first_name"], row["last_name"]) if x)
        return "@" + row["username"] if row["username"] else (name or str(row["user_id"]))

    def owner(self, actor_id):
        owner_id = self._resolve_owner(actor_id)
        if owner_id is None:
            raise KeyError(actor_id)
        return owner_id

    @staticmethod
    def history_text(rows):
        if not rows: return ""
        groups = []
        for row in rows:
            if not groups or groups[-1][0] != row["batch_id"]:
                groups.append((row["batch_id"], row["created_at"], []))
            groups[-1][2].append(row)
        chunks = []
        for _, created, items in groups:
            lines = [f"<b>{stamp(created, True)}</b>"]
            for item in items:
                icon_key = {"username": "username", "first_name": "name", "last_name": "name",
                            "bio": "bio", "photo_id": "avatar"}.get(item["field"], "history")
                lines.append(f"{icon(icon_key)} {FIELD_NAMES.get(item['field'], item['field'])}: "
                             f"{escape(display_value(item['field'], item['old_value'],limit=None))} → "
                             f"{escape(display_value(item['field'], item['new_value'],limit=None))}")
            chunks.append("\n".join(lines))
        return "\n\n".join(chunks)
