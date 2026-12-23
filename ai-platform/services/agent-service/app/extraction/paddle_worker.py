"""Private CPU inference child: local models only, fixed JSON output, no raw logs."""

import argparse
import json
import os
import sys
from contextlib import redirect_stderr, redirect_stdout

from app.extraction.paddle import DETECTION_MODEL, MODEL_ROOT, RECOGNITION_MODELS


def recognize(source, language):
    recognition_model = RECOGNITION_MODELS[language]
    detection = MODEL_ROOT / (DETECTION_MODEL + "_infer")
    recognition = MODEL_ROOT / (recognition_model + "_infer")
    if not all((path / "inference.yml").is_file() for path in (detection, recognition)):
        return {"error": "engine_unavailable"}

    # Explicit local directories prevent inference-time model downloading. Imports
    # and predictions run inside the parent's discarded-diagnostics boundary.

    import numpy as np
    from paddleocr import PaddleOCR
    from PIL import Image

    predictor = PaddleOCR(
        text_detection_model_name=DETECTION_MODEL,
        text_detection_model_dir=str(detection),
        text_recognition_model_name=recognition_model,
        text_recognition_model_dir=str(recognition),
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        device="cpu",
        cpu_threads=2,
        enable_mkldnn=False,
        text_det_limit_side_len=1600,
        text_det_limit_type="max",
        text_rec_score_thresh=0.0,
    )
    with Image.open(source) as image:
        width, height = image.size
        predictions = predictor.predict(np.asarray(image.convert("RGB")))
        rows = []
        for result in predictions:
            for text, score, polygon in zip(
                result["rec_texts"],
                result["rec_scores"],
                result["rec_polys"],
                strict=True,
            ):
                points = np.asarray(polygon)
                left = max(0, min(width, int(points[:, 0].min())))
                top = max(0, min(height, int(points[:, 1].min())))
                right = max(left, min(width, int(points[:, 0].max())))
                bottom = max(top, min(height, int(points[:, 1].max())))
                rows.append(
                    {
                        "text": text,
                        "score": float(score),
                        "bbox": [left, top, right - left, bottom - top],
                    }
                )
    return {"lines": rows}


def main():
    parser = argparse.ArgumentParser(description="Private local PaddleOCR worker")
    parser.add_argument("--language", choices=tuple(RECOGNITION_MODELS), required=True)
    parser.add_argument("--input", required=True)
    arguments = parser.parse_args()
    with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        try:
            payload = recognize(arguments.input, arguments.language)
        except ImportError:
            payload = {"error": "engine_unavailable"}
        except Exception:  # noqa: BLE001
            # Parser/model exceptions must not include document contents or paths
            # in a response, trace or diagnostic stream from this private worker.

            payload = {"error": "processing_failed"}
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
