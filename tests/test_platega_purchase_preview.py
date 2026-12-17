"""Purchase UI keeps SBP unavailable until Platega is configured."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from billing import Billing
from billing_ui import BillingUI
from memberships import Memberships, TERMS_VERSION
from payment_providers import Platega, PlategaCrypto
from stars_payments import StarsPayments
from release_support import Harness
from billing_icons import ICONS, payment_text, payment_button
from public_ui import PublicUI


class PlategaPurchasePreviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h=Harness();self.addCleanup(self.h.close)
        self.billing=Billing(Memberships(self.h.db),self.h.routes)
        self.h.bot.answer_callback_query=AsyncMock()
        self.h.bot.send_invoice=AsyncMock()
        self.ui=BillingUI(self.h.bot,self.billing,StarsPayments(self.h.bot,self.billing))
        self.callbacks=[]
        self.h.bot.message_handler=lambda **kwargs:lambda fn:fn
        def register(**kwargs):
            def decorate(fn):self.callbacks.append(fn);return fn
            return decorate
        self.h.bot.callback_query_handler=register
        self.ui.register()
        self.env=patch('billing_ui.public_url',side_effect=lambda page:'https://example.test/'+page)
        self.env.start();self.addCleanup(self.env.stop)

    def last(self):
        call=self.h.bot.send_message.await_args
        return call.args[1],call.kwargs['reply_markup'].to_dict()['inline_keyboard']

    async def test_summary_has_no_price_before_payment_method_is_chosen(self):
        await self.ui.screen(100)
        text,rows=self.last()
        self.assertNotIn('149 ₽',text)
        self.assertNotIn('199 Stars',text)
        self.assertNotIn('Pro · 149 ⭐',text)
        self.assertTrue(any(b['text']=='Выбрать Pro' and b.get('callback_data')=='bill:pay' for row in rows for b in row))

    async def test_no_provider_keys_explain_unavailable_and_sbp_has_no_action(self):
        self.ui.stars=None
        await self.ui.screen(100)
        self.assertIn('bill:pay',str(self.last()[1]))
        await self.ui.payment_choices(100)
        text,rows=self.last()
        self.assertNotIn('149 ₽',text)
        self.assertNotIn('скоро',text)
        self.assertNotIn('bill:rubles',str(rows))
        self.assertNotIn('Platega',text)
        self.assertNotIn('Оплатить • СБП НСПК',str(rows))
        self.assertIn('нет доступных способов оплаты',text)
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM purchase_orders').fetchone()[0],0)

    async def test_complete_path_stub_does_not_charge_or_grant_pro(self):
        for action in ('bill:pay','bill:rubles','bill:sbp','bill:platega'):
            await self.callbacks[0](SimpleNamespace(id='synthetic',data=action,from_user=SimpleNamespace(id=100),
                message=SimpleNamespace(chat=SimpleNamespace(type='private',id=100))))
        text,rows=self.last()
        self.assertIn('временно недоступна',text)
        self.assertIn('149 ₽ за 30 дней',text)
        self.assertIn('bill:pay',str(rows))
        self.h.bot.send_invoice.assert_not_awaited()
        self.assertFalse(self.billing.memberships.pro(1))
        self.assertEqual(self.h.db.execute('SELECT COUNT(*) FROM purchase_orders').fetchone()[0],0)

    async def test_foreign_and_group_callback_do_not_render_private_purchase(self):
        for chat,kind in ((300,'private'),(100,'group')):
            await self.callbacks[0](SimpleNamespace(id='synthetic',data='bill:sbp',from_user=SimpleNamespace(id=100),
                message=SimpleNamespace(chat=SimpleNamespace(type=kind,id=chat))))
        self.h.bot.send_message.assert_not_awaited()

    async def test_configured_platega_button_creates_order_with_provider_expiry(self):
        provider=Platega('11111111-1111-4111-8111-111111111111','synthetic','https://example.test/help')
        provider.request=AsyncMock(return_value=dict(transactionId='22222222-2222-4222-8222-222222222222',
            redirect='https://pay.platega.io/test',expiresIn='00:15:00',status='PENDING'))
        self.billing.providers={'platega':provider}
        self.ui.stars=None
        await self.ui.payment_choices(100)
        text,rows=self.last()
        self.assertNotIn('скоро',text)
        self.assertNotIn('Криптовалюта',text)
        self.assertEqual(rows[0][0]['callback_data'],'bill:buy:platega')
        self.assertEqual(rows[0][0]['icon_custom_emoji_id'],ICONS['rubles'])
        await self.callbacks[0](SimpleNamespace(id='synthetic',data='bill:buy:platega',from_user=SimpleNamespace(id=100),
            message=SimpleNamespace(chat=SimpleNamespace(type='private',id=100))))
        text,rows=self.last()
        self.assertEqual(rows[0][0]['url'],'https://pay.platega.io/test')
        order=dict(self.h.db.execute('SELECT * FROM purchase_orders').fetchone())
        self.assertEqual(order['terms_version'],TERMS_VERSION)
        self.assertEqual(order['owner_id'],1)
        self.assertEqual(order['expires_at']-order['issued_at'],900)
        self.assertFalse(self.billing.memberships.pro(1))

    async def test_payment_choices_have_consistent_labels_and_distinct_icons(self):
        self.billing.providers={name:SimpleNamespace(name=name,label=label) for name,label in [('cryptobot','Crypto Bot'),('xrocket','xRocket')]}
        await self.ui.payment_choices(100)
        text,rows=self.last()
        methods=[b for row in rows for b in row if b.get('callback_data','').startswith(('bill:buy:','bill:stars:'))]
        self.assertEqual([b['text'] for b in methods],[
            'Включить автосписание · 199 Stars','Crypto Bot','xRocket'])
        self.assertTrue(all(len(row)==1 for row in rows))
        self.assertEqual([b['icon_custom_emoji_id'] for b in methods],[
            ICONS['stars'],ICONS['cryptobot'],ICONS['xrocket']])
        self.assertIn('149 ₽',text);self.assertIn('199 Stars',text)
        self.assertIn(ICONS['pro'],text)
        self.assertNotIn('кнопка показывает',text)

    async def test_buyer_fee_total_visible_before_and_after_invoice_creation(self):
        provider=Platega('11111111-1111-4111-8111-111111111111','synthetic',
                         'https://example.test/help',buyer_fee_percent='4.5')
        provider.request=AsyncMock(return_value=dict(transactionId='22222222-2222-4222-8222-222222222222',
            redirect='https://pay.platega.io/test',expiresIn='00:15:00',status='PENDING'))
        self.billing.providers={'platega':provider}
        self.ui.stars=None
        await self.ui.payment_choices(100)
        text,rows=self.last()
        self.assertIn('155.71 ₽',text)
        self.assertIn('С комиссией СБП',text)
        await self.callbacks[0](SimpleNamespace(id='synthetic',data='bill:buy:platega',from_user=SimpleNamespace(id=100),
            message=SimpleNamespace(chat=SimpleNamespace(type='private',id=100))))
        text,rows=self.last()
        self.assertIn('155.71 RUB',text)
        self.assertIn('Стоимость Pro: 149.00 ₽',text)
        self.assertEqual(rows[0][0]['text'],'Оплатить 155.71 ₽')

    async def test_crypto_platega_choice_and_invoice_show_equivalent_and_crypto_button(self):
        provider=PlategaCrypto('11111111-1111-4111-8111-111111111111','synthetic',
            'https://example.test/help',buyer_fee_percent='5')
        provider.request=AsyncMock(return_value=dict(transactionId='22222222-2222-4222-8222-222222222222',
            redirect='https://pay.platega.io/crypto',status='PENDING',expiresIn='00:15:00.1234567'))
        self.billing.providers={'platega_crypto':provider}
        self.ui.stars=None
        await self.ui.payment_choices(100)
        text,rows=self.last()
        self.assertIn('156.45 ₽',text)
        button=next(row[0] for row in rows if row[0].get('callback_data')=='bill:buy:platega_crypto')
        self.assertIn('Platega',button['text'])
        self.assertEqual(button['icon_custom_emoji_id'],ICONS['payment'])
        await self.callbacks[0](SimpleNamespace(id='synthetic',data='bill:buy:platega_crypto',from_user=SimpleNamespace(id=100),
            message=SimpleNamespace(chat=SimpleNamespace(type='private',id=100))))
        text,rows=self.last()
        self.assertIn('Эквивалент к оплате: <b>156.45 RUB',text)
        self.assertIn('Монету, сеть и сумму',text)
        self.assertEqual(rows[0][0]['text'],'Оплатить криптовалютой')
        self.assertEqual(rows[0][0]['url'],'https://pay.platega.io/crypto')

    def test_pro_never_uses_the_stars_payment_icon(self):
        self.assertNotEqual(ICONS['pro'],ICONS['stars'])
        for title in ('Подписка','Pro на 30 дней','Больше о ваших переписках'):
            text=payment_text('<b>'+title+'</b>\n\nОписание')
            self.assertIn(ICONS['pro'],text);self.assertNotIn(ICONS['stars'],text)
        for action in ('bill:pay','testsub:pro30','testsub:pro5m'):
            self.assertEqual(payment_button('Pro',action).to_dict()['icon_custom_emoji_id'],ICONS['pro'])
        ui=PublicUI(self.h.bot,self.h.db,self.h.routes,{},self.h.product,self.h.inbox,None,None,None)
        self.assertEqual(ui.button('Моя подписка',callback_data='bill:menu').to_dict()['icon_custom_emoji_id'],ICONS['pro'])
