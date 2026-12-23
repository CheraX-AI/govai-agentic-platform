"""Tests for app/llm/vision.py and app/tools/vision_ocr.py: the vision deployment OCR engine, with fake models."""

import base64
import io
import json
import struct
from types import SimpleNamespace

import pytest
from extraction_fakes import (
    NEW_NIC,
    TODAY,
    FakeOcrEngine,
    make_image,
    make_nic_ocr,
)
from helpers import make_settings
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langsmith import tracing_context
from langsmith.utils import tracing_is_enabled

from app.agents.extraction_agent.agent import ExtractionAgent
from app.agents.extraction_agent.config import ExtractionConfigError
from app.agents.extraction_agent.ports import OcrRejectedError, OcrUnavailableError
from app.agents.extraction_agent.schemas import (
    JPEG_MAGIC,
    MAX_OCR_LINES,
    DocumentImage,
)
from app.llm import vision
from app.llm.exceptions import (
    LLMAuthError,
    LLMConfigError,
    LLMError,
    LLMRequestError,
    LLMTimeoutError,
    LLMUnavailableError,
    UnsafeOutputError,
)
from app.llm.provider import create_llm_provider
from app.tools import vision_ocr
from app.tools.vision_ocr import (
    ENGINE_NAME,
    FIELD_LABELS,
    FallbackOcrEngine,
    VisionOcrEngine,
    check_vision,
    parse_vision_reply,
    prepare_image,
)

BOTH_SIDES = ["front", "back"]


# Fakes

class StubChatModel:
    """Returns one canned reply or raises canned errors, and records each call and whether tracing was on."""

    def __init__(self, text="{}", finish_reason="stop", errors=()):

        self.text = text
        self.finish_reason = finish_reason
        self.errors = list(errors)
        self.calls = []
        self.traced = []

    def invoke(self, messages, config=None, **kwargs):

        self.calls.append((messages, kwargs))
        self.traced.append(tracing_is_enabled())
        if self.errors:
            raise self.errors.pop(0)

        return AIMessage(content=self.text, response_metadata={"finish_reason": self.finish_reason})


def stub_provider(chat_model):

    provider = SimpleNamespace(chat_model=chat_model, settings=make_settings())

    return provider


def seconds_left():

    return 40.0


def identity(image):

    return image


def reply_with(fields=None, lines=None):

    return json.dumps({"fields": fields or {}, "lines": lines or []})


def fake_invoke(monkeypatch, reply=None, error=None):

    # Replace the model call of the engine and record what it was given
    calls = []

    def invoke(provider, prompt, images, seconds):

        calls.append((prompt, images))
        if error is not None:
            raise error

        return reply

    monkeypatch.setattr(vision_ocr, "invoke_vision", invoke)

    return calls


# Messages

def test_messages_hold_prompt_then_sides_and_images_in_order():

    images = [make_image("front"), make_image("back", media_type="image/png")]
    system, human = vision.build_vision_messages("synthetic prompt", images)

    assert isinstance(system, SystemMessage)
    assert system.content == "synthetic prompt"
    assert isinstance(human, HumanMessage)
    expected = []
    for image in images:
        url = f"data:{image.media_type};base64,{base64.b64encode(image.data).decode('ascii')}"
        expected.append({"type": "text", "text": f"Side: {image.side}"})
        expected.append({"type": "image_url", "image_url": {"url": url, "detail": "high"}})
    assert human.content == expected
    assert human.content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,")


# The model call

def test_invoke_returns_text_with_tracing_off():

    chat_model = StubChatModel(text="  synthetic reply  ")

    with tracing_context(enabled=True):
        answer = vision.invoke_vision(stub_provider(chat_model), "prompt", [make_image()], seconds_left)

    assert answer == "synthetic reply"
    assert chat_model.traced == [False]
    assert chat_model.calls[0][1] == {"timeout": 15}


@pytest.mark.parametrize("left", [0, -1])
def test_no_time_left_never_calls_the_model(left):

    chat_model = StubChatModel()

    with pytest.raises(LLMTimeoutError):
        vision.invoke_vision(stub_provider(chat_model), "prompt", [make_image()], lambda: left)

    assert chat_model.calls == []


@pytest.mark.parametrize("finish_reason", ["content_filter", "length"])
def test_filtered_or_cut_reply_is_refused(finish_reason):

    provider = stub_provider(StubChatModel(text="partial", finish_reason=finish_reason))

    with pytest.raises(LLMError):
        vision.invoke_vision(provider, "prompt", [make_image()], seconds_left)


