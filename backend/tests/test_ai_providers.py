"""
backend/tests/test_ai_providers.py
====================================
End-to-end unit and integration tests for Groq and Google Gemini AI providers:
- Provider selection
- Separate secure API-key storage & Fernet encryption
- Configurable model selection
- Article generator and Market-impact scorer compatibility with both providers
- Error sanitization & credential security
- Admin API endpoints
"""

import json
import unittest
from unittest.mock import MagicMock, patch

from app.ai.article_generator import ArticleGenerator, ArticleResult
from app.ai.provider import (
    DEFAULT_GEMINI_BASE_URL,
    DEFAULT_GROQ_BASE_URL,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_GROQ_MODEL,
    PROVIDER_GEMINI,
    PROVIDER_GROQ,
    build_ai_client,
    get_active_provider,
    get_provider_api_key,
    get_provider_base_url,
    get_provider_model,
    normalize_provider,
    sanitize_error,
)
from app.database import ScrapedPDF
from app.services.market_impact_scorer import MarketImpactScorer, ScoringResult
from app.services.settings_service import SettingsService
from app.utils.security import (
    decrypt_credential,
    encrypt_credential,
    is_sensitive_key,
    mask_credential,
)


def _mock_chat_response(content: str, model: str = "test-model"):
    msg = MagicMock()
    msg.content = content
    choice = MagicMock()
    choice.message = msg
    resp = MagicMock()
    resp.choices = [choice]
    usage = MagicMock()
    usage.total_tokens = 42
    resp.usage = usage
    return resp


class TestAIProviderBasics(unittest.TestCase):

    def test_normalize_provider(self):
        self.assertEqual(normalize_provider("groq"), PROVIDER_GROQ)
        self.assertEqual(normalize_provider("GROQ"), PROVIDER_GROQ)
        self.assertEqual(normalize_provider("gemini"), PROVIDER_GEMINI)
        self.assertEqual(normalize_provider("Google-Gemini"), PROVIDER_GEMINI)
        self.assertEqual(normalize_provider("google"), PROVIDER_GEMINI)
        self.assertEqual(normalize_provider(""), PROVIDER_GROQ)
        self.assertEqual(normalize_provider(None), PROVIDER_GROQ)

    def test_get_active_provider_from_settings_service(self):
        mock_ss = MagicMock()
        mock_ss.get.return_value = "gemini"
        with patch("app.ai.provider._get_settings_service", return_value=mock_ss):
            self.assertEqual(get_active_provider(), PROVIDER_GEMINI)

        mock_ss.get.return_value = "groq"
        with patch("app.ai.provider._get_settings_service", return_value=mock_ss):
            self.assertEqual(get_active_provider(), PROVIDER_GROQ)

    def test_provider_endpoints(self):
        self.assertEqual(get_provider_base_url("groq"), DEFAULT_GROQ_BASE_URL)
        self.assertEqual(get_provider_base_url("gemini"), DEFAULT_GEMINI_BASE_URL)

    def test_provider_default_models(self):
        mock_ss = MagicMock()
        mock_ss.get.return_value = None
        with patch("app.ai.provider._get_settings_service", return_value=mock_ss):
            self.assertEqual(get_provider_model("groq"), "qwen/qwen3.8-27b")
            self.assertEqual(get_provider_model("gemini"), "gemini-3.8-flash")

    def test_client_base_url_integrity(self):
        # Verify that build_ai_client does not corrupt client._base_url (keeps it as httpx.URL)
        from openai import OpenAI
        with patch("app.ai.provider.get_provider_api_key", return_value="dummy-key-123"):
            c = build_ai_client("groq")
            if c is not None:
                self.assertNotEqual(type(c.base_url), str)
                self.assertTrue(hasattr(c.base_url, "raw_path"))
                self.assertEqual(getattr(c, "_custom_base_url", None), DEFAULT_GROQ_BASE_URL)

    def test_configurable_model_selection(self):
        mock_ss = MagicMock()
        mock_ss.get.side_effect = lambda k, d=None: {
            "groq_model": "openai/gpt-oss-120b",
            "gemini_model": "gemini-3.8-flash",
            "market_impact_model": "custom-scorer-model",
        }.get(k, d)

        with patch("app.ai.provider._get_settings_service", return_value=mock_ss):
            self.assertEqual(get_provider_model("groq"), "openai/gpt-oss-120b")
            self.assertEqual(get_provider_model("gemini"), "gemini-3.8-flash")
            self.assertEqual(get_provider_model("groq", for_market_impact=True), "custom-scorer-model")
            self.assertEqual(get_provider_model("gemini", for_market_impact=True), "custom-scorer-model")


