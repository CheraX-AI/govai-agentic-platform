"""Versioned synthetic documents, not real NICs or approved department layouts."""

import io

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

VERSION = 1
FRONT = [
    "SYNTHETIC TEST DOCUMENT",
    "Full Name: SYNTHETIC CITIZEN",
    "NIC Number: 199512345678",
    "Date of Birth: 1995-01-02",
]
BACK = ["Address: 1 Synthetic Lane", "Test City"]
EXPECTED = {
    "full_name": "SYNTHETIC CITIZEN",
    "nic_number": "199512345678",
    "date_of_birth": "1995-01-02",
    "address": "1 Synthetic Lane Test City",
}

# A full-text example deliberately includes values outside the NIC field parser.
# It is a fictional transcription, not an official birth-certificate template.

BIRTH_CERTIFICATE = [
    "SYNTHETIC BIRTH CERTIFICATE - TEST ONLY",
    "Registration Number: TEST-BC-0001",
    "Child Name: SYNTHETIC CHILD",
    "Date of Birth: 2001-04-12",
    "Place of Birth: SYNTHETIC TOWN",
    "Mother Name: SYNTHETIC MOTHER",
    "Father Name: SYNTHETIC FATHER",
    "Registrar Note: SAMPLE DATA ONLY",
]


def text_pdf(pages):
    writer = PdfWriter()
    for lines in pages:
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
        )
        instructions = ["BT /F1 18 Tf 55 720 Td 30 TL"]
        for line in lines:
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            instructions.extend([f"({safe}) Tj", "T*"])
        instructions.append("ET")
        stream = DecodedStreamObject()
        stream.set_data("\n".join(instructions).encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def image_bytes(lines=(), *, rotate=0, blur=0, small=False, jpeg=False):
    image = Image.new("RGB", (1800, 900), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=38)
    for number, line in enumerate(lines):
        draw.text((80, 80 + number * 90), line, font=font, fill="black")
    if rotate:
        image = image.rotate(rotate, expand=True, fillcolor="white")
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    if small:
        image = image.resize((450, 225))
    output = io.BytesIO()
    image.save(output, format="JPEG" if jpeg else "PNG", quality=25 if jpeg else 95)
    return output.getvalue()


def scanned_pdf(image_data):
    output = io.BytesIO()
    with Image.open(io.BytesIO(image_data)) as image:
        image.convert("RGB").save(output, format="PDF", resolution=150)
    return output.getvalue()


def tamil_image_bytes():
    """Render known printed Tamil in the Docker-only test font, not AI-made glyphs."""

    image = Image.new("RGB", (1800, 900), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(
        "/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf", size=56
    )
    lines = [
        "சோதனை ஆவணம்",
        "பெயர்: மாதிரி குழந்தை",
        "பிறந்த தேதி: 14-03-2002",
        "ஊர்: மாதிரி நகரம்",
    ]
    for number, line in enumerate(lines):
        draw.text((80, 80 + number * 160), line, font=font, fill="black")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def combined_pdf(*documents):
    writer = PdfWriter()
    for document in documents:
        reader = PdfReader(io.BytesIO(document))
        for page in reader.pages:
            writer.add_page(page)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def evaluation_cases():
    """Return fixed synthetic inputs; never read a user's file path or private data."""

    full = FRONT + BACK
    return [
        ("native-pdf", text_pdf([full]), "application/pdf", EXPECTED),
        ("scanned-pdf", scanned_pdf(image_bytes(full)), "application/pdf", EXPECTED),
        (
            "mixed-pdf",
            combined_pdf(text_pdf([FRONT]), scanned_pdf(image_bytes(BACK))),
            "application/pdf",
            EXPECTED,
        ),
        ("two-page-pdf", text_pdf([FRONT, BACK]), "application/pdf", EXPECTED),
        ("clear-image", image_bytes(full), "image/png", EXPECTED),
        ("compressed-image", image_bytes(full, jpeg=True), "image/jpeg", EXPECTED),
        ("rotated-image", image_bytes(full, rotate=90), "image/png", EXPECTED),
        ("blurred-image", image_bytes(full, blur=2), "image/png", EXPECTED),
        ("small-image", image_bytes(full, small=True), "image/png", EXPECTED),
        ("blank-image", image_bytes(), "image/png", {}),
        (
            "incomplete-document",
            text_pdf([FRONT]),
            "application/pdf",
            {key: value for key, value in EXPECTED.items() if key != "address"},
        ),
        (
            "unrelated-document",
            text_pdf([["SYNTHETIC SERVICE GUIDE", "No identity fields."]]),
            "application/pdf",
            {},
        ),
    ]
