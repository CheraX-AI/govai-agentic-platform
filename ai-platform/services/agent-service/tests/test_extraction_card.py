"""Synthetic card geometry and private preview boundary regression checks."""

import base64
import io

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.extraction import card, review
from app.extraction.models import ExtractionError


def scene(*, multiple=False, perspective=False):
    image = Image.new("RGB", (1000, 800), "#314558")
    draw = ImageDraw.Draw(image)
    if multiple:
        for top in (50, 440):
            draw.rectangle(
                (200, top, 800, top + 340), fill="white", outline="black", width=4
            )
    elif perspective:
        draw.polygon([(150, 200), (820, 120), (860, 530), (190, 600)], fill="white")
    else:
        draw.rectangle((160, 170, 840, 590), fill="white", outline="black", width=4)
        draw.text((240, 270), "SYNTHETIC CARD TEST ONLY", fill="black")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


@pytest.mark.parametrize("perspective", [False, True])
def test_single_card_is_cropped_without_modifying_input(perspective):
    data = scene(perspective=perspective)
    before = bytes(data)
    result = card.prepare_card(data)
    assert result["status"] == "card_crop_proposed"
    assert result["review_required"] and not result["saved"]
    cropped = Image.open(io.BytesIO(base64.b64decode(result["image_base64"])))
    assert 600 < cropped.width < 750
    assert 350 < cropped.height < 480
    assert data == before


def test_two_cards_are_not_silently_reduced_to_one():
    result = card.prepare_card(scene(multiple=True))
    assert result["status"] == "multiple_card_candidates"
    assert "image_base64" not in result


def test_blank_page_does_not_produce_a_crop():
    output = io.BytesIO()
    Image.new("RGB", (500, 500), "white").save(output, format="PNG")
    assert card.prepare_card(output.getvalue())["status"] == "card_not_found"


def test_arbitrary_small_text_box_is_not_treated_as_a_card():
    image = Image.new("RGB", (1000, 800), "white")
    ImageDraw.Draw(image).rectangle((400, 350, 600, 450), outline="black", width=3)
    assert card.find_card(image)[0] is None


def test_invalid_images_fail_without_exposing_the_input(caplog):
    with pytest.raises(ExtractionError) as error:
        card.prepare_card(b"SYNTHETIC PRIVATE TEST-0001")
    assert error.value.code == "invalid_document"
    assert "TEST-0001" not in str(error.value) + caplog.text


def test_opencv_errors_are_replaced_with_a_fixed_error(monkeypatch, caplog):
    def fail(*args):
        raise cv2.error("SYNTHETIC PRIVATE TEST-0001")

    monkeypatch.setattr(card, "find_card", fail)
    with pytest.raises(ExtractionError) as error:
        card.prepare_card(scene())
    assert error.value.code == "processing_failed"
    assert "TEST-0001" not in str(error.value) + caplog.text


def test_preview_image_and_source_are_never_logged(caplog):
    with TestClient(review.app, base_url="http://localhost:8095") as client:
        response = client.post(
            "/prepare-card",
            content=scene(),
            headers={
                "Origin": "http://localhost:8095",
                "X-GovAI-Review": "1",
                "Content-Type": "image/png",
            },
        )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "card_crop_proposed"
    assert response.headers["cache-control"] == "no-store"
    assert result["image_base64"] not in caplog.text


@pytest.mark.parametrize(
    "origin,media_type,body,status",
    [
        ("https://untrusted.example", "image/png", b"test", 403),
        ("http://localhost:8095", "application/pdf", b"%PDF-test", 415),
        ("http://localhost:8095", "image/png", b"test", 422),
    ],
)
def test_card_preview_uses_the_same_private_upload_boundary(
    origin, media_type, body, status
):
    with TestClient(review.app, base_url="http://localhost:8095") as client:
        response = client.post(
            "/prepare-card",
            content=body,
            headers={
                "Origin": origin,
                "X-GovAI-Review": "1",
                "Content-Type": media_type,
            },
        )
    assert response.status_code == status


def test_corner_order_is_consistent_when_contour_starts_at_another_corner():
    expected = np.array([[10, 10], [90, 10], [90, 60], [10, 60]], dtype=np.float32)
    np.testing.assert_array_equal(
        card.ordered_corners(np.roll(expected, 2, axis=0)), expected
    )