class TestSecurityAndEncryption(unittest.TestCase):

    def test_encrypt_decrypt_roundtrip(self):
        secret_key = "my-test-secret-key-12345"
        plain = "gsk_test_groq_api_key_value_987654321"
        cipher = encrypt_credential(plain, secret=secret_key)
        self.assertTrue(cipher.startswith("enc:fernet:"))
        self.assertNotEqual(cipher, plain)

        recovered = decrypt_credential(cipher, secret=secret_key)
        self.assertEqual(recovered, plain)

    def test_decrypt_plaintext_backward_compatibility(self):
        # Legacy unencrypted keys stored in DB must decrypt as-is
        legacy_plain = "gsk_legacy_plaintext_key_12345"
        self.assertEqual(decrypt_credential(legacy_plain), legacy_plain)

    def test_mask_credential(self):
        self.assertEqual(mask_credential(""), "")
        self.assertEqual(mask_credential("123"), "••••••••")
        masked = mask_credential("gsk_DummyExampleKey1234567890ABCD")
        self.assertTrue(masked.startswith("gsk_"))
        self.assertTrue(masked.endswith("ABCD"))
        self.assertNotIn("DummyExampleKey12", masked)

    def test_is_sensitive_key(self):
        self.assertTrue(is_sensitive_key("groq_api_key_override"))
        self.assertTrue(is_sensitive_key("grok_api_key_override"))
        self.assertTrue(is_sensitive_key("gemini_api_key_override"))
        self.assertTrue(is_sensitive_key("app_secret_key"))
        self.assertFalse(is_sensitive_key("ai_provider"))
        self.assertFalse(is_sensitive_key("groq_model"))
        self.assertFalse(is_sensitive_key("market_impact_threshold"))

    def test_sanitize_error(self):
        raw_err = "Auth failed: Bearer gsk_SecretKey123456789 or AIzaSySecretKey9999"
        sanitized = sanitize_error(Exception(raw_err))
        self.assertNotIn("gsk_SecretKey123456789", sanitized)
        self.assertNotIn("AIzaSySecretKey9999", sanitized)
        self.assertIn("••••••••", sanitized)


class TestSettingsServiceSecurity(unittest.TestCase):

    @patch("app.services.settings_service.get_db_session")
    def test_settings_service_encrypts_sensitive_keys(self, mock_db_ctx):
        session = MagicMock()
        mock_db_ctx.return_value.__enter__.return_value = session
        session.query.return_value.filter_by.return_value.first.return_value = None

        svc = SettingsService()
        svc.set("gemini_api_key_override", "AIzaSyTestKey123456789")

        # Verify added ScraperSettings has encrypted value and is_encrypted=True
        session.add.assert_called_once()
        saved_row = session.add.call_args[0][0]
        self.assertEqual(saved_row.key, "gemini_api_key_override")
        self.assertTrue(saved_row.value.startswith("enc:fernet:"))
        self.assertTrue(saved_row.is_encrypted)

    @patch("app.services.settings_service.get_db_session")
    def test_settings_service_masks_get_all(self, mock_db_ctx):
        session = MagicMock()
        mock_db_ctx.return_value.__enter__.return_value = session
        from app.database import ScraperSettings
        row_key = ScraperSettings(key="gemini_api_key_override", value="AIzaSyTestKey123456789", is_encrypted=True)
        row_model = ScraperSettings(key="gemini_model", value="gemini-1.5-flash", is_encrypted=False)
        session.query.return_value.order_by.return_value.all.return_value = [row_key, row_model]

        svc = SettingsService()
        all_settings = svc.get_all()
        self.assertEqual(all_settings["gemini_model"]["value"], "gemini-1.5-flash")
        # Key must be masked and never exposed
        self.assertNotIn("AIzaSyTestKey123456789", all_settings["gemini_api_key_override"]["value"])
        self.assertTrue(all_settings["gemini_api_key_override"]["is_set"])


