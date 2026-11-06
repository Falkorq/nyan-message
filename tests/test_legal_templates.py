"""Document structure and factual safeguards for the onboarding samples."""
import os
import re
from pathlib import Path
import unittest
from unittest.mock import patch
from html.parser import HTMLParser
from public_pages import render_public_page
from memberships import TERMS_VERSION


class Headings(HTMLParser):
    def __init__(self):
        super().__init__();self.active=False;self.values=[]
    def handle_starttag(self,tag,attrs):
        if tag=='h2':self.active=True
    def handle_endtag(self,tag):
        if tag=='h2':self.active=False
    def handle_data(self,data):
        if self.active:self.values.append(data)


class LegalTemplateTests(unittest.TestCase):
    def page(self,key,**env):
        with patch.dict(os.environ,env,clear=True):return render_public_page(key)

    def test_public_documents_describe_only_public_product(self):
        for key in ('help','privacy','terms'):
            text=self.page(key).casefold()
            for private_term in ('mtproto','мониторинг профил','наблюдение за профил','снимки профил','история профил','закрытой группы','закрытая история профил'):
                self.assertNotIn(private_term,text)
            for internal_detail in ('aes-256','100 000','панель доступна','финансового журнала','журнал финансовых','сессионные файлы','токен','случайный ключ','миграционные копии','в памяти процесса','очередь уведомлений'):
                self.assertNotIn(internal_detail,text)

    def test_policy_seven_sections_and_agreement_ten(self):
        for key,count,title in [('privacy',7,'Политика конфиденциальности'),('terms',10,'Пользовательское соглашение')]:
            text=self.page(key);parser=Headings();parser.feed(text)
            self.assertEqual(len(parser.values),count)
            self.assertEqual([h.split('.')[0] for h in parser.values],[str(i) for i in range(1,count+1)])
            self.assertIn('<h1>'+title+'</h1>',text)
            self.assertIn('6 ноября 2026 года',text)
            self.assertIn('https://stats.nyaaa.moe',text)
            self.assertIn('https://t.me/nyaaa_moe',text)
            for placeholder in ['ваш сайт','ваш бот','Укажите актуальную дату','16 октября 2026']:
                self.assertNotIn(placeholder,text)

    def test_real_capabilities_retention_and_financial_records_disclosed(self):
        text=self.page('privacy',RETENTION_DAYS='42')
        for value in ['42 дней','90 дней','180 дней','тексты переписок ему не передаются','IP-адрес','Сведения об оплате','/terms','id="deletion"']:
            self.assertIn(value,text)

    def test_dynamic_prices_and_terms_version_agree_with_checkout(self):
        text=self.page('terms',PRO_PRICE_RUB='199',PRO_PRICE_STARS='179')
        self.assertNotIn('179 Telegram Stars',text);self.assertIn('199 ₽',text)
        self.assertIn(TERMS_VERSION,text)
        self.assertIn('179 ⭐ за каждые 30 дней',text)
        self.assertIn('с автоматическим продлением',text)
        self.assertIn('покупка разовая, продление выполняется вручную',text)
        self.assertIn('этот способ уже включён',text)
        self.assertIn('Этот срок не прекращает',text)
        self.assertIn('id="purchase"',text)
        self.assertNotIn('возврат денежных средств после предоставления доступа не осуществляется',text)

    def test_optional_platega_methods_prices_and_no_customer_surcharge(self):
        text=self.page('terms')
        self.assertNotIn('149 Telegram Stars',text)
        self.assertEqual(text.count('Telegram Stars'),2)
        self.assertIn('8.2.</span> Для оплаты используются Telegram Stars и иные способы',text)
        self.assertIn('Администрация получает сведения о заказе и платеже',text)
        self.assertIn('Полные банковские реквизиты',text)
        self.assertIn('149 ₽ за 30 дней',text)
        self.assertIn('Систему быстрых платежей (СБП)',text)
        self.assertIn('криптовалютные платежи через доступных провайдеров, включая Platega',text)
        self.assertIn('Эти способы доступны только тогда, когда предложены на экране оплаты',text)
        self.assertIn('итоговая сумма и валюта отображаются до подтверждения покупки',text)
        self.assertIn('Доступ активируется после подтверждения провайдера',text)
        self.assertNotIn('8,5%',text);self.assertNotIn('5%',text)

    def test_operator_and_contact_are_escaped_and_site_is_configurable(self):
        text=self.page('terms',SERVICE_OPERATOR_NAME='<operator>',SUPPORT_CONTACT='<script>bad</script>',PUBLIC_SITE_URL='https://docs.example.test')
        self.assertIn('&lt;operator&gt;',text);self.assertIn('&lt;script&gt;',text)
        self.assertNotIn('<script>',text)
        self.assertIn('https://docs.example.test',text)
        self.assertNotIn('Администрация и исполнитель услуг: .',text)
        text=self.page('terms',SERVICE_OPERATOR_NAME='ООО «сервис пользователя»')
        self.assertIn('ООО «сервис пользователя»',text)

    def test_clause_hierarchy_is_sequential_and_has_no_bullet_or_definition_lists(self):
        for key,sections in [('privacy',7),('terms',10)]:
            text=self.page(key)
            self.assertNotIn('<ul>',text);self.assertNotIn('<li>',text);self.assertNotIn('<dl>',text)
            for n,body in enumerate(re.findall(r'<section\b[^>]*>(.*?)</section>',text,re.S),1):
                counters={};seen=set()
                tokens=re.findall(r'<h3[^>]*>([\d.]+) |class="clause-number">([\d.]+)</span>',body)
                for heading,paragraph in tokens:
                    value=(heading or paragraph).rstrip('.')
                    parts=tuple(map(int,value.split('.')))
                    self.assertEqual(parts[0],n)
                    self.assertNotIn(parts,seen)
                    parent=parts[:-1]
                    if len(parts)>2:self.assertIn(parent,seen)
                    self.assertEqual(parts[-1],counters.get(parent,0)+1)
                    counters[parent]=parts[-1];seen.add(parts)
                self.assertTrue(seen)
            self.assertEqual(n,sections)
        self.assertIn('5.1.1.</span> Срок хранения текстов',self.page('privacy'))

    def test_exported_markdown_uses_the_same_numbered_provisions(self):
        import tempfile
        from scripts.export_public_documents import export_documents
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{},clear=True):
            folder=Path(directory)
            export_documents(folder)
            for key,name in [('privacy','Политика конфиденциальности.md'),('terms','Пользовательское соглашение.md')]:
                text=(folder/name).read_text(encoding='utf-8')
                self.assertFalse(re.search(r'^[-*] ',text,re.M))
                self.assertFalse(re.search(r'^### [^\d]',text,re.M))
                html_numbers=re.findall(r'class="clause-number">([\d.]+)</span>',self.page(key))
                self.assertEqual(re.findall(r'^(\d+\.\d+(?:\.\d+)?\.) ',text,re.M),html_numbers)
