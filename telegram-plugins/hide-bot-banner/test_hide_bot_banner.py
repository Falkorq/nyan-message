# -*- coding: utf-8 -*-
"""Unit tests for hide_bot_banner.py using pure stdlib stubs (no Java)."""

import ast
import hashlib
import importlib.util
import sys
import types
import unittest
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent
PLUGIN_PY = PLUGIN_DIR / "hide_bot_banner.py"
PLUGIN_FILE = PLUGIN_DIR / "hide_bot_banner.plugin"

EXPECTED_METADATA = {
    "__id__": "hide_bot_banner",
    "__name__": "Hide Bot Banner",
    "__author__": "@Falkorq",
    "__version__": "1.0.0",
    "__icon__": "exteraPlugins/1",
    "__permissions__": ["hooks"],
    "__category__": ["appearance"],
}
FORBIDDEN_METADATA = (
    "__app_version__",
    "__min_version__",
    "__sdk_version__",
    "__desktop__",
    "__desktop_min_version__",
    "__requirements__",
)


class FakeBasePlugin:
    def __init__(self):
        self.id = ""
        self.logs = []
        self.hook_calls = []
        self.hook_all_calls = []
        self.unhook_calls = []
        self.unhook_result = object()
        self.hook_all_result = ["exd_alias_1"]
        self.hook_error = None
        self.hook_all_error = None

    def log(self, message):
        self.logs.append(str(message))

    def hook_method(self, method, replacement):
        if self.hook_error is not None:
            raise self.hook_error
        self.hook_calls.append((method, replacement))
        return self.unhook_result

    def hook_all_methods(self, class_name, method_name, handler):
        if self.hook_all_error is not None:
            raise self.hook_all_error
        self.hook_all_calls.append((class_name, method_name, handler))
        return self.hook_all_result

    def unhook_method(self, unhook):
        self.unhook_calls.append(unhook)


class FakeMethodReplacement:
    def replace_hooked_method(self, param):
        raise NotImplementedError


class FakeMethodHook:
    def before_hooked_method(self, param):
        raise NotImplementedError


class FakeParam:
    def __init__(self):
        self.result = "unchanged"
        self.return_early = False

    def setResult(self, value):
        self.result = value
        self.return_early = True


def make_base_plugin_stub():
    module = types.ModuleType("base_plugin")
    module.BasePlugin = FakeBasePlugin
    module.MethodReplacement = FakeMethodReplacement
    module.MethodHook = FakeMethodHook
    return module


def make_hook_utils_stub(method=None, error=None, with_get_method=True):
    module = types.ModuleType("hook_utils")
    module.calls = []

    def get_method(*args, **kwargs):
        module.calls.append((args, kwargs))
        if error is not None:
            raise error
        return method

    if with_get_method:
        module.get_method = get_method
    return module


def make_client_utils_stub(desktop=False):
    module = types.ModuleType("client_utils")
    if desktop:
        module.IS_DESKTOP = True
    return module


def make_java_reflection_stub():
    """Fake java.lang.Class + method for testing the AyuGram reflection fallback."""
    fake_method = types.SimpleNamespace(accessible=False)

    def set_accessible(flag):
        fake_method.accessible = bool(flag)

    fake_method.setAccessible = set_accessible
    calls = []

    class FakeClazz:
        def getDeclaredMethod(self, name, *args):
            calls.append(("getDeclaredMethod", name, args))
            return fake_method

    class FakeClass:
        @staticmethod
        def forName(name):
            calls.append(("forName", name))
            return FakeClazz()

    java_module = types.ModuleType("java")
    lang_module = types.ModuleType("java.lang")
    lang_module.Class = FakeClass
    java_module.lang = lang_module
    return java_module, lang_module, fake_method, calls