class TestArticleGeneratorMultiProvider(unittest.TestCase):

    def _sample_json_article(self):
        p1 = (
            "Tata Motors reported a 46 percent surge in consolidated net profit for the fourth quarter ended March, "
            "supported by broad-based revenue growth across its passenger and commercial vehicle businesses. The automotive company "
            "highlighted that operational margins improved across domestic operations, supported by disciplined cost "
            "management and favourable product mix in both wholesale and retail markets throughout the country."
        )
        p2 = (
            "Commercial vehicle volumes witnessed steady demand across medium and heavy commercial segments during the quarter. "
            "The Jaguar Land Rover luxury arm continued its strong cash flow generation, helping the parent automotive organization "
            "reduce net automotive debt to historical lows. Free cash flow generation remained impressive across international "
            "manufacturing facilities, driven by sustained global interest in premium sports utility vehicles and improved component supply chains."
        )
        p3 = (
            "Management reiterated its positive outlook for the upcoming fiscal year, citing stable commodity prices and "
            "persistent demand momentum in core commercial transport categories. The management expects operating cash "
            "flows to remain robust across international subsidiaries as global supply chain normalisation continues. Strategic investments "
            "in modular electric vehicle architectures and next-generation powertrain technologies are scheduled to proceed entirely on schedule."
        )
        p4 = (
            "Domestic market share across electric passenger vehicles remained strong above seventy percent during the financial period. Overall commercial "
            "and passenger business execution delivered robust operating leverage, setting up positive earnings momentum for upcoming "
            "quarters across all key manufacturing lines in India. Total capital expenditure commitments remain fully funded "
            "from internal operational accruals and healthy corporate cash balances as announced in the stock exchange regulatory disclosure. "
            "The board of directors commended the management team for maintaining financial discipline throughout the dynamic fiscal period."
        )
        body = f"{p1}\n\n{p2}\n\n{p3}\n\n{p4}"

        return json.dumps({
            "article_title": "Tata Motors Q4 Profit Surges 46%",
            "article_summary": "Tata Motors reported a 46 percent rise in consolidated net profit for the fourth quarter driven by strong commercial vehicle volumes and sustained Jaguar Land Rover operational performance. The automotive major posted revenue expansion across segments while reducing net automotive debt significantly during the fiscal year, according to its latest regulatory filing on the National Stock Exchange.",
            "article_body": body,
            "seo_title": "Tata Motors Q4 Net Profit Surges 46 Percent",
            "seo_description": "Tata Motors reports 46 percent jump in Q4 consolidated net profit backed by strong commercial vehicle sales.",
            "seo_keywords": "Tata Motors, Q4 results, auto sector, NSE filing",
            "suggested_category": "Corporate Earnings",
        })

    def test_article_generation_groq_provider(self):
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = _mock_chat_response(
            self._sample_json_article(), model="openai/gpt-oss-20b"
        )
        mock_client._provider_name = "groq"

        sample_text = (
            "Tata Motors Limited announces its financial results for the quarter and year ended March 31. "
            "Consolidated revenue stood at Rs 1,05,000 crores, registering growth of 13 percent year-on-year. "
            "Commercial vehicle domestic business recorded consistent market leadership across segments while "
            "Jaguar Land Rover delivered free cash flow of 2.3 billion pounds. Net automotive debt reduced."
        )

        mock_ss = MagicMock()
        mock_ss.get_int.side_effect = lambda k, d=0: 50 if "min_input_chars" in k else 2000
        mock_ss.get.side_effect = lambda k, d=None: {
            "ai_provider": "groq",
            "groq_model": "openai/gpt-oss-20b",
        }.get(k, d)

        gen = ArticleGenerator()
        with patch("app.ai.article_generator._get_client", return_value=mock_client), \
             patch("app.ai.article_generator.settings_service", mock_ss):
            res = gen.generate(sample_text, "Tata Motors", "TATAMOTORS", "Results")

        self.assertTrue(res.success)
        self.assertEqual(res.model_used, "openai/gpt-oss-20b")
        self.assertEqual(res.article_title, "Tata Motors Q4 Profit Surges 46%")
        mock_client.chat.completions.create.assert_called_once()
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        self.assertEqual(call_kwargs["model"], "openai/gpt-oss-20b")
        self.assertEqual(call_kwargs["response_format"], {"type": "json_object"})

    def test_article_generation_gemini_provider(self):
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = _mock_chat_response(
            self._sample_json_article(), model="gemini-3.8-flash"
        )
        mock_client._provider_name = "gemini"

        sample_text = (
            "Tata Motors Limited announces its financial results for the quarter and year ended March 31. "
            "Consolidated revenue stood at Rs 1,05,000 crores, registering growth of 13 percent year-on-year. "
            "Commercial vehicle domestic business recorded consistent market leadership across segments while "
            "Jaguar Land Rover delivered free cash flow of 2.3 billion pounds. Net automotive debt reduced."
        )

        mock_ss = MagicMock()
        mock_ss.get_int.side_effect = lambda k, d=0: 50 if "min_input_chars" in k else 2000
        mock_ss.get.side_effect = lambda k, d=None: {
            "ai_provider": "gemini",
            "gemini_model": "gemini-3.8-flash",
        }.get(k, d)

        gen = ArticleGenerator()
        with patch("app.ai.article_generator._get_client", return_value=mock_client), \
             patch("app.ai.article_generator.settings_service", mock_ss):
            res = gen.generate(sample_text, "Tata Motors", "TATAMOTORS", "Results")

        self.assertTrue(res.success)
        self.assertEqual(res.model_used, "gemini-3.8-flash")
        self.assertEqual(res.article_title, "Tata Motors Q4 Profit Surges 46%")
        mock_client.chat.completions.create.assert_called_once()
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        self.assertEqual(call_kwargs["model"], "gemini-3.8-flash")
        self.assertEqual(call_kwargs["response_format"], {"type": "json_object"})


