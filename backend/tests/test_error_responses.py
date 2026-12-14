"""Every failure reaches the browser as JSON with CORS headers and no internal text.
Run from backend/: python -m unittest tests.test_error_responses -v"""

import atexit
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

# Throwaway files only, set before the app is imported
_tmp = tempfile.mkdtemp(prefix="bnm_errors_")
atexit.register(shutil.rmtree, _tmp, ignore_errors=True)
os.environ.update(
    DATABASE_URL=f"sqlite+aiosqlite:///{_tmp}/test.db",
    CHECKPOINTS_DB_PATH=f"{_tmp}/ckpt.db",
    DEMO_MODE="true",
    JWT_SECRET="t" * 48,
    WARM_UP="false",  # no startup calls to Gemini from the tests
    DEMO_STARTS_PER_IP_PER_HOUR="100",
    GOOGLE_API_KEY="test-key-not-real",  # the agent builds Gemini clients on import; no call is made
)

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from google.genai import errors as genai_errors  # noqa: E402

import main  # noqa: E402

ORIGIN = "http://localhost:3000"  # the default allowed origin
SECRET = "SECRET-INTERNAL-TEXT models/gemini-bad is not found for API version v1beta key=AIzaFAKE"
FRIENDLY = "Something went wrong on our side. Please try again."


def _gemini_error(code: int) -> genai_errors.APIError:
    return genai_errors.APIError(code, {"error": {"code": code, "message": SECRET, "status": "X"}})


def _fail_with(exc):
    async def run_agent(*args, **kwargs):
        raise exc
    return run_agent


async def _ok_agent(**kwargs):
    return "Hello", kwargs["thread_id"], "trace", None, []


class ErrorResponseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._c = TestClient(main.app)
        cls.client = cls._c.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls._c.__exit__(None, None, None)

    def setUp(self):
        # Other test modules set DEMO_MODE at import; these tests need it on
        env = patch.dict(os.environ, {"DEMO_MODE": "true", "DEMO_STARTS_PER_IP_PER_HOUR": "100"})
        env.start()
        self.addCleanup(env.stop)

    def _token(self):
        r = self.client.post("/demo/start", json={})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def _query(self, headers, exc, origin=ORIGIN):
        with patch("routers.query.run_agent", _fail_with(exc)):
            return self.client.post(
                "/query", json={"message": "hi"}, headers={**headers, "Origin": origin}
            )

    def _assert_clean(self, r, status, code):
        self.assertEqual(r.status_code, status, r.text)
        self.assertTrue(r.headers["content-type"].startswith("application/json"))
        body = r.json()
        self.assertEqual(set(body), {"detail", "code"})
        self.assertEqual(body["code"], code)
        for internal in ("SECRET", "models/gemini", "AIza", "Traceback", "RuntimeError", "File \""):
            self.assertNotIn(internal, r.text)
        self.assertEqual(r.headers.get("access-control-allow-origin"), ORIGIN)

    def test_gemini_model_not_found_is_clean_json_with_cors(self):
        r = self._query(self._token(), _gemini_error(404))
        self._assert_clean(r, 503, "model_unavailable")
        self.assertEqual(r.json()["detail"], FRIENDLY)

    def test_gemini_rate_limit(self):
        r = self._query(self._token(), _gemini_error(429))
        self._assert_clean(r, 429, "rate_limited")
        self.assertEqual(r.json()["detail"], "The AI is busy right now. Try again in a few seconds.")

    def test_wrapped_gemini_error_is_still_recognised(self):
        try:
            try:
                raise _gemini_error(429)
            except Exception as inner:
                raise RuntimeError(SECRET) from inner
        except RuntimeError as wrapped:
            r = self._query(self._token(), wrapped)
        self._assert_clean(r, 429, "rate_limited")

    def test_timeout(self):
        r = self._query(self._token(), TimeoutError(SECRET))
        self._assert_clean(r, 504, "timeout")

    def test_unexpected_error(self):
        r = self._query(self._token(), RuntimeError(SECRET))
        self._assert_clean(r, 500, "server_error")
        self.assertEqual(r.json()["detail"], FRIENDLY)

    def test_resume_failure_is_clean_too(self):
        headers = self._token()
        with patch("routers.query.resume_agent", _fail_with(RuntimeError(SECRET))), patch(
            "routers.query._thread_service.validate_access", _noop
        ):
            r = self.client.post(
                "/query/some-thread/resume", json={"approved": True}, headers={**headers, "Origin": ORIGIN}
            )
        self._assert_clean(r, 500, "server_error")

    def test_failure_outside_the_agent_is_clean_too(self):
        # e.g. the database going away while starting a demo
        with patch("demo.router._service.start", _fail_with(RuntimeError(SECRET))):
            r = self.client.post("/demo/start", json={}, headers={"Origin": ORIGIN})
        self._assert_clean(r, 500, "server_error")

    def test_unlisted_origin_gets_no_cors_header(self):
        r = self._query(self._token(), RuntimeError(SECRET), origin="https://evil.example.com")
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("access-control-allow-origin", r.headers)

    def test_not_found_has_a_code(self):
        r = self.client.get("/nope", headers={"Origin": ORIGIN})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.json()["code"], "not_found")

    def test_plain_exception_handler_would_have_skipped_cors(self):
        """Why errors.py uses a middleware: this is Starlette's @exception_handler(Exception)."""
        from fastapi.responses import JSONResponse

        app = FastAPI()
        app.add_middleware(CORSMiddleware, allow_origins=[ORIGIN], allow_methods=["*"])

        @app.exception_handler(Exception)
        async def handler(request, exc):
            return JSONResponse({"detail": "x"}, status_code=500)

        @app.get("/boom")
        async def boom():
            raise RuntimeError("boom")

        r = TestClient(app, raise_server_exceptions=False).get("/boom", headers={"Origin": ORIGIN})
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("access-control-allow-origin", r.headers)

    # --- demo question counting ---

    def _used(self, headers):
        return self.client.get("/demo/usage", headers=headers).json()["questions_used"]

    def test_failed_question_is_not_counted_but_a_good_one_is(self):
        headers = self._token()
        self.assertEqual(self._used(headers), 0)
        self._query(headers, _gemini_error(503))
        self._query(headers, RuntimeError(SECRET))
        self.assertEqual(self._used(headers), 0)
        with patch("routers.query.run_agent", _ok_agent):
            r = self.client.post("/query", json={"message": "hi"}, headers=headers)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self._used(headers), 1)

    def test_demo_limit_keeps_its_message_and_gets_a_code(self):
        headers = self._token()
        with patch.dict(os.environ, {"DEMO_MAX_QUESTIONS": "1"}), patch("routers.query.run_agent", _ok_agent):
            self.assertEqual(self.client.post("/query", json={"message": "a"}, headers=headers).status_code, 200)
            r = self.client.post("/query", json={"message": "b"}, headers={**headers, "Origin": ORIGIN})
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()["code"], "question_limit")
        self.assertIn("You've used all 1 demo questions", r.json()["detail"])
        self.assertEqual(r.headers.get("access-control-allow-origin"), ORIGIN)

    def test_other_demo_limit_codes(self):
        headers = self._token()
        with patch.dict(os.environ, {"DEMO_MAX_MESSAGE_CHARS": "5"}):
            r = self.client.post("/query", json={"message": "x" * 50}, headers=headers)
        self.assertEqual((r.status_code, r.json()["code"]), (400, "message_too_long"))
        with patch.dict(os.environ, {"DEMO_STARTS_PER_IP_PER_HOUR": "1"}):
            r = self.client.post("/demo/start", json={})
        self.assertEqual((r.status_code, r.json()["code"]), (429, "demo_start_limit"))


async def _noop(*args, **kwargs):
    return None


if __name__ == "__main__":
    unittest.main()
