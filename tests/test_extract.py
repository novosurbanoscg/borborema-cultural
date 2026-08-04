import unittest

from event_indexer.extract import extract_from_text, parse_datetime


class ExtractTests(unittest.TestCase):
    def test_parses_portuguese_date_and_time(self):
        self.assertEqual(parse_datetime("Dia 12 de agosto de 2026, às 19h30"), "2026-08-12T19:30")

    def test_extracts_basics_from_text(self):
        event = extract_from_text("Roda de choro\n12 de agosto de 2026 às 20h. Local: Teatro Municipal.")
        self.assertEqual(event["starts_at"], "2026-08-12T20:00")
        self.assertEqual(event["venue"], "Teatro Municipal")
        self.assertEqual(event["title"], "Roda de choro")