class TestMarketImpactScorerMultiProvider(unittest.TestCase):

    def _make_record(self, **kwargs):
        defaults = {
            "id": 1,
            "symbol": "INFY",
            "company_name": "Infosys Ltd",
            "announcement_type": "Dividend",
            "extracted_text": "Board approves interim dividend of Rs 20 per share.",
            "market_impact_score": None,
            "market_impact_grade": None,
        }
        defaults.update(kwargs)
        r = MagicMock()
        for k, v in defaults.items():
            setattr(r, k, v)
        return r

    def test_scoring_groq_provider(self):
        scorer = MarketImpactScorer()
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = _mock_chat_response(
            json.dumps({"score": 85}), model="openai/gpt-oss-20b"
        )
        mock_client._provider_name = "groq"

        mock_ss = MagicMock()
        mock_ss.get.side_effect = lambda k, d=None: {
            "ai_provider": "groq",
            "groq_model": "openai/gpt-oss-20b",
            "market_impact_scoring_enabled": "true",
            "market_impact_threshold": 50,
            "market_impact_failure_policy": "skip",
        }.get(k, d)
        mock_ss.get_bool.return_value = True
        mock_ss.get_int.return_value = 50

        record = self._make_record()
        with patch("app.services.market_impact_scorer._build_client", return_value=mock_client), \
             patch("app.services.market_impact_scorer.settings_service", mock_ss), \
             patch.object(MarketImpactScorer, "_persist_score", staticmethod(lambda *a: None)):
            res = scorer.score_announcement(record)

        self.assertEqual(res.score, 85)
        self.assertEqual(res.grade, "A")
        self.assertTrue(res.should_generate)
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        self.assertEqual(call_kwargs["model"], "openai/gpt-oss-20b")
        self.assertEqual(call_kwargs["temperature"], 0.0)
        self.assertEqual(call_kwargs["response_format"], {"type": "json_object"})

    def test_scoring_gemini_provider(self):
        scorer = MarketImpactScorer()
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = _mock_chat_response(
            json.dumps({"score": 72}), model="gemini-3.8-flash"
        )
        mock_client._provider_name = "gemini"

        mock_ss = MagicMock()
        mock_ss.get.side_effect = lambda k, d=None: {
            "ai_provider": "gemini",
            "gemini_model": "gemini-3.8-flash",
            "market_impact_scoring_enabled": "true",
            "market_impact_threshold": 50,
            "market_impact_failure_policy": "skip",
        }.get(k, d)
        mock_ss.get_bool.return_value = True
        mock_ss.get_int.return_value = 50

        record = self._make_record()
        with patch("app.services.market_impact_scorer._build_client", return_value=mock_client), \
             patch("app.services.market_impact_scorer.settings_service", mock_ss), \
             patch.object(MarketImpactScorer, "_persist_score", staticmethod(lambda *a: None)):
            res = scorer.score_announcement(record)

        self.assertEqual(res.score, 72)
        self.assertEqual(res.grade, "B")
        self.assertTrue(res.should_generate)
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        self.assertEqual(call_kwargs["model"], "gemini-3.8-flash")

    def test_scoring_with_custom_market_impact_model_override(self):
        scorer = MarketImpactScorer()
        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = _mock_chat_response(
            json.dumps({"score": 90}), model="custom-impact-model"
        )
        mock_client._provider_name = "gemini"

        mock_ss = MagicMock()
        mock_ss.get.side_effect = lambda k, d=None: {
            "ai_provider": "gemini",
            "market_impact_model": "custom-impact-model",
            "market_impact_scoring_enabled": "true",
        }.get(k, d)
        mock_ss.get_bool.return_value = True
        mock_ss.get_int.return_value = 50

        record = self._make_record()
        with patch("app.services.market_impact_scorer._build_client", return_value=mock_client), \
             patch("app.services.market_impact_scorer.settings_service", mock_ss), \
             patch.object(MarketImpactScorer, "_persist_score", staticmethod(lambda *a: None)):
            res = scorer.score_announcement(record)

        self.assertEqual(res.score, 90)
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        self.assertEqual(call_kwargs["model"], "custom-impact-model")

    def test_scoring_api_failure_logging_and_skip_policy(self):
        scorer = MarketImpactScorer()
        mock_client = MagicMock()

        # Mock an OpenAI BadRequestError with status 400 containing credential
        from openai import BadRequestError
        fake_response = MagicMock()
        fake_response.status_code = 400
        error_exc = BadRequestError(
            message="Invalid request with token Bearer gsk_TopSecretKey123",
            response=fake_response,
            body={"error": {"message": "Invalid token Bearer gsk_TopSecretKey123"}}
        )
        mock_client.chat.completions.create.side_effect = error_exc

        mock_ss = MagicMock()
        mock_ss.get.side_effect = lambda k, d=None: {
            "ai_provider": "groq",
            "market_impact_failure_policy": "skip",
            "market_impact_scoring_enabled": "true",
        }.get(k, d)
        mock_ss.get_bool.return_value = True
        mock_ss.get_int.return_value = 50

        record = self._make_record(id=2443)
        with patch("app.services.market_impact_scorer._build_client", return_value=mock_client), \
             patch("app.services.market_impact_scorer.settings_service", mock_ss), \
             patch("app.services.market_impact_scorer.logger") as mock_logger:
            res = scorer.score_announcement(record)

        self.assertIsNone(res.score)
        self.assertFalse(res.should_generate)
        self.assertTrue(res.api_error)
        self.assertEqual(res.failure_reason, "api_error:BadRequestError")

        # Verify logger was called with sanitized message and HTTP status code
        mock_logger.error.assert_called_once()
        log_msg = mock_logger.error.call_args[0][0]
        self.assertIn("reason=API_ERROR [BadRequestError HTTP 400]", log_msg)
        self.assertNotIn("gsk_TopSecretKey123", log_msg)
        self.assertIn("SKIP", log_msg)

    def test_scoring_api_failure_generate_policy(self):
        scorer = MarketImpactScorer()
        mock_client = MagicMock()
        mock_client.chat.completions.create.side_effect = ConnectionError("Connection refused")

        mock_ss = MagicMock()
        mock_ss.get.side_effect = lambda k, d=None: {
            "ai_provider": "groq",
            "market_impact_failure_policy": "generate",
            "market_impact_scoring_enabled": "true",
        }.get(k, d)
        mock_ss.get_bool.return_value = True
        mock_ss.get_int.return_value = 50

        record = self._make_record(id=2444)
        with patch("app.services.market_impact_scorer._build_client", return_value=mock_client), \
             patch("app.services.market_impact_scorer.settings_service", mock_ss), \
             patch("app.services.market_impact_scorer.logger") as mock_logger:
            res = scorer.score_announcement(record)

        self.assertIsNone(res.score)
        self.assertTrue(res.should_generate)  # policy is 'generate'
        self.assertTrue(res.api_error)
        self.assertEqual(res.failure_reason, "api_error:ConnectionError")
        log_msg = mock_logger.error.call_args[0][0]
        self.assertIn("GENERATE", log_msg)



