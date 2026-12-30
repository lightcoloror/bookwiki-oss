"""Offline page adapter for tests and benchmarks."""

from .web_retrieval import gold_review_page


class BookWikiWeb:
    def __init__(self, app):
        self.app = app

    def route(self, path, params):
        if path != "/retrieval-gold-review":
            return "text/plain", "Unknown page", 404
        return "text/html", gold_review_page(self.app, params), 200
