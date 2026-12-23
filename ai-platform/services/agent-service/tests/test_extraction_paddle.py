"""Optional engine contracts and offline inference on known synthetic images."""

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest
from extraction_fixtures import BIRTH_CERTIFICATE, image_bytes, tamil_image_bytes

from app.extraction import paddle, paddle_worker
from app.extraction.models import ExtractionError
from app.extraction.pipeline import extract_document


def test_paddle_regions_preserve_literal_text_coordinates_and_diagnostic_score():
    data = {
        "lines": [
            {"text": '"மாதிரி <script> 123', "score": 0.75, "bbox": [1, 2, 30, 40]}
        ]
    }
    line = paddle.parse_paddle_result(json.dumps(data).encode(), 2)[0]
    assert line.text == '"மாதிரி <script> 123'
    assert line.bbox == (1, 2, 30, 40)
    assert line.confidence == 75
    assert line.page == 2


@pytest.mark.parametrize(
    "data",
    [
        b"not-json",
        b"null",
        b'{"lines":{}}',
        b'{"lines":[{"text":"x","score":9,"bbox":[0,0,1,1]}]}',
        b'{"lines":[{"text":"x","score":0.5,"bbox":[-1,0,1,1]}]}',
        b'{"lines":[{"text":"x\\n5\\t1","score":0.5,"bbox":[0,0,1,1]}]}',
    ],
)
def test_malformed_paddle_output_is_rejected_without_raw_details(data):
    with pytest.raises(ExtractionError, match="processing_failed"):
        paddle.parse_paddle_result(data, 1)


def test_missing_optional_engine_returns_a_fixed_error():
    with pytest.raises(ExtractionError, match="engine_unavailable"):
        paddle.parse_paddle_result(b'{"error":"engine_unavailable"}', 1)


def test_paddle_blank_page_never_starts_a_model_process(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("A blank page must not start PaddleOCR")

    monkeypatch.setattr(paddle, "run_tool", unexpected)
    assert paddle.PaddleLocalOCR("en").recognize(image_bytes(), 1) == (
        (),
        ("blank_page",),
    )


def test_adapter_uses_a_bounded_process_and_deletes_the_private_image(monkeypatch):
    sources = []

    def child(arguments, *, timeout_seconds):
        assert arguments[:3] == [sys.executable, "-m", "app.extraction.paddle_worker"]
        assert timeout_seconds == 90
        assert arguments[arguments.index("--language") + 1] == "ta"
        source = Path(arguments[-1])
        assert source.is_file()
        sources.append(source)
        return b'{"lines":[]}'

    monkeypatch.setattr(paddle, "run_tool", child)
    paddle.PaddleLocalOCR("ta").recognize(image_bytes(BIRTH_CERTIFICATE), 1)
    assert sources and not sources[0].parent.exists()


def test_worker_failure_prints_only_a_fixed_error(monkeypatch, capsys):
    def fail(*args):
        print("SYNTHETIC PRIVATE 199512345678")
        raise RuntimeError("SYNTHETIC PRIVATE 199512345678")

    monkeypatch.setattr(paddle_worker, "recognize", fail)
    monkeypatch.setattr(
        sys, "argv", ["worker", "--language", "en", "--input", "private.png"]
    )
    paddle_worker.main()
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"error": "processing_failed"}
    assert "199512345678" not in captured.out + captured.err


def test_unknown_engine_cannot_be_a_module_or_command():
    with pytest.raises(ExtractionError, match="unsupported_engine"):
        extract_document(b"%PDF-test", "application/pdf", ocr_engine="private;command")


@pytest.fixture
def paddle_runtime():
    if os.environ.get("GOVAI_PADDLE_REQUIRED") != "1":
        pytest.skip(
            "Run the optional paddle-review image for mandatory Paddle inference"
        )
    assert importlib.util.find_spec("paddleocr") is not None
    assert paddle.MODEL_ROOT.is_dir()


@pytest.mark.parametrize("language", ["en", "ta", "ta-en"])
def test_actual_paddle_cpu_inference_without_network_or_provider_keys(
    paddle_runtime, language
):
    data = image_bytes(BIRTH_CERTIFICATE) if language == "en" else tamil_image_bytes()
    result = extract_document(
        data, "image/png", language=language, include_fields=False, ocr_engine="paddle"
    )
    text = " ".join(line.text for line in result.pages[0].lines)
    assert result.pages[0].method == "paddle"
    assert result.review_required and not result.fields
    if language == "en":
        assert "SYNTHETIC CHILD" in text
        assert "SYNTHETIC MOTHER" in text
    else:
        assert "மாதிரி" in text
        assert "குழந்தை" in text
