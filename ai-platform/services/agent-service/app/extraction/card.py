"""Optional local card framing; geometry never establishes identity or accuracy."""

import base64
import io

import cv2
import numpy as np
from PIL import Image

from app.extraction.models import ExtractionError
from app.extraction.ocr import MAX_OUTPUT_BYTES, MAX_PIXELS, load_image

# These conservative geometry limits are prototype heuristics, not calibrated
# probabilities. Small inner boxes and ambiguous front/back layouts stay intact.

DETECTION_SIDE = 1000
MIN_AREA_FRACTION = 0.10
MAX_AREA_FRACTION = 0.95


def ordered_corners(points):
    """Order a convex quadrilateral clockwise, starting at its upper-left corner."""

    center = points.mean(axis=0)
    angles = np.arctan2(points[:, 1] - center[1], points[:, 0] - center[0])
    ordered = points[np.argsort(angles)]
    return np.roll(ordered, -int(np.argmin(ordered.sum(axis=1))), axis=0)


def find_card(image):
    """Return one plausible boundary; decline rather than choose between cards."""

    scale = min(1, DETECTION_SIDE / max(image.size))
    size = tuple(max(1, round(value * scale)) for value in image.size)
    small = np.asarray(image.resize(size, Image.Resampling.LANCZOS))
    grey = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(grey, (5, 5), 0), 40, 120)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    candidates = []
    image_area = small.shape[0] * small.shape[1]

    # Bound candidate processing independently of text density. Duplicate inner
    # and outer edges of the same card must not count as separate documents.

    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:80]:
        area = cv2.contourArea(contour)
        if not MIN_AREA_FRACTION <= area / image_area <= MAX_AREA_FRACTION:
            continue
        polygon = cv2.approxPolyDP(contour, 0.025 * cv2.arcLength(contour, True), True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue
        points = ordered_corners(polygon.reshape(4, 2).astype(np.float32))
        sides = np.linalg.norm(points - np.roll(points, -1, axis=0), axis=1)
        width, height = max(sides[0], sides[2]), max(sides[1], sides[3])
        if (
            min(width, height) < 60
            or not 1.3 <= max(width, height) / min(width, height) <= 1.95
        ):
            continue
        if max(sides[0], sides[2]) / min(sides[0], sides[2]) > 1.5:
            continue
        if max(sides[1], sides[3]) / min(sides[1], sides[3]) > 1.5:
            continue
        duplicate = False
        for previous in candidates:
            overlap, _ = cv2.intersectConvexConvex(points, previous)
            union = area + cv2.contourArea(previous) - overlap
            if union > 0 and overlap / union > 0.8:
                duplicate = True
                break
        if not duplicate:
            candidates.append(points)
    if len(candidates) != 1:
        return None, "multiple_card_candidates" if candidates else "card_not_found"
    return candidates[0] / scale, "card_crop_proposed"


def prepare_card(data):
    """Produce an in-memory preview, never silently replacing the uploaded image."""

    image = load_image(data)
    try:
        cv2.setNumThreads(2)
        points, status = find_card(image)
        result = {"status": status, "review_required": True, "saved": False}
        if points is None:
            return result
        sides = np.linalg.norm(points - np.roll(points, -1, axis=0), axis=1)
        width = max(1, round(float(max(sides[0], sides[2]))))
        height = max(1, round(float(max(sides[1], sides[3]))))
        if width * height > MAX_PIXELS:
            raise ExtractionError("pixel_limit")
        destination = np.array(
            [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]],
            dtype=np.float32,
        )
        transform = cv2.getPerspectiveTransform(points.astype(np.float32), destination)
        cropped = cv2.warpPerspective(np.asarray(image), transform, (width, height))
        output = io.BytesIO()
        Image.fromarray(cropped).save(output, format="PNG")
        encoded = output.getvalue()
        if len(encoded) > MAX_OUTPUT_BYTES:
            raise ExtractionError("output_limit")
        result.update(
            image_base64=base64.b64encode(encoded).decode("ascii"),
            width=width,
            height=height,
        )
        return result
    except cv2.error:
        raise ExtractionError("processing_failed") from None
