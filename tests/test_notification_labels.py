import ast
from pathlib import Path
import unittest


class NotificationLabelsTests(unittest.TestCase):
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