@pytest.mark.parametrize("text", ["", "   "])
def test_empty_reply_is_refused(text):

    with pytest.raises(LLMError):
        vision.invoke_vision(stub_provider(StubChatModel(text=text)), "prompt", [make_image()], seconds_left)


def test_dropped_call_is_retried_once(monkeypatch):

    monkeypatch.setattr(vision.time, "sleep", lambda seconds: None)
    chat_model = StubChatModel(text="ok", errors=[ConnectionError("synthetic")])

    answer = vision.invoke_vision(stub_provider(chat_model), "prompt", [make_image()], seconds_left)

    assert answer == "ok"
    assert len(chat_model.calls) == 2


def test_second_dropped_call_is_raised(monkeypatch):

    monkeypatch.setattr(vision.time, "sleep", lambda seconds: None)
    chat_model = StubChatModel(errors=[ConnectionError("one"), ConnectionError("two"), ConnectionError("three")])

    with pytest.raises(LLMUnavailableError):
        vision.invoke_vision(stub_provider(chat_model), "prompt", [make_image()], seconds_left)

    assert len(chat_model.calls) == 2


def test_timeout_is_not_retried():

    chat_model = StubChatModel(errors=[TimeoutError("synthetic")])

    with pytest.raises(LLMTimeoutError):
        vision.invoke_vision(stub_provider(chat_model), "prompt", [make_image()], seconds_left)

    assert len(chat_model.calls) == 1


def test_vision_provider_changes_only_model_tokens_and_temperature():

    original = create_llm_provider(make_settings())
    before = original.settings.model_dump()

    created = vision.create_vision_provider(original, "vision-deployment-test", 1500)

    assert created.settings.model == "vision-deployment-test"
    assert created.settings.max_tokens == 1500
    assert created.settings.temperature == 0
    assert created.settings.endpoint == original.settings.endpoint
    assert created.chat_model.model_name == "vision-deployment-test"
    assert original.settings.model_dump() == before


# Reading the reply

def test_fields_become_labelled_pairs_and_lines():

    reply = reply_with(
        {"nic_number": {"value": "  1990 1370 0000 ", "side": "front"}, "address": {"value": "NO 12", "side": "back"}},
        [{"side": "front", "text": " SYNTHETIC TEST CARD "}],
    )

    result = parse_vision_reply(reply, BOTH_SIDES)

    assert result.engine == ENGINE_NAME == "azure_openai_vision"
    pairs = [(pair.label, pair.value, pair.side, pair.confidence) for pair in result.pairs]
    assert pairs == [
        (FIELD_LABELS["nic_number"], "1990 1370 0000", "front", None),
        (FIELD_LABELS["address"], "NO 12", "back", None),
    ]
    lines = [(line.text, line.side, line.confidence) for line in result.lines]
    assert lines == [("SYNTHETIC TEST CARD", "front", None)]


@pytest.mark.parametrize(
    "fields",
    [
        {"passport_number": {"value": "X", "side": "front"}},
        {"full_name": "TEST CITIZEN SAMPLE"},
        {"full_name": {"value": "TEST CITIZEN SAMPLE", "side": "back"}},
        {"full_name": {"value": "TEST CITIZEN SAMPLE", "side": "top"}},
        {"full_name": {"value": "", "side": "front"}},
        {"full_name": {"value": "   ", "side": "front"}},
        {"full_name": {"value": None, "side": "front"}},
        {"full_name": {"value": 5, "side": "front"}},
        {"full_name": {"side": "front"}},
    ],
)
def test_unusable_fields_are_skipped(fields):

    result = parse_vision_reply(reply_with(fields), ["front"])

    assert result.pairs == []


def test_unusable_lines_are_skipped():

    lines = [
        "text only",
        {"side": "back", "text": "not sent"},
        {"side": "top", "text": "unknown side"},
        {"text": "no side"},
        {"side": "front", "text": "  "},
        {"side": "front", "text": 7},
        {"side": "front", "text": "KEPT"},
    ]

    result = parse_vision_reply(reply_with(lines=lines), ["front"])

    assert [line.text for line in result.lines] == ["KEPT"]


