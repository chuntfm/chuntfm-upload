"""The public name of a show. Same rules as page/js/naming.js, tested with the same table."""

import re

DATE = r"(?:[0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{2}([./-])[0-9]{2}\1(?:[0-9]{4}|[0-9]{2}))"


def squeeze(text: str) -> str:
    return re.sub(r"[\s\ufeff]+", " ", text).strip()


def clean_show(text: str, station: str) -> str:
    """Trims the text, collapses whitespace and removes trailing station suffixes."""
    name = re.sub(r"([a-z])(?=[A-Z])", r"\1 ?", re.escape(squeeze(station)))
    suffix = re.compile(rf"(?:@ ?|(?:^| )for ){name}(?: {DATE})?\Z", re.IGNORECASE)
    show = squeeze(text)
    while (shorter := suffix.sub("", show).strip()) != show:
        show = shorter
    return show


def published_name(show: str, date: str, name: str | None, station: str) -> str:
    return f"{clean_show(show, station)} @ {station} {date}" if name is None else name.strip()
