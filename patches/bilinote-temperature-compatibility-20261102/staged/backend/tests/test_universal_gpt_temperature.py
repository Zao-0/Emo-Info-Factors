"""Offline regression for provider rejection of a custom temperature.

Only the actual constructor and temperature retry methods are compiled from
the repository source. No app initialization, credentials, SDK or network is
needed; calls go to a deterministic fake completions client.
"""
import ast
import contextlib
import io
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


def _load_temperature_methods():
    source = Path(__file__).resolve().parents[1] / "app/gpt/universal_gpt.py"
    module = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    original = next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == "UniversalGPT")
    names = {"__init__", "_is_temperature_unsupported_error", "_do_create"}
    methods = [node for node in original.body if isinstance(node, ast.FunctionDef) and node.name in names]
    if {node.name for node in methods} != names:
        raise AssertionError("Expected temperature methods were not found")
    subset = ast.ClassDef(name="UniversalGPT", bases=[], keywords=[], body=methods, decorator_list=[])
    compiled = ast.fix_missing_locations(ast.Module(body=[subset], type_ignores=[]))
    namespace = {"os": os, "Path": Path}
    exec(compile(compiled, str(source), "exec"), namespace)
    return namespace["UniversalGPT"]


UniversalGPT = _load_temperature_methods()


class FakeCompletions:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if not self.outcomes:
            raise AssertionError("Unexpected extra retry")
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class TestUniversalGPTTemperature(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        environment = patch.dict(os.environ, {"NOTE_OUTPUT_DIR": self.directory.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.messages = [{"role": "user", "content": [
            {"type": "text", "text": "保留原请求"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,ZmFrZQ==", "detail": "auto"}},
        ]}]

    def make_gpt(self, outcomes, model="kimi-k3", **kwargs):
        completions = FakeCompletions(outcomes)
        client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        return UniversalGPT(client, model=model, **kwargs), completions

    def call(self, gpt):
        with contextlib.redirect_stdout(io.StringIO()):
            return gpt._do_create(self.messages)

    def test_exact_kimi_error_omits_temperature_without_changing_messages(self):
        error = RuntimeError("Error code: 400 - Parameter 'temperature'=0.7 is not supported for kimi-k3 model")
        response = object()
        gpt, completions = self.make_gpt([error, response])
        self.assertIs(self.call(gpt), response)
        self.assertEqual(len(completions.calls), 2)
        self.assertEqual(completions.calls[0]["temperature"], 0.7)
        self.assertNotIn("temperature", completions.calls[1])
        self.assertEqual(completions.calls[1]["model"], "kimi-k3")
        self.assertIs(completions.calls[0]["messages"], self.messages)
        self.assertIs(completions.calls[1]["messages"], self.messages)
        self.assertEqual(gpt.temperature, 0.7)

    def test_supported_other_model_keeps_default_0_7_and_one_call(self):
        response = object()
        gpt, completions = self.make_gpt([response], model="other-model")
        self.assertIs(self.call(gpt), response)
        self.assertEqual(len(completions.calls), 1)
        self.assertEqual(completions.calls[0]["temperature"], 0.7)

    def test_explicit_temperature_is_preserved_when_supported(self):
        response = object()
        gpt, completions = self.make_gpt([response], model="other-model", temperature=0.3)
        self.assertIs(self.call(gpt), response)
        self.assertEqual(completions.calls[0]["temperature"], 0.3)

    def test_previous_temperature_error_phrases_still_retry(self):
        for message in ["temperature does not support 0.7", "temperature unsupported_value", "temperature only the default value is allowed"]:
            with self.subTest(message=message):
                response = object()
                gpt, completions = self.make_gpt([RuntimeError(message), response])
                self.assertIs(self.call(gpt), response)
                self.assertNotIn("temperature", completions.calls[1])

    def test_unrelated_or_noncompatibility_errors_are_not_retried(self):
        for message in ["Image input is not supported", "model is not supported", "Invalid API key",
                        "temperature must be between 0 and 2", "temperature has an invalid type"]:
            with self.subTest(message=message):
                error = RuntimeError(message)
                gpt, completions = self.make_gpt([error])
                with self.assertRaises(RuntimeError) as raised:
                    self.call(gpt)
                self.assertIs(raised.exception, error)
                self.assertEqual(len(completions.calls), 1)

    def test_second_failure_propagates_without_a_third_call(self):
        first = RuntimeError("Parameter 'temperature'=0.7 is not supported for kimi-k3 model")
        second = RuntimeError("Image input is not supported")
        gpt, completions = self.make_gpt([first, second])
        with self.assertRaises(RuntimeError) as raised:
            self.call(gpt)
        self.assertIs(raised.exception, second)
        self.assertEqual(len(completions.calls), 2)
        self.assertNotIn("temperature", completions.calls[1])


if __name__ == "__main__":
    unittest.main()
