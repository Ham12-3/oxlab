"""Extract book titles and prices from the test bookstore's HTML."""

import re
from html.parser import HTMLParser
from typing import TypedDict


class Book(TypedDict):
    title: str
    price: str
    currency: str


class _CatalogParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.books: list[Book] = []
        self.title: list[str] | None = None
        self.reading_title = False
        self.price: tuple[str, str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "article" and "book" in classes:
            if self.title is not None:
                raise ValueError("Nested book listings")
            self.title = []
            self.price = None
        elif self.title is not None and tag == "h2":
            self.reading_title = True
        elif self.title is not None and tag == "data" and "price" in classes:
            value = attributes.get("value") or ""
            currency = attributes.get("data-currency") or ""
            if not re.fullmatch(r"[0-9]+\.[0-9]{2}", value) or not re.fullmatch(
                r"[A-Z]{3}", currency
            ):
                raise ValueError("Invalid book price")
            self.price = (value, currency)

    def handle_data(self, data: str) -> None:
        if self.reading_title and self.title is not None:
            self.title.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "h2":
            self.reading_title = False
        elif tag == "article" and self.title is not None:
            title = " ".join("".join(self.title).split())
            if not title or self.price is None:
                raise ValueError("Incomplete book listing")
            price, currency = self.price
            self.books.append(Book(title=title, price=price, currency=currency))
            self.title = None
            self.reading_title = False


def parse_catalog(html: str) -> list[Book]:
    parser = _CatalogParser()
    parser.feed(html)
    parser.close()
    if parser.title is not None or not parser.books:
        raise ValueError("No complete book catalog found")
    return parser.books
