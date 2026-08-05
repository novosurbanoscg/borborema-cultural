import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from event_indexer.api import create_app


class ApiTests(unittest.TestCase):
    def test_creates_and_reads_event_without_llm(self):
        with tempfile.TemporaryDirectory() as directory:
            app = create_app(str(Path(directory) / "events.sqlite"))
            with TestClient(app) as client:
                health = client.get("/health")
                created = client.post(
                    "/events",
                    json={
                        "source_type": "text",
                        "source": "Show\n12 de agosto de 2026 às 20h. Local: Teatro Municipal.",
                        "llm_off": True,
                    },
                )
                listed = client.get("/events")
                found = client.get("/events/1")
            self.assertEqual(health.status_code, 200)
            self.assertEqual(created.status_code, 201)
            self.assertEqual(created.json()["llm_status"], "disabled")
            self.assertEqual(len(listed.json()), 1)
            self.assertEqual(found.json()["venue"], "Teatro Municipal")
