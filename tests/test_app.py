import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlencode
from http.server import ThreadingHTTPServer

from app import APIError, LibraryStore, create_handler


class LibraryStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = LibraryStore(Path(self.temp_dir.name) / "library.sqlite3")

    def tearDown(self):
        self.temp_dir.cleanup()

    def add_sample(self, book_id="BK-1", title="The Long Way Home"):
        return self.store.add_book(
            {
                "id": book_id,
                "title": title,
                "author": "A. Writer",
                "category": "Fiction",
            }
        )

    def test_book_ids_are_normalized_and_duplicates_are_rejected(self):
        added = self.add_sample("bk-1")
        self.assertEqual(added["id"], "BK-1")
        with self.assertRaises(APIError) as error:
            self.add_sample("BK-1")
        self.assertEqual(error.exception.status, 409)

    def test_search_categories_and_counts(self):
        self.add_sample()
        self.add_sample("BK-2", "A Different Story")
        self.assertEqual(len(self.store.list_books("writer")), 2)
        self.assertEqual(self.store.categories(), ["Fiction"])
        self.assertEqual(
            self.store.stats(),
            {"total": 2, "available": 2, "borrowed": 0, "pending": 0},
        )

    def test_borrowing_prevents_duplicate_request_and_processes_fifo(self):
        first = self.add_sample("BK-1", "First")
        self.add_sample("BK-2", "Second")
        self.assertEqual(self.store.borrow(first["id"])["book"]["available"], False)
        self.store.borrow("BK-2")
        with self.assertRaises(APIError) as error:
            self.store.borrow("BK-1")
        self.assertEqual(error.exception.status, 409)
        self.assertEqual([item["book_id"] for item in self.store.pending_requests()], ["BK-1", "BK-2"])
        self.assertEqual(self.store.process_next_request()["book_id"], "BK-1")
        self.assertEqual([item["book_id"] for item in self.store.pending_requests()], ["BK-2"])

    def test_book_fields_are_required(self):
        with self.assertRaises(APIError) as error:
            self.store.add_book({"id": "BK-1", "title": "   ", "author": "Author", "category": "Fiction"})
        self.assertEqual(error.exception.status, 400)


class LibraryHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.store = LibraryStore(Path(self.temp_dir.name) / "library.sqlite3")
        static_dir = Path(__file__).resolve().parents[1] / "static"
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), create_handler(self.store, static_dir))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.connection = HTTPConnection("127.0.0.1", self.server.server_port)

    def tearDown(self):
        self.connection.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp_dir.cleanup()

    def request(self, method, path, body=None):
        encoded = None if body is None else json.dumps(body)
        headers = {"Content-Type": "application/json"} if encoded else {}
        self.connection.request(method, path, body=encoded, headers=headers)
        response = self.connection.getresponse()
        payload = response.read()
        data = json.loads(payload) if response.getheader("Content-Type", "").startswith("application/json") else payload
        return response.status, data, response.getheader("Content-Type", "")

    def test_frontend_and_api_are_served(self):
        status, body, content_type = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Explore the collection", body)
        self.assertIn("text/html", content_type)

        status, _, _ = self.request(
            "POST",
            "/api/books",
            {"id": "BK-9", "title": "Test Book", "author": "Test Author", "category": "Poetry"},
        )
        self.assertEqual(status, 201)
        status, data, _ = self.request("GET", f"/api/books?{urlencode({'search': 'poetry'})}")
        self.assertEqual(status, 200)
        self.assertEqual(data["books"][0]["id"], "BK-9")

    def test_invalid_json_and_unknown_routes_return_errors(self):
        self.connection.request("POST", "/api/books", body="{", headers={"Content-Type": "application/json"})
        response = self.connection.getresponse()
        data = json.loads(response.read())
        self.assertEqual(response.status, 400)
        self.assertIn("valid JSON", data["error"])
        status, data, _ = self.request("GET", "/not-a-route")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"], "Not found.")


if __name__ == "__main__":
    unittest.main()
