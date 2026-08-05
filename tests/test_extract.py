import unittest

from event_indexer.extract import extract_from_text, parse_datetime
from event_indexer.llm import OpenAIConfig, enrich_event
from event_indexer.storage import connect


class ExtractTests(unittest.TestCase):
    def test_parses_portuguese_date_and_time(self):
        self.assertEqual(parse_datetime("Dia 12 de agosto de 2026, às 19h30"), "2026-08-12T19:30")

    def test_extracts_basics_from_text(self):
        event = extract_from_text("Roda de choro\n12 de agosto de 2026 às 20h. Local: Teatro Municipal.")
        self.assertEqual(event["starts_at"], "2026-08-12T20:00")
        self.assertEqual(event["venue"], "Teatro Municipal")
        self.assertEqual(event["title"], "Roda de choro")

    def test_infers_address_and_city_from_text(self):
        event = extract_from_text(
            "Exposição coletiva. Dia 7/9, às 18:30. Localização: Centro Cultural Arco. "
            "Rua das Flores, 100 - Borborema/SP"
        )
        self.assertEqual(event["starts_at"], "2026-09-07T18:30")
        self.assertEqual(event["venue"], "Centro Cultural Arco")
        self.assertEqual(event["city"], "Borborema")

    def test_llm_is_skipped_when_date_and_venue_are_known(self):
        database = connect(":memory:")
        event = extract_from_text("Show\n12 de agosto de 2026 às 20h. Local: Teatro Municipal.")
        enriched = enrich_event(event, database, OpenAIConfig(api_key="test-key"), post=lambda *_: self.fail("LLM não deveria ser chamada"))
        self.assertEqual(enriched["llm"]["status"], "skipped_complete")

    def test_llm_response_is_saved_as_metadata(self):
        database = connect(":memory:")
        event = extract_from_text("Uma noite de música. Dia 12 de agosto, às 20h.")
        response = {
            "id": "resp_test",
            "output_text": '{"title":"Noite de música","starts_at":"2026-08-12T20:00","ends_at":null,"venue":"Teatro Municipal","address":null,"city":null,"short_description":"Música ao vivo","evidence":{"starts_at":"12 de agosto, às 20h","ends_at":null,"venue":"Teatro Municipal"}}',
            "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
        }
        enriched = enrich_event(event, database, OpenAIConfig(api_key="test-key", daily_token_limit=1_000), post=lambda *_: response)
        self.assertEqual(enriched["venue"], "Teatro Municipal")
        self.assertEqual(enriched["llm"]["total_tokens"], 150)

    def test_llm_respects_daily_token_limit_without_calling_api(self):
        database = connect(":memory:")
        event = extract_from_text("Uma noite de música. Dia 12 de agosto, às 20h.")
        enriched = enrich_event(event, database, OpenAIConfig(api_key="test-key", daily_token_limit=0), post=lambda *_: self.fail("Cota deveria bloquear a chamada"))
        self.assertEqual(enriched["llm"]["status"], "daily_limit_exceeded")

    def test_llm_error_does_not_interrupt_event(self):
        database = connect(":memory:")
        event = extract_from_text("Uma noite de música. Dia 12 de agosto, às 20h.")
        enriched = enrich_event(event, database, OpenAIConfig(api_key="test-key"), post=lambda *_: (_ for _ in ()).throw(RuntimeError("indisponível")))
        self.assertEqual(enriched["llm"]["status"], "error")
        self.assertIn("indisponível", enriched["llm"]["error"])