def test_line_limit():

    lines = [{"side": "front", "text": f"line {number}"} for number in range(MAX_OCR_LINES + 25)]

    result = parse_vision_reply(reply_with(lines=lines), ["front"])

    assert len(result.lines) == MAX_OCR_LINES


def test_code_fences_around_json_are_ignored():

    reply = "```json\n" + reply_with({"full_name": {"value": "TEST CITIZEN SAMPLE", "side": "front"}}) + "\n```"

    result = parse_vision_reply(reply, ["front"])

    assert len(result.pairs) == 1


@pytest.mark.parametrize("reply", ["not json", "{broken", '{"fields": []}', '{"lines": {}}'])
def test_bad_replies_are_rejected(reply):

    with pytest.raises(OcrRejectedError):
        parse_vision_reply(reply, ["front"])


# The engine

def test_engine_sends_prepared_images(monkeypatch):

    calls = fake_invoke(monkeypatch, reply=reply_with())
    images = [make_image("front"), make_image("back")]

    result = VisionOcrEngine(object(), prepare=identity).read(images, seconds_left)

    assert result.engine == ENGINE_NAME
    assert calls == [(vision_ocr.VISION_PROMPT, images)]


@pytest.mark.parametrize(
    "error, expected",
    [
        (LLMTimeoutError("x"), OcrUnavailableError),
        (LLMUnavailableError("x"), OcrUnavailableError),
        (LLMAuthError("x"), OcrUnavailableError),
        (LLMConfigError("x"), OcrUnavailableError),
        (LLMRequestError("x"), OcrRejectedError),
        (UnsafeOutputError("x"), OcrRejectedError),
        (LLMError("x"), OcrRejectedError),
    ],
)
def test_llm_errors_are_mapped(monkeypatch, error, expected):

    fake_invoke(monkeypatch, error=error)

    with pytest.raises(expected) as raised:
        VisionOcrEngine(object(), prepare=identity).read([make_image()], seconds_left)

    if expected is OcrUnavailableError:
        assert str(raised.value) == "OCR engine unavailable"


def test_engine_stops_when_time_is_nearly_gone(monkeypatch):

    calls = fake_invoke(monkeypatch, reply=reply_with())
    engine = VisionOcrEngine(object(), prepare=identity)

    with pytest.raises(OcrUnavailableError):
        engine.read([make_image()], lambda: vision_ocr.MIN_VISION_SECONDS - 0.1)

    assert calls == []


# Through the agent

def vision_fields(date_of_birth="16/05/1990"):

    fields = {
        "nic_number": {"value": "1990 1370 0000", "side": "front"},
        "full_name": {"value": "TEST CITIZEN SAMPLE", "side": "front"},
        "date_of_birth": {"value": date_of_birth, "side": "front"},
        "gender": {"value": "M", "side": "front"},
        "address": {"value": "NO 12, TEMPLE ROAD, TESTVILLE", "side": "back"},
    }

    return fields


def extract_with(monkeypatch, fields, lines=None):

    fake_invoke(monkeypatch, reply=reply_with(fields, lines))
    agent = ExtractionAgent(VisionOcrEngine(object(), prepare=identity), None, today=lambda: TODAY)
    result = agent.extract("nic", [make_image("front"), make_image("back")], seconds_left)

    return result


def test_agent_reads_a_vision_reply(monkeypatch):

    result = extract_with(monkeypatch, vision_fields())

    assert result.fields["nic_number"].value == NEW_NIC
    assert result.fields["date_of_birth"].value == "1990-05-16"
    assert result.nic_format == "new"
    assert result.fields["address_line_1"].value is not None
    assert result.fields["address_line_1"].side == "back"
    for name in ("nic_number", "full_name", "date_of_birth", "gender", "address_line_1"):
        assert result.fields[name].origin == "model"
        assert result.fields[name].confidence == "medium"
    for field in result.fields.values():
        assert field.confidence != "high"


def test_agent_flags_a_birth_date_that_disagrees_with_the_nic(monkeypatch):

    result = extract_with(monkeypatch, vision_fields(date_of_birth="17/05/1990"))

    assert "nic_birth_date_mismatch" in result.issues
    assert result.fields["date_of_birth"].confidence == "low"
    assert result.fields["nic_number"].confidence == "low"


