"""Providers that run a command (claude-code / codex / agy), against fake commands."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

from llm_ai_api import APITimeoutError, LLMConfigError, LLMError, llm

MESSAGES = [{"role": "user", "content": "q"}]

# Records its arguments, stdin, environment and files, then answers like the real command.
FAKE = """\
    #!{python}
    import json, os, sys, time
    name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
    here = os.path.dirname(os.path.abspath(sys.argv[0]))
    mode = open(os.path.join(here, "mode")).read()
    def out(value):
        print(json.dumps(value))
    if args == ["auth", "status"]:
        if mode == "badstatus":
            print("not JSON")
            sys.exit(0)
        method = {{"apikey": "api_key", "oauth": "oauth_token"}}.get(mode, "claude.ai")
        out({{"loggedIn": mode != "logout", "authMethod": method}})
        sys.exit(1 if mode == "logout" else 0)
    if args == ["login", "status"]:
        print("Logged in using " + ("an API key" if mode == "apikey" else "ChatGPT"), file=sys.stderr)
        sys.exit(1 if mode == "logout" else 0)
    if args == ["features", "list"]:
        print("apps  stable  true\\nshell_tool  stable  true\\nother  stable  true")
        sys.exit(0)
    files = {{f: open(f, encoding="utf-8").read() for f in os.listdir(".")}}
    with open(os.path.join(here, "calls"), "a") as f:
        f.write(json.dumps({{"args": args, "stdin": sys.stdin.buffer.read().decode("utf-8"),
                             "env": sorted(os.environ), "files": files, "cwd": os.getcwd(),
                             "pid": os.getpid()}}) + "\\n")
    if mode == "slow":
        time.sleep(60)
    bad = mode == "error"
    if name == "claude":
        out({{"type": "result", "is_error": bad, "result": "bad model" if bad else "pong", "stop_reason": "end_turn",
             "usage": {{"input_tokens": 2, "output_tokens": 4, "cache_read_input_tokens": 0,
                       "cache_creation_input_tokens": 645}},
             "modelUsage": {{"claude-haiku-5-5": {{}}}}}})
    elif name == "codex":
        if mode == "early-error":
            out({{"type": "error", "message": "Reconnecting... 1/5"}})
            out({{"type": "error", "message": "early failure"}})
            sys.exit(1)
        if bad:
            out({{"type": "turn.failed", "error": {{"message": "bad model"}}}})
        else:
            out({{"type": "item.completed", "item": {{"type": "agent_message", "text": "thinking"}}}})
            out({{"type": "item.completed", "item": {{"type": "agent_message", "text": "pong"}}}})
            out({{"type": "turn.completed", "usage": {{"input_tokens": 9, "cached_input_tokens": 3,
                 "output_tokens": 5, "reasoning_output_tokens": 1}}}})
    else:
        if bad:
            out({{"event": "result", "result": {{"status": "ERROR", "error": "bad model\\nAvailable: x"}}}})
        else:
            out({{"event": "init", "init": {{}}}})
            out({{"event": "result", "result": {{"status": "SUCCESS", "response": "pong\\n",
                 "usage": {{"input_tokens": 9, "output_tokens": 5, "thinking_tokens": 1}}}}}})
    sys.exit(1 if bad else 0)