class TestAdminSettingsRoutes(unittest.TestCase):

    @patch("app.services.settings_service.settings_service.set")
    def test_update_ai_key_gemini_and_groq(self, mock_set):
        from app.api.routes import update_ai_key
        user = {"user_id": 1, "role": "admin"}

        # 1. Update Gemini key specifically
        res = update_ai_key({"provider": "gemini", "api_key": "AIzaSyDummyGeminiKey123"}, user=user)
        self.assertIn("gemini", res["providers"])
        mock_set.assert_any_call("gemini_api_key_override", "AIzaSyDummyGeminiKey123", "Admin-set Gemini API key", 1)

        # 2. Update Groq key specifically
        res = update_ai_key({"provider": "groq", "api_key": "gsk_DummyGroqKey123"}, user=user)
        self.assertIn("groq", res["providers"])
        mock_set.assert_any_call("groq_api_key_override", "gsk_DummyGroqKey123", "Admin-set Groq API key", 1)

        # 3. Update both keys simultaneously
        res = update_ai_key({
            "groq_api_key": "gsk_DualGroqKey123",
            "gemini_api_key": "AIzaSyDualGeminiKey123"
        }, user=user)
        self.assertIn("groq", res["providers"])
        self.assertIn("gemini", res["providers"])

    @patch("app.ai.provider.build_ai_client")
    def test_test_ai_key_route(self, mock_build):
        from app.api.routes import test_ai_key
        user = {"user_id": 1, "role": "admin"}

        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = _mock_chat_response(
            json.dumps({"status": "ok"}), model="gemini-3.8-flash"
        )
        mock_build.return_value = mock_client

        with patch("app.ai.provider.get_provider_api_key", return_value="AIzaSyTestKey"), \
             patch("app.ai.provider.get_provider_model", return_value="gemini-3.8-flash"):
            res = test_ai_key(body={"provider": "gemini"}, user=user)

        self.assertTrue(res["success"])
        self.assertEqual(res["provider"], "gemini")
        self.assertEqual(res["model"], "gemini-3.8-flash")

    def test_token_limit_kwargs_openai_and_reasoning_models(self):
        from app.ai.provider import token_limit_kwargs
        self.assertIn(
            token_limit_kwargs("gpt-5-mini", 2000, provider="openai"),
            ({"max_completion_tokens": 2000}, {"extra_body": {"max_completion_tokens": 2000}}),
        )
        self.assertIn(
            token_limit_kwargs("luna-gpt", 250, provider="openai"),
            ({"max_completion_tokens": 250}, {"extra_body": {"max_completion_tokens": 250}}),
        )
        self.assertIn(
            token_limit_kwargs("o3-mini", 1000),
            ({"max_completion_tokens": 1000}, {"extra_body": {"max_completion_tokens": 1000}}),
        )
        self.assertEqual(
            token_limit_kwargs("qwen/qwen3.8-27b", 2000, provider="groq"),
            {"max_tokens": 2000},
        )
        self.assertEqual(
            token_limit_kwargs("gemini-3.8-flash", 2048, provider="gemini"),
            {"max_tokens": 2048},
        )

    def test_temperature_kwargs_openai_and_reasoning_models(self):
        from app.ai.provider import temperature_kwargs
        self.assertEqual(temperature_kwargs("gpt-6-luna", 0.0, provider="openai"), {})
        self.assertEqual(temperature_kwargs("gpt-5-mini", 0.3), {})
        self.assertEqual(temperature_kwargs("o3-mini", 0.2), {})
        self.assertEqual(temperature_kwargs("qwen/qwen3.8-27b", 0.3, provider="groq"), {"temperature": 0.3})
        self.assertEqual(temperature_kwargs("gemini-3.8-flash", 0.0, provider="gemini"), {"temperature": 0.0})


if __name__ == "__main__":
    unittest.main()
