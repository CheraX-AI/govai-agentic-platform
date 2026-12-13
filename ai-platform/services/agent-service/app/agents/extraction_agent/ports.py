"""The OCR engine the extraction agent needs; adapters implement it, tests use a fake."""

from typing import Protocol


# Errors

class OcrError(Exception):
    """OCR failed; the message never holds document text."""


class OcrUnavailableError(OcrError):
    """The engine timed out, is down, or no time was left to call it."""


class OcrRejectedError(OcrError):
    """The engine refused the image or returned output that does not match OcrResult."""


# Ports

class OcrEngine(Protocol):
    """Reads printed text from document images. No method takes a citizen ID."""

    def read(self, images, seconds_left):
        """Return an OcrResult for the images (list of DocumentImage).

        seconds_left is a callable returning the seconds still allowed.
        Raises OcrUnavailableError or OcrRejectedError.
        """
        ...
