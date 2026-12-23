"""Local CLI paths and Docker arguments cannot escape their documented scope."""

import json
import sys

import pytest

from scripts import check_privacy_postgres, evaluation_files
from scripts.evaluate_grounding import read_json
from scripts.evaluate_retrieval import read_json as read_retrieval_json


@pytest.fixture
def data_root(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.setattr(evaluation_files, "DATA_ROOT", root)
    return root


@pytest.mark.parametrize("reader", [read_json, read_retrieval_json])
def test_only_regular_checkout_json_is_read(data_root, reader):
    path = data_root / "observations.json"
    path.write_text(json.dumps({"synthetic": True}), encoding="utf-8")
    assert reader(path) == {"synthetic": True}


@pytest.mark.parametrize("name", ["../outside.json", ".git/config.json", ".env", "code.py"])
def test_private_external_and_non_data_paths_are_rejected(data_root, name):
    path = data_root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        evaluation_files.json_path(path)


def test_symlink_escape_is_checked_after_resolution(data_root, tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text("{}", encoding="utf-8")
    link = data_root / "linked.json"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("Creating symlinks needs additional OS permissions")
    with pytest.raises(ValueError):
        evaluation_files.json_path(link)


def test_profile_output_must_be_new_checkout_json(data_root):
    output = evaluation_files.json_path(data_root / "profile.json", output=True)
    with output.open("x", encoding="utf-8") as handle:
        handle.write("{}")
    with pytest.raises(ValueError):
        evaluation_files.json_path(output, output=True)
    with pytest.raises(ValueError):
        evaluation_files.json_path(data_root.parent / "outside.json", output=True)


@pytest.mark.parametrize("image", ["--privileged", "other/image:latest", "tag with spaces"])
def test_unapproved_image_is_rejected_before_any_docker_call(image, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Docker must not run for an invalid argument")

    monkeypatch.setattr(check_privacy_postgres.subprocess, "run", forbidden)
    monkeypatch.setattr(sys, "argv", ["check_privacy_postgres", "--image=" + image])
    with pytest.raises(SystemExit) as error:
        check_privacy_postgres.main()
    assert error.value.code == 2
