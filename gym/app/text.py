"""Text helpers with no dependencies, so the catalogue can be built without the rest of the app."""
import unicodedata


def norm(text):
    """Lowercase, accents removed: 'Maçã' and 'maca' match."""
    return "".join(c for c in unicodedata.normalize("NFKD", (text or "").lower()) if not unicodedata.combining(c))
