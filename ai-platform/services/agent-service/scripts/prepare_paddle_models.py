"""Build-time download of three official models; never used with citizen uploads."""

import hashlib
import json
import tarfile
import urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory

BASE = (
    "https://paddle-model-ecology.bj.bcebos.com/"
    "paddlex/official_inference_model/paddle3.0.0/"
)
MODELS = (
    "PP-OCRv5_mobile_det",
    "en_PP-OCRv5_mobile_rec",
    "ta_PP-OCRv5_mobile_rec",
)
DESTINATION = Path("/opt/govai-paddle-models")
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024

# These hashes pin the official archives inspected for this prototype. If an
# upstream file changes, stop the build and review it before updating the pin.

SHA256 = {
    "PP-OCRv5_mobile_det": "50446e5d01ac2a73d5319c89513281f6578414c888c602f9af13f93feefffc58",
    "en_PP-OCRv5_mobile_rec": "e595b4cf2ffad19fbb5a61ba345d63939577a3ab8717b6e5995642590c9101b4",
    "ta_PP-OCRv5_mobile_rec": "1bde8932e894a4668abee94592c44ea89a2a71720d93d79225f1af6f8dacb890",
}


def main():
    DESTINATION.mkdir(parents=True, exist_ok=True)
    manifest = {}
    with TemporaryDirectory(prefix="govai-model-build-") as temporary:
        for model in MODELS:
            url = BASE + model + "_infer.tar"
            archive = Path(temporary) / (model + ".tar")
            size = 0
            digest = hashlib.sha256()
            with (
                urllib.request.urlopen(url, timeout=60) as response,
                archive.open("wb") as output,
            ):
                while chunk := response.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_DOWNLOAD_BYTES:
                        raise RuntimeError(
                            "Official model archive exceeded the build limit"
                        )
                    digest.update(chunk)
                    output.write(chunk)
            if digest.hexdigest() != SHA256[model]:
                raise RuntimeError(
                    "Official model archive hash changed; review required"
                )
            with tarfile.open(archive) as source:
                source.extractall(DESTINATION, filter="data")
            directory = DESTINATION / (model + "_infer")
            if not (directory / "inference.yml").is_file():
                raise RuntimeError("Official model archive has an unexpected structure")
            manifest[model] = {"url": url, "sha256": digest.hexdigest(), "bytes": size}
            print("Prepared official model: " + model, flush=True)
    (DESTINATION / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
