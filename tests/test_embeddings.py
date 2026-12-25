"""embed() / aembed() (#156)."""

import asyncio
import os
import tempfile
import unittest
from collections import UserList

import httpx

from llm_ai_api import BadRequestError, EmbeddingResult, LLMConfigError, LLMError, llm, register_provider

from tests.helpers import FreshRecorder, Recorder, json_response
from tests.test_register_provider import _forget


def payload(*vectors, **extra):
    data = [
        {"object": "embedding", "index": i, "embedding": v} for i, v in enumerate(vectors)
    ]
    return dict(
        {"object": "list", "model": "emb-x", "data": data,
         "usage": {"prompt_tokens": 5, "total_tokens": 5}},
        **extra,
    )


class EmbedTest(unittest.TestCase):
    def make(self, data=None, spec="openai:emb", **kw):
        rec = Recorder(json_response(payload([0.1, -0.2]) if data is None else data))
        return llm(spec, api_key="k", transport=rec.transport, lang="en", **kw), rec

    def test_single_string(self):
        m, rec = self.make()
        r = m.embed("犬")
        self.assertIsInstance(r, EmbeddingResult)
        self.assertEqual(r.embedding, [0.1, -0.2])
        self.assertEqual(r.embeddings, [[0.1, -0.2]])
        self.assertEqual(r.model, "emb-x")
        self.assertEqual(r.usage.input_tokens, 5)
        self.assertIsNone(r.usage.output_tokens)
        self.assertEqual(r.raw["object"], "list")
        self.assertEqual(str(rec.requests[0].url), "https://api.openai.com/v1/embeddings")
        self.assertEqual(rec.requests[0].headers["authorization"], "Bearer k")
        self.assertEqual(rec.body(), {"model": "emb", "input": "犬"})

    def test_list_is_returned_in_input_order(self):
        data = payload([1.0], [2.0], [3.0])
        data["data"].reverse()
        m, rec = self.make(data)
        self.assertEqual(m.embed(("a", "b", "c")).embeddings, [[1.0], [2.0], [3.0]])
        self.assertEqual(rec.body()["input"], ["a", "b", "c"])

    def test_missing_index_uses_the_position(self):
        data = payload([1.0], [2.0])
        for item in data["data"]:
            del item["index"]
        m, _ = self.make(data)
        self.assertEqual(m.embed(["a", "b"]).embeddings, [[1.0], [2.0]])

    def test_dimensions_and_extra(self):
        m, rec = self.make()
        extra = {"dimensions": 3, "user": "u"}
        m.embed("a", dimensions=2, extra=extra)
        self.assertEqual(rec.body(), {"model": "emb", "input": "a", "dimensions": 3, "user": "u"})
        self.assertEqual(extra, {"dimensions": 3, "user": "u"})

    def test_token_array_through_extra_is_one_input(self):
        m, rec = self.make()
        self.assertEqual(m.embed("", extra={"input": [1, 2, 3]}).embedding, [0.1, -0.2])
        self.assertEqual(rec.body()["input"], [1, 2, 3])

    def test_chat_defaults_are_not_sent(self):
        m, rec = self.make(system="s", temperature=0.5, max_tokens=9, extra={"user": "u"})
        m.embed("a")
        self.assertEqual(rec.body(), {"model": "emb", "input": "a"})

    def test_timeout_reaches_httpx(self):
        m, rec = self.make()
        m.embed("a", timeout=7)
        self.assertEqual(rec.requests[0].extensions["timeout"]["read"], 7)

    def test_bad_arguments_send_nothing(self):
        m, rec = self.make()
        for bad in ([], (), None, 1, b"a", {"a": 1}, ["a", 1], [["a"]]):
            with self.subTest(bad=bad), self.assertRaises(LLMConfigError) as cm:
                m.embed(bad)
            self.assertEqual(cm.exception.code, "invalid_option")
        with self.assertRaises(LLMConfigError) as cm:
            m.embed("a", extra=["x"])
        self.assertEqual(cm.exception.code, "invalid_option")
        self.assertEqual(rec.requests, [])

    def test_anthropic_is_rejected_before_sending(self):
        m, rec = self.make(spec="anthropic:claude-x")
        with self.assertRaises(LLMConfigError) as cm:
            m.embed("a")
        self.assertEqual(cm.exception.code, "unsupported_modality")
        self.assertIn("anthropic", str(cm.exception))
        with self.assertRaises(LLMConfigError) as cm:
            asyncio.run(m.aembed("a"))
        self.assertEqual(cm.exception.code, "unsupported_modality")
        self.assertEqual(rec.requests, [])

    def test_response_that_does_not_match_the_input(self):
        def item(index, vector):
            return {"index": index, "embedding": vector}

        cases = {
            "no data": {},
            "not a list": {"data": {}},
            "too few": payload([1.0]),
            "too many": payload([1.0], [2.0], [3.0]),
            "not an object": {"data": [1, 2]},
            "duplicate index": {"data": [item(0, [1.0]), item(0, [2.0])]},
            "index out of range": {"data": [item(0, [1.0]), item(2, [2.0])]},
            "negative index": {"data": [item(0, [1.0]), item(-1, [2.0])]},
            "bool index": {"data": [item(0, [1.0]), item(True, [2.0])]},
            "base64": {"data": [item(0, "SECRET"), item(1, "SECRET")]},
            "empty vector": payload([1.0], []),
            "non-number": payload([1.0], [None]),
            "different sizes": payload([1.0, 2.0], [1.0]),
            "too large int": payload([1.0], [10**400]),
        }
        for name, data in cases.items():
            m, _ = self.make(data)
            with self.subTest(name), self.assertRaises(LLMError) as cm:
                m.embed(["a", "b"])
            self.assertEqual(cm.exception.code, "invalid_json_response")
            self.assertNotIn("SECRET", str(cm.exception))

    def test_non_finite_numbers(self):
        for number in ("1e400", "-1e400", "NaN", "Infinity"):
            content = '{"data": [{"index": 0, "embedding": [1, %s]}]}' % number
            rec = Recorder(httpx.Response(200, content=content.encode()))
            m = llm("openai:emb", api_key="k", transport=rec.transport, lang="en")
            with self.subTest(number), self.assertRaises(LLMError) as cm:
                m.embed("a")
            self.assertEqual(cm.exception.code, "invalid_json_response")

    def test_any_sequence_of_strings(self):
        m, rec = self.make()
        m.embed(UserList(["a"]))
        self.assertEqual(rec.body()["input"], ["a"])

    def test_extra_input_changed_while_the_request_is_in_flight(self):
        texts = []

        def handler(request):
            texts.append("late")
            return json_response(payload([1.0], [2.0]))

        async def run():
            async with llm("openai:emb", api_key="k", transport=httpx.MockTransport(handler)) as m:
                return await m.aembed("", extra={"input": texts})

        for call in ("sync", "async"):
            texts[:] = ["a", "b"]
            with self.subTest(call):
                if call == "sync":
                    with llm("openai:emb", api_key="k", transport=httpx.MockTransport(handler)) as m:
                        r = m.embed("", extra={"input": texts})
                else:
                    r = asyncio.run(run())
                self.assertEqual(r.embeddings, [[1.0], [2.0]])
                self.assertEqual(len(texts), 3)

    def test_missing_usage_and_model(self):
        m, _ = self.make({"data": [{"embedding": [1]}]})
        r = m.embed("a")
        self.assertIsNone(r.usage)
        self.assertIsNone(r.model)

    def test_api_error(self):
        rec = Recorder(json_response({"error": {"message": "no such model"}}, status=400))
        m = llm("openai:emb", api_key="k", transport=rec.transport, lang="en")
        with self.assertRaises(BadRequestError):
            m.embed("a")

    def test_openai_compatible_urls(self):
        for spec, url in {
            "openrouter:openai/emb": "https://openrouter.ai/api/v1/embeddings",
            "google:emb": "https://generativelanguage.googleapis.com/v1beta/openai/embeddings",
            "ollama:emb:latest": "http://localhost:11434/v1/embeddings",
            "lmstudio:emb": "http://localhost:1234/v1/embeddings",
        }.items():
            with self.subTest(spec):
                m, rec = self.make(spec=spec, base_url=url[: -len("/embeddings")])
                m.embed("a")
                self.assertEqual(str(rec.requests[0].url), url)
                self.assertEqual(rec.body()["model"], spec.split(":", 1)[1])

    def test_registered_providers(self):
        for name, api_format in (("emb-oa", "openai"), ("emb-an", "anthropic")):
            register_provider(name, base_url="https://e.example/v1", api_format=api_format)
            self.addCleanup(_forget, name)
        m, rec = self.make(spec="emb-oa:v")
        self.assertEqual(m.embed("a").embedding, [0.1, -0.2])
        self.assertEqual(str(rec.requests[0].url), "https://e.example/v1/embeddings")
        m, _ = self.make(spec="emb-an:v")
        with self.assertRaises(LLMConfigError):
            m.embed("a")

    def test_async_matches_sync_and_is_not_cached_or_logged(self):
        rec = FreshRecorder(lambda: json_response(payload([1.0], [2.0])))
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "log.jsonl")
            m = llm("openai:emb", api_key="k", transport=rec.transport,
                    cache=os.path.join(d, "c.db"), log=log)

            async def run():
                async with m:
                    return await m.aembed(["a", "b"], dimensions=1, extra={"user": "u"}, timeout=7)

            sync = m.embed(["a", "b"], dimensions=1, extra={"user": "u"}, timeout=7)
            self.assertEqual(asyncio.run(run()), sync)
            self.assertFalse(os.path.exists(log) and os.path.getsize(log))
        self.assertEqual(len(rec.requests), 2)
        self.assertEqual(rec.body(0), rec.body(1))
        self.assertEqual(rec.requests[1].extensions["timeout"]["read"], 7)


if __name__ == "__main__":
    unittest.main()
