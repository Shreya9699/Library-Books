import json
import os
import re
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
DEFAULT_DB_PATH = ROOT / "library.sqlite3"
MAX_BODY_SIZE = 1_000_000


class APIError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


class LibraryStore:
    def __init__(self, db_path):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS books (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    author TEXT NOT NULL,
                    category TEXT NOT NULL,
                    available INTEGER NOT NULL DEFAULT 1
                        CHECK (available IN (0, 1))
                );
                CREATE TABLE IF NOT EXISTS requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_id TEXT NOT NULL REFERENCES books(id),
                    status TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending', 'processed')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    processed_at TEXT
                );
                """
            )

    def connect(self):
        connection = sqlite3.connect(self.db_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def book_dict(row):
        book = dict(row)
        book["available"] = bool(book["available"])
        return book

    def list_books(self, search=""):
        with self.connect() as connection:
            if search:
                pattern = f"%{search}%"
                rows = connection.execute(
                    """
                    SELECT id, title, author, category, available
                    FROM books
                    WHERE id LIKE ? COLLATE NOCASE
                       OR title LIKE ? COLLATE NOCASE
                       OR author LIKE ? COLLATE NOCASE
                       OR category LIKE ? COLLATE NOCASE
                    ORDER BY title COLLATE NOCASE, id
                    """,
                    (pattern, pattern, pattern, pattern),
                )
            else:
                rows = connection.execute(
                    """
                    SELECT id, title, author, category, available
                    FROM books
                    ORDER BY title COLLATE NOCASE, id
                    """
                )
            return [self.book_dict(row) for row in rows]

    def get_book(self, book_id):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT id, title, author, category, available FROM books WHERE id = ?",
                (book_id,),
            ).fetchone()
        if row is None:
            raise APIError(404, "Book not found.")
        return self.book_dict(row)

    def add_book(self, book):
        book_id = self.required_text(book, "id", "Book ID", 30).upper()
        title = self.required_text(book, "title", "Title", 200)
        author = self.required_text(book, "author", "Author", 120)
        category = self.required_text(book, "category", "Category", 80)
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]*", book_id):
            raise APIError(
                400,
                "Book ID must start with a letter or number and contain only "
                "letters, numbers, hyphens, or underscores.",
            )

        try:
            with self.connect() as connection:
                connection.execute(
                    """
                    INSERT INTO books (id, title, author, category)
                    VALUES (?, ?, ?, ?)
                    """,
                    (book_id, title, author, category),
                )
        except sqlite3.IntegrityError as error:
            if "books.id" in str(error):
                raise APIError(409, "That book ID already exists.") from error
            raise
        return self.get_book(book_id)

    @staticmethod
    def required_text(data, key, label, max_length):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise APIError(400, f"{label} is required.")
        value = value.strip()
        if len(value) > max_length:
            raise APIError(400, f"{label} must be {max_length} characters or fewer.")
        return value

    def categories(self):
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT DISTINCT category FROM books ORDER BY category COLLATE NOCASE"
            )
            return [row["category"] for row in rows]

    def stats(self):
        with self.connect() as connection:
            totals = connection.execute(
                """
                SELECT COUNT(*) AS total,
                       COALESCE(SUM(available), 0) AS available
                FROM books
                """
            ).fetchone()
            pending = connection.execute(
                "SELECT COUNT(*) AS count FROM requests WHERE status = 'pending'"
            ).fetchone()["count"]
        return {
            "total": totals["total"],
            "available": totals["available"],
            "borrowed": totals["total"] - totals["available"],
            "pending": pending,
        }

    def pending_requests(self):
        with self.connect() as connection:
            rows = connection.execute(
                """
                SELECT requests.id, requests.book_id, books.title, books.author,
                       requests.created_at
                FROM requests JOIN books ON books.id = requests.book_id
                WHERE requests.status = 'pending'
                ORDER BY requests.id
                """
            )
            return [dict(row) for row in rows]

    def borrow(self, book_id):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT id, available FROM books WHERE id = ?", (book_id,)
            ).fetchone()
            if row is None:
                raise APIError(404, "Book not found.")
            if not row["available"]:
                raise APIError(409, "This book is currently unavailable.")
            connection.execute(
                "UPDATE books SET available = 0 WHERE id = ?", (book_id,)
            )
            cursor = connection.execute(
                "INSERT INTO requests (book_id) VALUES (?)", (book_id,)
            )
            request_id = cursor.lastrowid
        return {"id": request_id, "book": self.get_book(book_id)}

    def process_next_request(self):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT requests.id, requests.book_id, books.title
                FROM requests JOIN books ON books.id = requests.book_id
                WHERE requests.status = 'pending'
                ORDER BY requests.id
                LIMIT 1
                """
            ).fetchone()
            if row is None:
                raise APIError(404, "There are no pending requests.")
            connection.execute(
                """
                UPDATE requests
                SET status = 'processed', processed_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (row["id"],),
            )
        return {"id": row["id"], "book_id": row["book_id"], "title": row["title"]}


def create_handler(store, static_dir=STATIC_DIR):
    class LibraryHandler(BaseHTTPRequestHandler):
        server_version = "LibraryBooks/1.0"

        def do_GET(self):
            parsed = urlsplit(self.path)
            path = parsed.path
            try:
                if path == "/api/books":
                    search = parse_qs(parsed.query).get("search", [""])[0].strip()
                    self.send_json(200, {"books": store.list_books(search)})
                elif path.startswith("/api/books/"):
                    book_id = unquote(path.removeprefix("/api/books/")).upper()
                    self.send_json(200, {"book": store.get_book(book_id)})
                elif path == "/api/categories":
                    self.send_json(200, {"categories": store.categories()})
                elif path == "/api/requests":
                    self.send_json(200, {"requests": store.pending_requests()})
                elif path == "/api/stats":
                    self.send_json(200, store.stats())
                elif path in ("/", "/index.html"):
                    self.send_static("index.html")
                elif path in ("/app.js", "/styles.css"):
                    self.send_static(path.lstrip("/"))
                else:
                    self.send_json(404, {"error": "Not found."})
            except APIError as error:
                self.send_json(error.status, {"error": error.message})
            except (OSError, sqlite3.Error):
                self.send_json(500, {"error": "The library service could not complete the request."})

        def do_POST(self):
            path = urlsplit(self.path).path
            try:
                body = self.read_json()
                if path == "/api/books":
                    self.send_json(201, {"book": store.add_book(body)})
                elif path == "/api/requests":
                    book_id = LibraryStore.required_text(
                        body, "book_id", "Book ID", 30
                    ).upper()
                    self.send_json(201, store.borrow(book_id))
                elif path == "/api/requests/process":
                    self.send_json(200, {"processed": store.process_next_request()})
                else:
                    self.send_json(404, {"error": "Not found."})
            except APIError as error:
                self.send_json(error.status, {"error": error.message})
            except (OSError, sqlite3.Error):
                self.send_json(500, {"error": "The library service could not complete the request."})

        def read_json(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError as error:
                raise APIError(400, "Invalid request body.") from error
            if length <= 0 or length > MAX_BODY_SIZE:
                raise APIError(400, "Request body is missing or too large.")
            try:
                data = json.loads(self.rfile.read(length))
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                raise APIError(400, "Request body must be valid JSON.") from error
            if not isinstance(data, dict):
                raise APIError(400, "Request body must be a JSON object.")
            return data

        def send_json(self, status, data):
            payload = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def send_static(self, filename):
            file_path = Path(static_dir) / filename
            content_type = (
                "text/html; charset=utf-8"
                if filename.endswith(".html")
                else "text/javascript; charset=utf-8"
                if filename.endswith(".js")
                else "text/css; charset=utf-8"
            )
            try:
                payload = file_path.read_bytes()
            except OSError:
                self.send_json(500, {"error": "A frontend asset could not be loaded."})
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format_string, *args):
            print(f"{self.address_string()} - {format_string % args}")

    return LibraryHandler


def main():
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    db_path = os.environ.get("LIBRARY_DB", str(DEFAULT_DB_PATH))
    store = LibraryStore(db_path)
    server = ThreadingHTTPServer((host, port), create_handler(store))
    print(f"Library Books running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Library Books.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