def load_plugin(desktop=False, method=None, error=None, hook_error=None,
                hook_all_error=None, hook_all_result=None, with_hook_utils=True,
                with_get_method=True, with_java_reflection=False):
    """Load the plugin by path with stubbed SDK modules; no real Java is touched."""
    base_stub = make_base_plugin_stub()
    hook_stub = make_hook_utils_stub(method=method, error=error, with_get_method=with_get_method)
    reflection = make_java_reflection_stub() if with_java_reflection else None
    saved = {
        name: sys.modules.get(name)
        for name in ("base_plugin", "hook_utils", "client_utils", "java", "java.lang")
    }

    sys.modules["base_plugin"] = base_stub
    sys.modules["client_utils"] = make_client_utils_stub(desktop=desktop)
    if with_hook_utils:
        sys.modules["hook_utils"] = hook_stub
    else:
        sys.modules.pop("hook_utils", None)
    if reflection is not None:
        sys.modules["java"], sys.modules["java.lang"] = reflection[0], reflection[1]
    else:
        sys.modules.pop("java", None)
        sys.modules.pop("java.lang", None)

    module_name = "_hide_bot_banner_under_test"
    try:
        spec = importlib.util.spec_from_file_location(module_name, PLUGIN_PY)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        for name, value in saved.items():
            if value is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = value

    plugin_classes = [
        value
        for value in vars(module).values()
        if isinstance(value, type)
        and issubclass(value, base_stub.BasePlugin)
        and value is not base_stub.BasePlugin
    ]
    assert len(plugin_classes) == 1, f"expected one BasePlugin subclass, got {plugin_classes}"
    plugin = plugin_classes[0]()
    plugin.hook_error = hook_error
    plugin.hook_all_error = hook_all_error
    if hook_all_result is not None:
        plugin.hook_all_result = hook_all_result
    return types.SimpleNamespace(
        module=module,
        plugin=plugin,
        base_stub=base_stub,
        hook_stub=hook_stub,
        reflection=reflection,
    )


