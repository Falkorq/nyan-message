import ast
from pathlib import Path
import unittest

from notification_actions import media_caption
from product_copy import FIRST_DELETE_NOTE


class NotificationLabelsTests(unittest.TestCase):
    def test_file_captions_are_human_and_never_media_placeholders(self):
        self.assertEqual(media_caption({'type':'photo'}),'Фото')
        self.assertEqual(media_caption({'type':'video'}),'Видео')
        self.assertEqual(media_caption({'type':'voice','metadata':{'duration':14}}),'Голосовое 0:14')
        self.assertEqual(media_caption({'type':'video_note','metadata':{'duration':8}}),'Кружок')
        self.assertEqual(media_caption({'type':'document','caption':'договор'}),'Файл · подпись: договор')
        self.assertNotIn('[медиа]',media_caption({'type':'photo'}))
        self.assertEqual(FIRST_DELETE_NOTE,
            'Кстати, это первое удаление, которое я увидел. Дальше буду присылать все.')

    def test_real_notification_formatter_has_readable_media_types(self):
        source=Path(__file__).resolve().parents[1]/'app.py'
        function=next(node for node in ast.parse(source.read_text(encoding='utf-8')).body
                      if isinstance(node,ast.FunctionDef) and node.name=='describe')
        context={}
        exec(compile(ast.Module(body=[function],type_ignores=[]),str(source),'exec'),context)
        describe=context['describe']
        for kind,label in [('voice','Голосовое сообщение'),('video_note','Видеосообщение')]:
            self.assertEqual(describe({'type':kind}),label)
            self.assertIn('Подпись: пример',describe({'type':kind,'caption':'пример'}))
        self.assertEqual(describe({'type':'text','text':'Исходный текст'}),'Исходный текст')
