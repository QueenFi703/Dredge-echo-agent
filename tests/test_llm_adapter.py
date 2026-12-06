import os
import sys
import types
import unittest
from unittest.mock import patch

from bridge.llm_adapter import (
    LLMAdapter,
    LLMBackendError,
    LLMCompletionError,
    nebius_completion_budgets,
)


class _FakeCompletions:
    def __init__(self, calls):
        self._calls = calls

    def create(self, **kwargs):
        self._calls.append(kwargs)
        message = types.SimpleNamespace(content="token factory response")
        return types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=message, finish_reason="stop")]
        )


class _SequenceCompletions:
    def __init__(self, calls, responses):
        self._calls = calls
        self._responses = iter(responses)

    def create(self, **kwargs):
        self._calls.append(kwargs)
        content, finish_reason = next(self._responses)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(
            message=types.SimpleNamespace(content=content),
            finish_reason=finish_reason,
        )])


class _FakeOpenAI:
    clients = []

    def __init__(self, **kwargs):
        self.options = kwargs
        self.calls = []
        self.chat = types.SimpleNamespace(completions=_FakeCompletions(self.calls))
        self.__class__.clients.append(self)


class _SequenceOpenAI(_FakeOpenAI):
    responses = []

    def __init__(self, **kwargs):
        self.options = kwargs
        self.calls = []
        self.chat = types.SimpleNamespace(
            completions=_SequenceCompletions(self.calls, self.__class__.responses)
        )
        self.__class__.clients.append(self)


class NebiusBackendTests(unittest.TestCase):
    def setUp(self):
        _FakeOpenAI.clients.clear()

    def test_nebius_uses_token_factory_endpoint_model_and_key(self):
        fake_module = types.SimpleNamespace(OpenAI=_FakeOpenAI)
        env = {
            "NEBIUS_API_KEY": "test-key\n",
            "NEBIUS_MODEL": "org/test-model\r\n",
            "NEBIUS_BASE_URL": "https://api.tokenfactory.nebius.com/v1/\n",
        }

        with patch.dict(os.environ, env, clear=True), patch.dict(
            sys.modules, {"openai": fake_module}
        ):
            result = LLMAdapter(backend="nebius").generate(
                "summarize", source_value="an execution trace"
            )

        self.assertEqual(result, "token factory response")
        client = _FakeOpenAI.clients[0]
        self.assertEqual(client.options["api_key"], "test-key")
        self.assertEqual(
            client.options["base_url"], "https://api.tokenfactory.nebius.com/v1"
        )
        self.assertEqual(client.calls[0]["model"], "org/test-model")
        self.assertEqual(client.calls[0]["messages"][0]["role"], "user")

    def test_constructor_model_overrides_environment_model(self):
        fake_module = types.SimpleNamespace(OpenAI=_FakeOpenAI)
        env = {"NEBIUS_API_KEY": "test-key", "NEBIUS_MODEL": "env-model"}

        with patch.dict(os.environ, env, clear=True), patch.dict(
            sys.modules, {"openai": fake_module}
        ):
            LLMAdapter(backend="nebius", model="explicit-model").generate("infer")

        self.assertEqual(_FakeOpenAI.clients[0].calls[0]["model"], "explicit-model")

    def test_nebius_applies_output_token_cap(self):
        fake_module = types.SimpleNamespace(OpenAI=_FakeOpenAI)
        env = {"NEBIUS_API_KEY": "test-key"}
        with patch.dict(os.environ, env, clear=True), patch.dict(
            sys.modules, {"openai": fake_module}
        ):
            LLMAdapter(backend="nebius", model="test-model", max_tokens=800).generate("infer")
        self.assertEqual(_FakeOpenAI.clients[0].calls[0]["max_tokens"], 800)

    def test_reasoning_models_receive_completion_aware_budgets(self):
        self.assertEqual(
            nebius_completion_budgets("zai-org/GLM-5.3", 2048),
            (4096, 8192),
        )
        self.assertEqual(
            nebius_completion_budgets("zai-org/GLM-5.3-Flash", 2048),
            (4096, 8192),
        )
        self.assertEqual(
            nebius_completion_budgets(
                "nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B", 2048
            ),
            (2048, 8192),
        )

    def test_nebius_retries_a_length_truncated_completion_with_larger_budget(self):
        _SequenceOpenAI.responses = [("truncated", "length"), ("complete", "stop")]
        fake_module = types.SimpleNamespace(OpenAI=_SequenceOpenAI)
        env = {"NEBIUS_API_KEY": "test-key"}
        with patch.dict(os.environ, env, clear=True), patch.dict(
            sys.modules, {"openai": fake_module}
        ):
            result = LLMAdapter(
                backend="nebius", model="test-model", max_tokens=800
            ).generate("infer")
        self.assertEqual(result, "complete")
        self.assertEqual(
            [call["max_tokens"] for call in _SequenceOpenAI.clients[-1].calls],
            [800, 1600],
        )

    def test_nemotron_retries_reasoning_only_response_with_room_for_final_json(self):
        _SequenceOpenAI.responses = [(None, "length"), ('{"claims":[]}', "stop")]
        fake_module = types.SimpleNamespace(OpenAI=_SequenceOpenAI)
        with patch.dict(os.environ, {"NEBIUS_API_KEY": "test-key"}, clear=True), patch.dict(
            sys.modules, {"openai": fake_module}
        ):
            result = LLMAdapter(
                backend="nebius",
                model="nvidia/NVIDIA-Nemotron-3-Nano-30B-A3B",
                max_tokens=2048,
            ).generate("verify_material_claims")
        self.assertEqual(result, '{"claims":[]}')
        client = _SequenceOpenAI.clients[-1]
        self.assertEqual([call["max_tokens"] for call in client.calls], [2048, 8192])
        self.assertEqual(client.calls[0]["messages"], client.calls[1]["messages"])

    def test_nebius_rejects_repeated_truncated_completions(self):
        _SequenceOpenAI.responses = [("partial", "length"), ("still partial", "length")]
        fake_module = types.SimpleNamespace(OpenAI=_SequenceOpenAI)
        with patch.dict(os.environ, {"NEBIUS_API_KEY": "test-key"}, clear=True), patch.dict(
            sys.modules, {"openai": fake_module}
        ):
            with self.assertRaises(LLMCompletionError):
                LLMAdapter(
                    backend="nebius", model="test-model", max_tokens=800
                ).generate("infer")

    def test_nebius_requires_api_key(self):
        with patch.dict(os.environ, {"NEBIUS_MODEL": "test-model"}, clear=True):
            with self.assertRaisesRegex(LLMBackendError, "NEBIUS_API_KEY"):
                LLMAdapter(backend="nebius").generate("infer")

    def test_nebius_requires_model(self):
        with patch.dict(os.environ, {"NEBIUS_API_KEY": "test-key"}, clear=True):
            with self.assertRaisesRegex(LLMBackendError, "Nebius model"):
                LLMAdapter(backend="nebius").generate("infer")


if __name__ == "__main__":
    unittest.main()
