"""Shared fakes and builders for the extraction agent tests; all data is synthetic."""

import datetime

from app.agents.extraction_agent.schemas import (
    JPEG_MAGIC,
    PNG_MAGIC,
    DocumentImage,
    OcrLine,
    OcrPair,
    OcrResult,
)

NEW_NIC = "199013700000"
NEW_NIC_FEMALE = "199063700000"
OLD_NIC = "901370000V"
TODAY = datetime.date(2026, 12, 13)
NIC_FRONT_LINES = (
    "SYNTHETIC TEST CARD",
    "NATIONAL IDENTITY CARD",
    "Name: TEST CITIZEN SAMPLE",
    "Date of Birth: 16/05/1990",
    "Sex: M",
    "NIC No: 1990 1370 0000",
)
NIC_BACK_LINES = (
    "Address",
    "NO 12",
    "TEMPLE ROAD",
    "TESTVILLE",
    "Date of Issue: 01.02.2020",
)


# Fakes

class FakeOcrEngine:
    """An OcrEngine that returns a canned result or raises a canned error, and records the sides it was given."""

    def __init__(self, result=None, error=None):

        self.result = result
        self.error = error
        self.calls = []

    def read(self, images, seconds_left):

        sides = []
        for image in images:
            sides.append(image.side)
        self.calls.append(sides)

        if self.error is not None:
            raise self.error

        return self.result


# Builders

def make_image(side="front", media_type="image/jpeg"):

    magic = JPEG_MAGIC if media_type == "image/jpeg" else PNG_MAGIC
    image = DocumentImage(side=side, media_type=media_type, data=magic + b"synthetic")

    return image


def make_ocr(front=(), back=(), confidence=0.95, pairs=()):

    lines = []
    for text in front:
        lines.append(OcrLine(text=text, side="front", confidence=confidence))
    for text in back:
        lines.append(OcrLine(text=text, side="back", confidence=confidence))

    ocr_pairs = []
    for label, value, side in pairs:
        ocr_pairs.append(OcrPair(label=label, value=value, side=side, confidence=confidence))

    result = OcrResult(engine="fake", lines=lines, pairs=ocr_pairs)

    return result


def make_nic_ocr():

    result = make_ocr(front=NIC_FRONT_LINES, back=NIC_BACK_LINES)

    return result
