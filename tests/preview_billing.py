"""Render actual Telegram text/keyboards for visual review, using synthetic data."""
import asyncio
import json
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from html import escape
from billing import Billing
from billing_ui import BillingUI
from memberships import Memberships
from stars_payments import StarsPayments
from test_subscription_ui import TestSubscriptionUI, DEFAULT_TEST_ACCOUNT
from playwright.sync_api import sync_playwright


async def payloads():
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    try:
        actor = 101
        bot = SimpleNamespace(send_message=AsyncMock())
        billing = Billing(Memberships(db), {actor:actor}, {
            'cryptobot':SimpleNamespace(name='cryptobot',label='Crypto Bot'),
            'xrocket':SimpleNamespace(name='xrocket',label='xRocket')})
        ui = BillingUI(bot, billing, StarsPayments(bot, billing))
        ui.test_controls = TestSubscriptionUI(bot, billing, {1}, test_account=actor)
        result = []
        with patch('billing_ui.public_url', side_effect=lambda page:'https://stats.nyaaa.moe/'+page):
            for label, screen in [('Подписка',ui.screen),('Выбор оплаты',ui.payment_choices),('Тест',ui.test_controls.screen)]:
                await screen(actor)
                call = bot.send_message.await_args
                text = call.args[1]
                rows = call.kwargs['reply_markup'].to_dict()['inline_keyboard']
                assert len(rows) <= 5
                assert len(text) < 900
                result.append((label,text,rows))
        return result
    finally:
        db.close()


if __name__ == '__main__':
    out = Path('outputs/billing-ux')
    out.mkdir(parents=True,exist_ok=True)
    panels = []
    banner = (Path('assets/banners/menu.png').resolve()).as_uri()
    def button_html(button):
        icon = Path('outputs/emoji-packs')/(button.get('icon_custom_emoji_id', '')+'.webp')
        picture = '<img alt="" src="'+icon.resolve().as_uri()+'">' if icon.is_file() else ''
        return '<div class="button">'+picture+escape(button['text'])+'</div>'
    for label,text,rows in asyncio.run(payloads()):
        def text_icon(match):
            path=Path('outputs/emoji-packs')/(match[1]+'.webp')
            return '<img class="text-icon" alt="" src="'+path.resolve().as_uri()+'">' if path.is_file() else match[2]
        text=re.sub(r'<tg-emoji emoji-id="(\d+)">(.*?)</tg-emoji>',text_icon,text)
        keyboard = ''.join('<div class="row">'+''.join(button_html(b) for b in row)+'</div>' for row in rows)
        panels.append('<section><h2>'+escape(label)+'</h2><div class="message"><img src="'+banner+'"><div class="text">'+text.replace('\n','<br>')+'</div></div>'+keyboard+'</section>')
    html = '''<!doctype html><html lang="ru"><meta charset="utf-8"><title>Предпросмотр клавиатур</title><style>
    *{box-sizing:border-box}body{margin:0;padding:24px;background:#101e26;color:#f0f5f8;font:15px/1.5 Arial,sans-serif}header{max-width:1200px;margin:0 auto 24px;color:#b4c5cf}main{display:flex;gap:24px;align-items:start;max-width:1200px;margin:auto}section{width:360px;flex:0 0 360px}h2{font-size:16px;color:#a8c1ce;margin:0 0 12px}.message{background:#1c333f;border-radius:12px 12px 4px 4px;overflow:hidden}.message img{display:block;width:100%}.text{padding:16px}.row{display:flex;gap:3px;margin-top:3px}.button{flex:1;min-width:0;min-height:44px;display:flex;align-items:center;justify-content:center;text-align:center;background:#223e4b;padding:8px;font-weight:600;font-size:14px;border-radius:4px}a{color:#7dcbf5;text-decoration:none}header strong{color:#f0f5f8}@media(max-width:600px){body{padding:16px}main{display:block}section{width:100%;margin-bottom:32px}}
    .button img{width:20px;height:20px;object-fit:contain;margin-right:7px;flex-shrink:0}
    .message .text img.text-icon{display:inline;width:20px;height:20px;vertical-align:-4px;margin-right:4px}
    </style><header><strong>Проверка содержания и клавиатур</strong><br>Синтетический предпросмотр. Оформление реального Telegram зависит от клиента.</header><main>'''+''.join(panels)+'</main></html>'
    page_path = out/'preview.html'
    page_path.write_text(html,encoding='utf-8')
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
        page = browser.new_page(viewport={'width':1220,'height':1050})
        page.goto(page_path.resolve().as_uri())
        page.wait_for_load_state('networkidle')
        page.screenshot(path=str(out/'preview.png'),full_page=True)
        for width in (320,390):
            page.set_viewport_size({'width':width,'height':844})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert page.locator('.button img').count()>=10
            page.screenshot(path=str(out/f'preview-{width}.png'),full_page=True)
        browser.close()
    print(str((out/'preview.png').resolve()))
