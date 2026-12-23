"""Offline extraction contracts, privacy and failure checks with synthetic values."""

import io
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from extraction_fixtures import BACK, EXPECTED, FRONT, image_bytes, text_pdf
from PIL import Image

from app.extraction import ocr
from app.extraction.fields import parse_fields
from app.extraction.models import CandidateField, ExtractionError, PageResult
from app.extraction.pipeline import MAX_DOCUMENT_BYTES, extract_document, native_lines
from scripts import evaluate_extraction


class FakeOCR:
    def __init__(self, pages=()):
        self.pages = pages
        self.rendered = []
        self.recognized = []

    def read_pdf(self, data, max_pages, max_characters):
        return self.pages

    def render_pdf_page(self, data, page_number):
        self.rendered.append(page_number)
        return b"synthetic-render"

    def recognize(self, image, page_number):
        self.recognized.append(page_number)
        return native_lines("\n".join(BACK), page_number), ()


def test_mixed_pdf_preserves_native_pages_and_only_renders_missing_text():
    engine = FakeOCR(["\n".join(FRONT), ""])
    result = extract_document(b"%PDF-synthetic", "application/pdf", engine=engine)
    assert [page.method for page in result.pages] == ["native", "ocr"]
    assert [page.page for page in result.pages] == [1, 2]
    assert engine.rendered == [2]
    assert engine.recognized == [2]
    assert {key: field.value for key, field in result.fields.items()} == EXPECTED
    assert result.review_required
    assert all(not field.confirmed for field in result.fields.values())


def test_native_pdf_does_not_call_ocr_or_mutate_values():
    engine = FakeOCR(["\n".join(FRONT + BACK)])
    result = extract_document(b"%PDF-synthetic", "application/pdf", engine=engine)
    assert engine.rendered == engine.recognized == []
    assert result.fields["nic_number"].value == EXPECTED["nic_number"]
    assert result.fields["nic_number"].source_pages == (1,)
    assert result.candidate_payload()["fields"]["nic_number"]["confirmed"] is False
    assert result.state == "COMPLETED"


@pytest.mark.parametrize(
    "data,media,code",
    [
        (b"", "application/pdf", "invalid_document"),
        (b"not a pdf", "application/pdf", "invalid_document"),
        (b"not a png", "image/png", "invalid_document"),
        (b"\x89PNG\r\n\x1a\n", "image/jpeg", "invalid_document"),
        (b"synthetic", "text/html", "unsupported_type"),
        (b"x" * (MAX_DOCUMENT_BYTES + 1), "image/png", "size_limit"),
    ],
    ids=["empty", "fake-pdf", "fake-png", "mime-mismatch", "unsupported", "oversized"],
)
def test_invalid_inputs_fail_with_fixed_codes(data, media, code):
    with pytest.raises(ExtractionError) as failure:
        extract_document(data, media)
    assert failure.value.code == code


@pytest.mark.parametrize("language", ["si", "ta", "mixed", "", None])
def test_first_release_rejects_unconfigured_languages(language):
    with pytest.raises(ExtractionError, match="unsupported_language"):
        extract_document(b"synthetic", "image/png", language=language)


def test_different_front_back_values_require_review_instead_of_first_value_wins():
    pages = [
        PageResult(1, "native", native_lines("NIC: 199512345678", 1)),
        PageResult(2, "native", native_lines("NIC: 199512345679", 2)),
    ]
    field = parse_fields(pages)["nic_number"]
    assert field.value is None
    assert field.flags == ("conflicting_values",)
    assert field.source_pages == (1, 2)


@pytest.mark.parametrize(
    "text,key",
    [
        ("NIC: 1995O2345678", "nic_number"),
        ("Date of Birth: 1995-02-30", "date_of_birth"),
        ("Date of Birth: 2995-01-02", "date_of_birth"),
        ("Full Name: <script>synthetic</script>", "full_name"),
    ],
)
def test_invalid_fields_are_not_silently_corrected(text, key):
    field = parse_fields([PageResult(1, "native", native_lines(text, 1))])[key]
    assert field.value is None
    assert "invalid_field" in field.flags


def test_repeated_identical_fields_are_not_conflicts_and_missing_values_stay_missing():
    lines = native_lines("NIC: 901234567V\nNIC: 901234567V", 1)
    fields = parse_fields([PageResult(1, "native", lines)])
    assert fields["nic_number"].value == "901234567V"
    assert fields["nic_number"].flags == ()
    assert fields["date_of_birth"].value is None
    assert fields["date_of_birth"].flags == ("missing_field",)


def test_ocr_cannot_mark_a_candidate_as_citizen_confirmed():
    with pytest.raises(TypeError):
        CandidateField("SYNTHETIC", (1,), (1,), confirmed=True)


@pytest.mark.parametrize("error_type", [OSError, ValueError])
def test_file_and_parser_failures_preserve_the_public_failure_contract(error_type):
    class FailingOCR(FakeOCR):
        def read_pdf(self, *args):
            raise error_type("private-199512345678")

    with pytest.raises(ExtractionError, match="processing_failed") as error:
        extract_document(b"%PDF-synthetic", "application/pdf", engine=FailingOCR())
    assert "199512345678" not in str(error.value)