class MetadataTests(unittest.TestCase):
    def test_metadata_values_are_literal_and_complete(self):
        tree = ast.parse(PLUGIN_PY.read_text(encoding="utf-8"))
        assignments = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                if node.targets[0].id.startswith("__"):
                    assignments[node.targets[0].id] = node.value

        for key, expected in EXPECTED_METADATA.items():
            self.assertIn(key, assignments, f"missing metadata {key}")
            value = ast.literal_eval(assignments[key])
            self.assertEqual(value, expected, key)

        description = ast.literal_eval(assignments["__description__"])
        self.assertIsInstance(description, str)
        self.assertTrue(description.strip())
        self.assertTrue(any("А" <= ch <= "я" for ch in description), "description must be Russian")
        self.assertIn("Chat Automation", description)

        loaded = load_plugin(desktop=False, method=object())
        for key in FORBIDDEN_METADATA:
            self.assertNotIn(key, assignments, f"{key} must not be defined")
            with self.assertRaises(AttributeError):
                getattr(loaded.module, key)

    def test_no_exd_runtime_import_in_source(self):
        tree = ast.parse(PLUGIN_PY.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                self.assertNotIn("exd_runtime", [alias.name.split(".")[0] for alias in node.names])
            elif isinstance(node, ast.ImportFrom):
                self.assertNotEqual(node.module, "exd_runtime")
                self.assertNotIn("exd_runtime", [alias.name for alias in node.names])

    def test_exactly_one_base_plugin_subclass(self):
        loaded = load_plugin(desktop=False, method=object())
        self.assertIsInstance(loaded.plugin, loaded.base_stub.BasePlugin)
        self.assertTrue(callable(loaded.plugin.on_plugin_load))
        self.assertTrue(callable(loaded.plugin.on_plugin_unload))

    def test_replacement_is_method_replacement_noop(self):
        loaded = load_plugin(desktop=False, method=object())
        replacement = loaded.module._CreateBizBotButtonReplacement()
        self.assertIsInstance(replacement, loaded.base_stub.MethodReplacement)
        self.assertIsNone(replacement.replace_hooked_method(object()))


class AndroidPathTests(unittest.TestCase):
    def test_android_calls_get_method_and_registers_replacement(self):
        target_method = object()
        loaded = load_plugin(desktop=False, method=target_method)
        self.assertFalse(loaded.module.DESKTOP)

        loaded.plugin.on_plugin_load()

        self.assertEqual(
            loaded.hook_stub.calls,
            [(("org.telegram.ui.ChatActivity", "createBizBotButton"), {})],
        )
        self.assertEqual(loaded.plugin.hook_all_calls, [])
        self.assertEqual(len(loaded.plugin.hook_calls), 1)
        hooked_method, replacement = loaded.plugin.hook_calls[0]
        self.assertIs(hooked_method, target_method)
        self.assertIsInstance(replacement, loaded.base_stub.MethodReplacement)
        self.assertIsInstance(replacement, loaded.module._CreateBizBotButtonReplacement)
        self.assertIsNone(replacement.replace_hooked_method(object()))
        self.assertIs(loaded.plugin._unhook, loaded.plugin.unhook_result)
        self.assertTrue(any("hooked" in line.lower() for line in loaded.plugin.logs))

    def test_missing_method_logs_and_does_not_crash(self):
        loaded = load_plugin(desktop=False, method=None)

        loaded.plugin.on_plugin_load()

        self.assertEqual(
            loaded.hook_stub.calls,
            [(("org.telegram.ui.ChatActivity", "createBizBotButton"), {})],
        )
        self.assertEqual(loaded.plugin.hook_calls, [])
        self.assertIsNone(loaded.plugin._unhook)
        self.assertTrue(loaded.plugin.logs)
        joined = " ".join(loaded.plugin.logs)
        self.assertIn("createBizBotButton", joined)
        self.assertIn("not found", joined)

        loaded.plugin.on_plugin_unload()
        self.assertEqual(loaded.plugin.unhook_calls, [])

    def test_get_method_exception_logs_and_does_not_crash(self):
        loaded = load_plugin(desktop=False, error=RuntimeError("reflection boom"))

        loaded.plugin.on_plugin_load()

        self.assertEqual(loaded.plugin.hook_calls, [])
        self.assertIsNone(loaded.plugin._unhook)
        self.assertTrue(any("reflection boom" in line for line in loaded.plugin.logs))

    def test_hook_method_returning_none_logs_warning(self):
        loaded = load_plugin(desktop=False, method=object())
        loaded.plugin.unhook_result = None

        loaded.plugin.on_plugin_load()

        self.assertEqual(len(loaded.plugin.hook_calls), 1)
        self.assertIsNone(loaded.plugin._unhook)
        self.assertTrue(any("returned no handle" in line for line in loaded.plugin.logs))

    def test_hook_method_exception_logs_and_does_not_crash(self):
        loaded = load_plugin(
            desktop=False, method=object(), hook_error=RuntimeError("hook boom")
        )

        loaded.plugin.on_plugin_load()

        self.assertEqual(len(loaded.plugin.hook_calls), 0)
        self.assertIsNone(loaded.plugin._unhook)
        self.assertTrue(any("hook boom" in line for line in loaded.plugin.logs))

    def test_hook_utils_without_get_method_falls_back_to_java_reflection(self):
        loaded = load_plugin(
            desktop=False, with_get_method=False, with_java_reflection=True
        )
        self.assertFalse(hasattr(loaded.hook_stub, "get_method"))
        sys.modules["java"], sys.modules["java.lang"] = loaded.reflection[0], loaded.reflection[1]
        try:
            loaded.plugin.on_plugin_load()
        finally:
            sys.modules.pop("java", None)
            sys.modules.pop("java.lang", None)

        self.assertEqual(len(loaded.plugin.hook_calls), 1)
        hooked_method, _replacement = loaded.plugin.hook_calls[0]
        self.assertIs(hooked_method, loaded.reflection[2])
        self.assertTrue(hooked_method.accessible)
        self.assertEqual(loaded.reflection[3][0], ("forName", "org.telegram.ui.ChatActivity"))
        self.assertTrue(any("hooked" in line.lower() for line in loaded.plugin.logs))

    def test_hook_utils_without_get_method_and_no_java_logs_warning(self):
        loaded = load_plugin(desktop=False, with_get_method=False, with_java_reflection=False)

        loaded.plugin.on_plugin_load()

        self.assertEqual(loaded.plugin.hook_calls, [])
        self.assertIsNone(loaded.plugin._unhook)
        self.assertTrue(any("not found" in line for line in loaded.plugin.logs))

    def test_missing_hook_utils_with_reflection_still_hooks(self):
        loaded = load_plugin(
            desktop=False, with_hook_utils=False, with_java_reflection=True
        )
        sys.modules["java"], sys.modules["java.lang"] = loaded.reflection[0], loaded.reflection[1]
        try:
            loaded.plugin.on_plugin_load()
        finally:
            sys.modules.pop("java", None)
            sys.modules.pop("java.lang", None)

        self.assertIsNone(loaded.module.hook_utils)
        self.assertEqual(len(loaded.plugin.hook_calls), 1)
        self.assertIs(loaded.plugin.hook_calls[0][0], loaded.reflection[2])

    def test_missing_hook_utils_without_java_logs_and_does_not_crash(self):
        loaded = load_plugin(desktop=False, with_hook_utils=False, with_java_reflection=False)

        loaded.plugin.on_plugin_load()

        self.assertIsNone(loaded.module.hook_utils)
        self.assertEqual(loaded.plugin.hook_calls, [])
        self.assertIsNone(loaded.plugin._unhook)
        self.assertTrue(any("not found" in line for line in loaded.plugin.logs))

    def test_reload_releases_previous_hook_first(self):
        loaded = load_plugin(desktop=False, method=object())
        first_token = object()
        second_token = object()
        loaded.plugin.unhook_result = first_token
        loaded.plugin.on_plugin_load()

        loaded.plugin.unhook_result = second_token
        loaded.plugin.on_plugin_load()

        self.assertEqual(loaded.plugin.unhook_calls, [first_token])
        self.assertIs(loaded.plugin._unhook, second_token)
        self.assertEqual(len(loaded.plugin.hook_calls), 2)


class DesktopPathTests(unittest.TestCase):
    def test_desktop_hooks_alias_and_suppresses_show(self):
        loaded = load_plugin(desktop=True, method=object())
        self.assertTrue(loaded.module.DESKTOP)

        loaded.plugin.on_plugin_load()

        self.assertEqual(loaded.hook_stub.calls, [])
        self.assertEqual(loaded.plugin.hook_calls, [])
        self.assertEqual(len(loaded.plugin.hook_all_calls), 1)
        class_name, method_name, handler = loaded.plugin.hook_all_calls[0]
        self.assertEqual(class_name, "org.telegram.ui.Components.AnimatedLinearLayout")
        self.assertEqual(method_name, "setViewVisible")
        self.assertIsInstance(handler, loaded.base_stub.MethodHook)
        self.assertIsInstance(handler, loaded.module._SuppressBizBotBarShow)

        param = FakeParam()
        handler.before_hooked_method(param)
        self.assertIsNone(param.result)
        self.assertTrue(param.return_early)

        self.assertIs(loaded.plugin._unhook, loaded.plugin.hook_all_result)
        joined = " ".join(loaded.plugin.logs)
        self.assertIn("exDesktop", joined)
        self.assertIn("hooked", joined)

        loaded.plugin.on_plugin_unload()
        self.assertEqual(loaded.plugin.unhook_calls, [loaded.plugin.hook_all_result])

    def test_desktop_empty_alias_result_logs_warning(self):
        loaded = load_plugin(desktop=True, method=object(), hook_all_result=[])

        loaded.plugin.on_plugin_load()

        self.assertIsNone(loaded.plugin._unhook)
        self.assertEqual(loaded.plugin.hook_calls, [])
        self.assertTrue(any("was not hooked" in line for line in loaded.plugin.logs))

    def test_desktop_unsupported_handle_is_failure_and_cleaned_up(self):
        unsupported = ["exd_unsupported"]
        loaded = load_plugin(desktop=True, method=object(), hook_all_result=unsupported)

        loaded.plugin.on_plugin_load()

        self.assertIsNone(loaded.plugin._unhook)
        self.assertTrue(any("was not hooked" in line for line in loaded.plugin.logs))
        self.assertFalse(any("is hidden" in line for line in loaded.plugin.logs))
        self.assertEqual(loaded.plugin.unhook_calls, [unsupported])

    def test_desktop_hook_all_exception_logs_and_does_not_crash(self):
        loaded = load_plugin(desktop=True, hook_all_error=RuntimeError("alias boom"))

        loaded.plugin.on_plugin_load()

        self.assertIsNone(loaded.plugin._unhook)
        self.assertTrue(any("alias boom" in line for line in loaded.plugin.logs))

    def test_desktop_load_works_without_hook_utils_module(self):
        loaded = load_plugin(desktop=True, with_hook_utils=False)

        loaded.plugin.on_plugin_load()

        self.assertTrue(loaded.module.DESKTOP)
        self.assertIsNone(loaded.module.hook_utils)
        self.assertEqual(len(loaded.plugin.hook_all_calls), 1)
        self.assertEqual(loaded.plugin.hook_calls, [])
        self.assertTrue(any("exDesktop" in line for line in loaded.plugin.logs))


class UnloadTests(unittest.TestCase):
    def test_unload_unhooks_exactly_once(self):
        loaded = load_plugin(desktop=False, method=object())
        loaded.plugin.on_plugin_load()
        token = loaded.plugin.unhook_result
        self.assertIs(loaded.plugin._unhook, token)

        loaded.plugin.on_plugin_unload()
        self.assertEqual(loaded.plugin.unhook_calls, [token])
        self.assertIsNone(loaded.plugin._unhook)

        loaded.plugin.on_plugin_unload()
        self.assertEqual(loaded.plugin.unhook_calls, [token])

    def test_unload_before_load_is_safe(self):
        loaded = load_plugin(desktop=False, method=object())
        loaded.plugin.on_plugin_unload()
        self.assertEqual(loaded.plugin.unhook_calls, [])


class PackagingTests(unittest.TestCase):
    def test_plugin_file_is_byte_identical_to_py(self):
        self.assertTrue(PLUGIN_PY.is_file())
        self.assertTrue(PLUGIN_FILE.is_file())
        py_bytes = PLUGIN_PY.read_bytes()
        plugin_bytes = PLUGIN_FILE.read_bytes()
        self.assertTrue(py_bytes)
        self.assertEqual(py_bytes, plugin_bytes)
        self.assertEqual(
            hashlib.sha256(py_bytes).hexdigest(),
            hashlib.sha256(plugin_bytes).hexdigest(),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