def test_nic_number_found_in_vision_lines_keeps_the_model_origin(monkeypatch):

    result = extract_with(monkeypatch, {}, lines=[{"side": "front", "text": "1990 1370 0000"}])

    assert "nic_number_found_by_shape" in result.issues
    for name in ("nic_number", "date_of_birth", "gender"):
        assert result.fields[name].value is not None
        assert result.fields[name].origin == "model"


def test_local_engine_values_keep_the_text_origin():

    agent = ExtractionAgent(FakeOcrEngine(result=make_nic_ocr()), None, today=lambda: TODAY)

    result = agent.extract("nic", [make_image("front"), make_image("back")], seconds_left)

    assert result.fields["full_name"].origin == "ocr_label"


# Fallback

@pytest.mark.parametrize("error", [OcrUnavailableError("x"), OcrRejectedError("x")])
def test_fallback_is_used_when_the_primary_fails(error):

    fallback = FakeOcrEngine(result=make_nic_ocr())
    engine = FallbackOcrEngine(FakeOcrEngine(error=error), fallback)

    result = engine.read([make_image()], seconds_left)

    assert result is fallback.result
    assert fallback.calls == [["front"]]


@pytest.mark.parametrize("error", [OcrUnavailableError("primary"), OcrRejectedError("primary")])
def test_no_time_for_a_fallback_keeps_the_primary_error(error):

    fallback = FakeOcrEngine(result=make_nic_ocr())
    engine = FallbackOcrEngine(FakeOcrEngine(error=error), fallback, min_seconds=10)

    with pytest.raises(type(error)) as raised:
        engine.read([make_image()], lambda: 9.0)

    assert raised.value is error
    assert fallback.calls == []


def test_fallback_is_not_called_when_the_primary_succeeds():

    primary = FakeOcrEngine(result=make_nic_ocr())
    fallback = FakeOcrEngine(result=make_nic_ocr())

    result = FallbackOcrEngine(primary, fallback).read([make_image()], seconds_left)

    assert result is primary.result
    assert fallback.calls == []


# Preparing photos

def picture(size, image_format="JPEG", orientation=None, side="front"):

    Image = pytest.importorskip("PIL.Image")
    output = io.BytesIO()
    options = {}
    if orientation is not None:
        exif = Image.Exif()
        exif[0x0112] = orientation
        options["exif"] = exif
    Image.new("RGB", size, "white").save(output, format=image_format, **options)
    media_type = "image/jpeg" if image_format == "JPEG" else "image/png"

    return DocumentImage(side=side, media_type=media_type, data=output.getvalue())


def size_of(image):

    Image = pytest.importorskip("PIL.Image")
    with Image.open(io.BytesIO(image.data)) as opened:
        return opened.format, opened.size


def test_large_photo_is_shrunk_and_keeps_its_side():

    prepared = prepare_image(picture((4000, 3000), side="back"))

    image_format, size = size_of(prepared)
    assert prepared.side == "back"
    assert prepared.media_type == "image/jpeg"
    assert image_format == "JPEG"
    assert size == (2048, 1536)


def test_rotated_photo_comes_back_upright():

    prepared = prepare_image(picture((400, 200), orientation=6))

    assert size_of(prepared)[1] == (200, 400)


def test_png_becomes_jpeg():

    prepared = prepare_image(picture((300, 200), image_format="PNG"))

    assert prepared.media_type == "image/jpeg"
    assert size_of(prepared) == ("JPEG", (300, 200))


def test_broken_photo_is_rejected():

    pytest.importorskip("PIL.Image")
    image = DocumentImage(side="front", media_type="image/jpeg", data=JPEG_MAGIC + b"not an image")

    with pytest.raises(OcrRejectedError):
        prepare_image(image)


@pytest.mark.parametrize("error", [SyntaxError("broken PNG file"), struct.error("bad EXIF")])
def test_pillow_parse_errors_are_rejected(monkeypatch, error):

    Image = pytest.importorskip("PIL.Image")

    def broken_open(*args, **kwargs):
        raise error

    monkeypatch.setattr(Image, "open", broken_open)

    with pytest.raises(OcrRejectedError):
        prepare_image(picture((10, 10)))


def test_check_vision_passes_with_pillow():

    pytest.importorskip("PIL.Image")

    check_vision()


def test_check_vision_fails_without_pillow(monkeypatch):

    monkeypatch.setattr(vision_ocr.importlib.util, "find_spec", lambda name: None)

    with pytest.raises(ExtractionConfigError, match="Pillow"):
        check_vision()