def test_private_result_repr_and_errors_do_not_expose_document_data(caplog):
    result = extract_document(
        b"%PDF-synthetic",
        "application/pdf",
        engine=FakeOCR(["\n".join(FRONT + BACK)]),
    )
    for private in (
        result,
        result.pages[0],
        result.pages[0].lines[0],
        *result.fields.values(),
    ):
        assert "199512345678" not in str(private) + repr(private)
        assert "SYNTHETIC CITIZEN" not in str(private) + repr(private)
    assert not caplog.records
    assert ExtractionError("199512345678").code == "processing_failed"


def test_preprocessing_rejects_wrong_formats_and_pixel_limits(monkeypatch):
    output = io.BytesIO()
    Image.new("RGB", (10, 10), "white").save(output, format="GIF")
    with pytest.raises(ExtractionError, match="unsupported_type"):
        ocr.preprocess_image(output.getvalue())
    monkeypatch.setattr(ocr, "MAX_PIXELS", 100)
    with pytest.raises(ExtractionError, match="pixel_limit"):
        ocr.preprocess_image(image_bytes(FRONT))


def test_blank_images_do_not_invoke_tesseract(monkeypatch):
    def unexpected_call(*args, **kwargs):
        pytest.fail("Blank image reached an OCR process")

    monkeypatch.setattr(ocr, "run_tool", unexpected_call)
    lines, flags = ocr.LocalOCR().recognize(image_bytes(), 1)
    assert lines == ()
    assert flags == ("blank_page",)


@pytest.mark.parametrize(
    "failure",
    [
        subprocess.TimeoutExpired("private-199512345678", 20),
        OSError("private-199512345678"),
    ],
)
def test_child_process_errors_are_redacted_and_time_bounded(monkeypatch, failure):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/synthetic/" + name)

    def fail(arguments, **options):
        assert isinstance(arguments, list)
        assert options["timeout"] == 20
        assert options["stderr"] == subprocess.DEVNULL
        assert options.get("shell", False) is False
        raise failure

    monkeypatch.setattr(ocr.subprocess, "run", fail)
    with pytest.raises(ExtractionError) as error:
        ocr.run_tool(["tesseract", "synthetic.png", "stdout"])
    assert "199512345678" not in str(error.value)


def test_missing_tool_and_oversized_output_fail_closed(monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: None)
    with pytest.raises(ExtractionError, match="tool_unavailable"):
        ocr.run_tool(["tesseract"])
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/synthetic/" + name)
    monkeypatch.setattr(ocr, "MAX_OUTPUT_BYTES", 1)

    def oversized(*args, **kwargs):
        kwargs["stdout"].write(b"xx")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(ocr.subprocess, "run", oversized)
    with pytest.raises(ExtractionError, match="output_limit"):
        ocr.run_tool(["tesseract"])


def test_pdf_page_limits_are_checked_before_text_or_raster_processing(monkeypatch):
    calls = []

    def info(arguments):
        calls.append(arguments[0])
        return b"Pages: 11\nEncrypted: no\n"

    monkeypatch.setattr(ocr, "run_tool", info)
    with pytest.raises(ExtractionError, match="page_limit"):
        ocr.LocalOCR().read_pdf(text_pdf([FRONT]), 10, 1000)
    assert calls == ["pdfinfo"]


def test_tsv_line_references_boxes_and_confidence_are_preserved():
    tsv = (
        "level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t10\t20\t30\t15\t90\tNIC:\n"
        "5\t1\t1\t1\t50\t20\t100\t15\t80\t199512345678\n"
    )
    line = ocr.parse_tsv(tsv.encode(), 2)[0]
    assert line.text == "NIC: 199512345678"
    assert (line.page, line.line, line.confidence, line.bbox) == (
        2,
        1,
        85,
        (10, 20, 140, 15),
    )


@pytest.mark.parametrize("word", ['"மாதிரி', '"மாதிரி"', '"sample', '"'])
def test_literal_quotes_cannot_pull_tsv_metadata_into_recognized_text(word):
    header = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
        "left\ttop\twidth\theight\tconf\ttext\n"
    )
    data = (
        header
        + f"5\t1\t1\t1\t1\t1\t10\t20\t30\t15\t90\t{word}\n"
        + "4\t1\t1\t1\t2\t0\t10\t50\t90\t15\t-1\t\n"
        + "5\t1\t1\t1\t2\t1\t10\t50\t90\t15\t80\tஅடுத்தது\n"
    )
    lines = ocr.parse_tsv(data.encode("utf-8"), 1)
    assert [line.text for line in lines] == [word, "அடுத்தது"]
    assert all("\t" not in line.text and "\n" not in line.text for line in lines)
    assert lines[1].bbox == (10, 50, 90, 15)
    assert lines[1].confidence == 80