"""

PROVIDERS = {"claude-code": "claude", "codex": "codex", "agy": "agy"}


@unittest.skipUnless(os.name == "posix", "the fake commands are POSIX scripts")
class FakeCommands:
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.bin = folder.name
        for command in PROVIDERS.values():
            path = os.path.join(self.bin, command)
            with open(path, "w") as f:
                f.write(textwrap.dedent(FAKE).format(python=sys.executable))
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        self.set_mode("ok")
        env = {
            "PATH": self.bin, "OPENAI_API_KEY": "k", "ANTHROPIC_API_KEY": "k", "GEMINI_API_KEY": "k",
            "KEPT": "yes",
        }  # fmt: skip
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_mode(self, mode):
        with open(os.path.join(self.bin, "mode"), "w") as f:
            f.write(mode)

    def calls(self):
        try:
            with open(os.path.join(self.bin, "calls")) as f:
                return [json.loads(line) for line in f]
        except FileNotFoundError:
            return []

    def assertGone(self, pid):
        for _ in range(100):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        self.fail("the command is still running")

    def assertCode(self, code, call, *args, **kwargs):
        with self.assertRaises(LLMError) as ctx:
            call(*args, **kwargs)
        self.assertEqual(ctx.exception.code, code)
        return ctx.exception


class CLITest(FakeCommands, unittest.TestCase):
    def test_ask(self):
        for provider in PROVIDERS:
            with self.subTest(provider), llm(provider + ":m1", system="Be brief", cache=None, log=None) as m:
                self.assertEqual(m.ask("質問"), "pong")
                call = self.calls()[-1]
                self.assertIn("--model=m1", call["args"])
                sent = call["stdin"] if provider != "agy" else json.loads(call["stdin"])["message"]["content"]
                self.assertIn("質問", sent)
                self.assertIn("Be brief", sent if provider == "agy" else call["files"]["system.txt"])
                self.assertFalse({"OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"} & set(call["env"]))
                self.assertIn("KEPT", call["env"])
                self.assertFalse(os.path.exists(call["cwd"]))

    def test_restrictions(self):
        for provider in PROVIDERS:
            llm(provider + ":default").ask("q")
        claude, codex, agy = self.calls()
        for call in (claude, codex, agy):
            self.assertFalse([a for a in call["args"] if a.startswith("--model")])
        self.assertEqual(claude["args"][claude["args"].index("--tools") + 1], "")
        self.assertIn("--safe-mode", claude["args"])
        self.assertIn("--sandbox=read-only", codex["args"])
        # Only features this version knows are disabled; unknown names would be an error.
        self.assertEqual(
            [a for a in codex["args"] if a.startswith("--disable")], ["--disable=apps", "--disable=shell_tool"]
        )
        self.assertIn("write_file(*)", json.loads(agy["files"]["settings.json"])["permissions"]["deny"])

    def test_result(self):
        result = llm("claude-code:haiku").chat(MESSAGES)
        self.assertEqual(result.model, "claude-haiku-5-5")
        self.assertEqual(result.stop_reason, "end_turn")
        self.assertEqual((result.usage.input_tokens, result.usage.cache_creation_tokens), (2, 645))
        self.assertEqual(result.message, {"role": "assistant", "content": "pong"})
        self.assertGreater(result.latency, 0)
        result = llm("codex:m1").chat(MESSAGES)
        self.assertEqual((result.text, result.model), ("pong", "m1"))
        self.assertEqual((result.usage.cache_read_tokens, result.usage.reasoning_tokens), (3, 1))
        result = llm("agy:default").chat(MESSAGES)
        self.assertEqual((result.text, result.model), ("pong", None))
        self.assertEqual(result.usage.reasoning_tokens, 1)

    def test_history(self):
        history = [
            {"role": "system", "content": "S"},
            {"role": "user", "content": [{"type": "text", "text": "犬"}]},
            {"role": "assistant", "content": "ポチ"},
            {"role": "user", "content": "別の案"},
        ]
        llm("claude-code:haiku").chat(history)
        call = self.calls()[-1]
        self.assertEqual(call["files"]["system.txt"], "S")
        turns = json.loads(call["stdin"][call["stdin"].index("["):])
        self.assertEqual([t["content"] for t in turns], ["犬", "ポチ", "別の案"])

    def test_stream(self):
        stream = llm("claude-code:haiku").ask_stream("q")
        self.assertIsNone(stream.result)
        self.assertEqual(list(stream), ["pong"])
        self.assertEqual(stream.result.text, "pong")

    def test_cache_and_log(self):
        cache, log = os.path.join(self.bin, "c.db"), os.path.join(self.bin, "l.jsonl")
        events = []
        with llm("codex:m1", cache=cache, log=log) as m:
            m.add_event_listener(None, lambda event, payload: events.append(event))
            first, second = m.chat(MESSAGES), m.chat(MESSAGES)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual((first.text, first.message), (second.text, second.message))
        self.assertEqual(events, ["cache_hit"])
        with open(log) as f:
            self.assertEqual([json.loads(line)["cached"] for line in f], [False, True])

    def test_login(self):
        for provider in ("claude-code", "codex"):
            for mode, code in (("logout", "cli_not_logged_in"), ("apikey", "cli_not_subscription")):
                with self.subTest(provider=provider, mode=mode):
                    self.set_mode(mode)
                    self.assertCode(code, llm(provider + ":m1").ask, "q")
        self.set_mode("badstatus")
        self.assertCode("cli_login_unknown", llm("claude-code:m1").ask, "q")
        self.assertEqual(self.calls(), [])
        self.set_mode("oauth")  # a plan token made by `claude setup-token`
        self.assertEqual(llm("claude-code:m1").ask("q"), "pong")

    def test_codex_error_before_the_turn(self):
        self.set_mode("early-error")
        error = self.assertCode("cli_error", llm("codex:m1", lang="en").ask, "q")
        self.assertTrue(str(error).endswith("failed: early failure"), str(error))

    def test_temporary_folder_error(self):
        with mock.patch("tempfile.mkdtemp", side_effect=OSError("disk full")):
            self.assertCode("cli_error", llm("codex:m1").ask, "q")

    def test_no_timeout(self):
        for provider in PROVIDERS:
            with self.subTest(provider):
                self.assertEqual(llm(provider + ":m1", timeout=None).ask("q"), "pong")

    def test_used_up_timeout_starts_nothing(self):
        with mock.patch("subprocess.Popen") as popen:
            self.assertCode("timeout", llm("claude-code:m1").ask, "q", timeout=0)
        popen.assert_not_called()

    def test_closed_client_stream(self):
        client = llm("claude-code:m1").client
        stream = client.stream_chat("m1", MESSAGES)
        stream.close()
        self.assertEqual(list(stream), [])
        self.assertIsNone(stream.result)
        stream = client.stream_chat("m1", MESSAGES)
        self.assertEqual([chunk.text for chunk in stream], ["pong"])
        stream.close()
        self.assertEqual(stream.result.text, "pong")

    def test_command_error(self):
        self.set_mode("error")
        for provider in PROVIDERS:
            with self.subTest(provider):
                error = self.assertCode("cli_error", llm(provider + ":m1", lang="en").ask, "q")
                self.assertTrue(str(error).endswith("failed: bad model"), str(error))

    def test_not_found(self):
        with mock.patch.dict(os.environ, {"PATH": os.path.join(self.bin, "none")}):
            error = self.assertCode("cli_not_found", llm("codex:m1").ask, "q")
        self.assertIsInstance(error, LLMConfigError)

    def test_timeout_kills_the_command(self):
        self.set_mode("slow")
        error = self.assertCode("timeout", llm("claude-code:m1").ask, "q", timeout=2)
        self.assertIsInstance(error, APITimeoutError)
        self.assertGone(self.calls()[-1]["pid"])

    def test_unsupported(self):
        m = llm("claude-code:m1", max_tokens=10, temperature=0.5)  # these two are ignored
        self.assertEqual(m.ask("q"), "pong")
        image = b"\x89PNG\r\n\x1a\n"
        code = "unsupported_option"
        self.assertCode(code, m.ask, "q", images=[image])
        self.assertCode(code, m.ask, "q", extra={"top_p": 1})
        self.assertCode(code, m.chat, MESSAGES, tools=[{"name": "f"}])
        self.assertCode(code, m.chat, MESSAGES, schema={"type": "object"})
        self.assertCode(code, m.chat, [{"role": "tool", "content": "x"}])
        self.assertCode(code, m.client.request, "/x", {})
        self.assertCode(code, m.client.request_stream, "/x", {})
        self.assertCode("unsupported_models", m.models)
        self.assertCode("unsupported_modality", m.embed, "q")
        self.assertCode("unsupported_modality", m.transcribe, b"x")
        for option in ({"api_key": "secret-value"}, {"base_url": "http://x"}, {"headers": {"a": "b"}}):
            error = self.assertCode(code, llm, "claude-code:m1", **option)
            self.assertNotIn("secret-value", str(error))
        self.assertEqual(len(self.calls()), 1)


class AsyncCLITest(FakeCommands, unittest.IsolatedAsyncioTestCase):
    async def test_ask_and_stream(self):
        for provider in PROVIDERS:
            async with llm(provider + ":m1") as m:
                self.assertEqual(await asyncio.gather(m.aask("a"), m.aask("b")), ["pong", "pong"])
                stream = m.aask_stream("q")
                self.assertEqual([piece async for piece in stream], ["pong"])
                self.assertEqual(stream.result.text, "pong")

    async def test_cache_is_shared_with_sync(self):
        async with llm("agy:m1", cache=os.path.join(self.bin, "c.db")) as m:
            await m.aask("q")
            result = await m.achat(MESSAGES)
            self.assertEqual(result.message["content"], "pong")
            m.ask("q")
        self.assertEqual(len(self.calls()), 1)

    async def test_raw_request_is_refused(self):
        async with llm("codex:m1") as m:
            with self.assertRaises(LLMConfigError) as ctx:
                await m._get_async_client().request("/x", {})
            self.assertEqual(ctx.exception.code, "unsupported_option")

    async def test_closed_client_stream(self):
        async with llm("codex:m1") as m:
            stream = await m._get_async_client().stream_chat("m1", MESSAGES)
            await stream.aclose()
            self.assertEqual([chunk async for chunk in stream], [])
            self.assertIsNone(stream.result)

    async def test_cancel_kills_the_command(self):
        self.set_mode("slow")
        async with llm("claude-code:m1") as m:
            task = asyncio.create_task(m.aask("q"))
            while not self.calls() and not task.done():
                await asyncio.sleep(0.05)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertGone(self.calls()[-1]["pid"])


if __name__ == "__main__":
    unittest.main()
