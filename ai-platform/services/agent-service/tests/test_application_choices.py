"""Tests for the code readers of consent, upload-or-type and cancel replies."""

import pytest

from app.agents.application_agent.choices import (
    UPLOAD_DONE_MESSAGE,
    is_cancel,
    is_upload_done,
    read_choice,
    read_consent,
)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("yes", True),
        ("Yes please!", True),
        ("yeah sure", True),
        ("sure", True),
        ("ok, go ahead", True),
        ("okay", True),
        ("of course", True),
        ("you can", True),
        ("I agree", True),
        ("no problem", True),
        ("no problem, go ahead", True),
        ("no worries", True),
        ("not a problem", True),
        ("I don't mind", True),
        ("why not?", True),
        ("are you sure", None),
        ("sure, why do you need it", None),
        ("is it safe", None),
        ("can you use only my NIC", None),
        ("do you really need it", None),
        ("would that be ok", None),
        ("what details will you use", None),
        ("ok, how will you use them", None),
        ("yes, who can see it", None),
        ("where is it stored", None),
        ("sure, why not", True),
        ("why not", True),
        ("no problem, what do you need", None),
        ("ok go ahead", True),
        ("please do", True),
        ("no", False),
        ("nope", False),
        ("no thanks", False),
        ("don't", False),
        ("I don't want that", False),
        ("never", False),
        ("I'd rather not", False),
        ("not sure", None),
        ("I'm not sure", None),
        ("I don't know", None),
        ("dunno", None),
        ("maybe", None),
        ("maybe later", None),
        ("not ok", None),
        ("not okay", None),
        ("are you sure?", None),
        ("ok?", None),
        ("ok but only my NIC", None),
        ("no problem but don't use them", None),
        ("yes no", None),
        ("now", None),
        ("", None),
        ("yes I would like to know about the fees of this service and the documents I need", None),
    ],
)
def test_read_consent(message, expected):

    assert read_consent(message) is expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("upload", "upload"),
        ("I will upload", "upload"),
        ("I will upload a photo", "upload"),
        ("I'll upload it later", "upload"),
        ("type", "type"),
        ("typing", "type"),
        ("I'll type it", "type"),
        ("I will enter them myself", "type"),
        ("upload or type", None),
        ("I don't have the document", None),
        ("I can't upload", None),
        ("I don't want to type", None),
        ("I don't want to upload, I'll type", None),
        ("not sure", None),
        ("maybe upload", None),
        ("hmm", None),
        ("", None),
    ],
)
def test_read_choice(message, expected):

    assert read_choice(message) == expected


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("cancel", True),
        ("stop please", True),
        ("never mind", True),
        ("stop", True),
        ("Cancel the application", True),
        ("please stop it", True),
        ("I want to cancel the application", True),
        ("ok never mind", True),
        ("12 Bus Stop Road", False),
        ("Stop Lane", False),
        ("exit 5 Colombo", False),
        ("don't stop", False),
        ("Bus Stop Road Kandy Central Province", False),
        ("", False),
    ],
)
def test_is_cancel(message, expected):

    assert is_cancel(message) is expected


def test_upload_done_message_reads_as_an_upload_choice():

    assert read_choice(UPLOAD_DONE_MESSAGE) == "upload"


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (UPLOAD_DONE_MESSAGE, True),
        ("i uploaded and confirmed my document", True),
        ("I UPLOADED AND CONFIRMED MY DOCUMENT!", True),
        ("done", False),
        ("upload", False),
        ("I uploaded my NIC", False),
        ("", False),
    ],
)
def test_is_upload_done(message, expected):

    assert is_upload_done(message) is expected