@pytest.mark.parametrize(
    "row",
    ["5\t1\t1\t1\t10\t20\t30\t15\t90", "5\t1\t1\t1\t10\t20\t30\t15\t90\tword\textra"],
    ids=["missing-field", "extra-field"],
)
def test_malformed_tsv_rows_fail_without_echoing_metadata(row):
    header = (
        "level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n"
    )
    with pytest.raises(ExtractionError, match="processing_failed"):
        ocr.parse_tsv((header + row + "\n").encode(), 1)


@pytest.mark.parametrize("value", [b"bad-header", b"\xff", b""])
def test_malformed_tsv_has_no_raw_error_text(value):
    with pytest.raises(ExtractionError, match="processing_failed"):
        ocr.parse_tsv(value, 1)


@pytest.mark.parametrize("failure", [False, True], ids=["success", "invalid-text"])
def test_private_pdf_temporary_files_are_removed_after_success_or_failure(
    monkeypatch,
    failure,
):
    paths = []

    def extract(arguments):
        if arguments[0] == "pdfinfo":
            paths.append(Path(arguments[1]))
            assert paths[-1].is_file()
            return b"Pages: 1\nEncrypted: no\n"
        return b"private-199512345678\xff" if failure else b"synthetic text"

    monkeypatch.setattr(ocr, "run_tool", extract)
    if failure:
        with pytest.raises(ExtractionError, match="processing_failed") as error:
            ocr.LocalOCR().read_pdf(b"%PDF-synthetic", 10, 1000)
        assert "199512345678" not in str(error.value)
    else:
        assert ocr.LocalOCR().read_pdf(b"%PDF-synthetic", 10, 1000) == [
            "synthetic text"
        ]
    assert paths and all(not path.parent.exists() for path in paths)


def test_image_exif_orientation_is_applied_before_ocr():
    source = Image.new("RGB", (80, 40), "white")
    metadata = Image.Exif()
    metadata[274] = 6
    data = io.BytesIO()
    source.save(data, format="JPEG", exif=metadata)
    normalized, _ = ocr.preprocess_image(data.getvalue())
    with Image.open(io.BytesIO(normalized)) as result:
        assert result.size == (40, 80)


@pytest.mark.parametrize("language", ["ta", "ta-en"])
def test_tamil_full_text_is_enabled_without_running_the_english_field_parser(language):
    result = extract_document(
        b"%PDF-synthetic",
        "application/pdf",
        include_fields=False,
        language=language,
        engine=FakeOCR(["சோதனை ஆவணம் பெயர்: மாதிரி குழந்தை"]),
    )
    assert not result.fields
    assert "unsupported_language" not in result.flags
    assert "குழந்தை" in result.pages[0].lines[0].text


@pytest.mark.parametrize("layout", ["block", "document", "sparse"])
def test_ocr_language_and_layout_reach_only_fixed_tool_arguments(monkeypatch, layout):
    calls = []

    def recognize(arguments, *, timeout_seconds):
        calls.append(arguments)
        assert timeout_seconds == ocr.TOOL_TIMEOUT_SECONDS
        return b"level\tblock_num\tpar_num\tline_num\ttext\tconf\tleft\ttop\twidth\theight\n"

    monkeypatch.setattr(ocr, "run_tool", recognize)
    ocr.LocalOCR("ta-en", layout).recognize(image_bytes(FRONT), 1)
    assert calls[0][calls[0].index("-l") + 1] == "tam+eng"
    assert calls[0][calls[0].index("--psm") + 1] == ocr.OCR_LAYOUTS[layout]


@pytest.mark.parametrize("layout", ["../private", "6;echo unsafe", "", None])
def test_unknown_layout_options_are_rejected(layout):
    with pytest.raises(ExtractionError, match="unsupported_layout"):
        extract_document(b"%PDF-test", "application/pdf", layout=layout)


def test_small_printed_images_are_upscaled_within_pixel_limits():
    normalized, _ = ocr.preprocess_image(image_bytes(FRONT, small=True))
    with Image.open(io.BytesIO(normalized)) as result:
        assert result.size == (900, 450)
        assert result.width * result.height <= ocr.MAX_PIXELS


def test_evaluation_report_contains_counts_and_flags_without_extracted_values(
    monkeypatch,
):
    result = extract_document(
        b"%PDF-synthetic", "application/pdf", engine=FakeOCR(["\n".join(FRONT + BACK)])
    )
    monkeypatch.setattr(
        evaluate_extraction, "run_tool", lambda _: b"tesseract synthetic\n"
    )
    monkeypatch.setattr(
        evaluate_extraction,
        "evaluation_cases",
        lambda: [
            ("synthetic-fixed-case", b"%PDF-synthetic", "application/pdf", EXPECTED)
        ],
    )
    monkeypatch.setattr(evaluate_extraction, "extract_document", lambda *args: result)
    report = evaluate_extraction.evaluate()
    assert report["exact_match_rate"] == 1
    assert report["cases"][0]["review_required"] is True
    wire = json.dumps(report)
    assert all(value not in wire for value in EXPECTED.values())
