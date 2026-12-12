"""Tests for the deterministic block builder: synthetic English, Sinhala and Tamil answers, no
model call.
"""

from app.agents.knowledge_agent.blocks_builder import build_blocks
from app.agents.orchestrator.constants import (
    FAILURE_INSUFFICIENT_KNOWLEDGE,
    FAILURE_INVALID_QUESTION,
    FAILURE_SAFETY_RESTRICTION,
    INSUFFICIENT_KNOWLEDGE_REPLY,
)
from app.api.blocks import answer_blocks
from app.intent.models import INTENT_CHAT, INTENT_CLARIFY

ENGLISH_ANSWER = """To renew a synthetic test passport, follow this guide.

**Documents to bring:**
- Old test passport
- Synthetic ID card
- Marriage certificate (optional)

Follow these steps:
1. **Fill the form**: Complete test form TF-1.
2. Hand it in at the test counter.
   Keep the receipt.
3. Collect the passport.

Processing takes about two synthetic weeks."""

SINHALA_ANSWER = """පරීක්ෂණ ගමන් බලපත්‍රයක් සඳහා පහත පියවර අනුගමනය කරන්න.

### අවශ්‍ය ලේඛන
- ජාතික හැඳුනුම්පත
- උප්පැන්න සහතිකය (විකල්ප)

1. අයදුම්පත පුරවන්න.
2. කාර්යාලයට භාර දෙන්න."""

TAMIL_ANSWER = """சோதனை கடவுச்சீட்டுக்கு விண்ணப்பிக்க:

1. விண்ணப்பப் படிவத்தை நிரப்பவும்.
2. அலுவலகத்தில் சமர்ப்பிக்கவும்.

## தேவையான ஆவணங்கள்
* தேசிய அடையாள அட்டை
* பிறப்புச் சான்றிதழ்"""

NEVER_BUILT = {"fees", "office_details", "download", "follow_up_questions"}


# Helper functions


def types_of(blocks):

    types = []
    for block in blocks:
        types.append(block["type"])

    return types


# English


def test_english_answer_becomes_text_checklist_steps_text():

    blocks = build_blocks(ENGLISH_ANSWER)

    assert types_of(blocks) == ["text", "document_checklist", "steps", "text"]
    assert blocks[0]["text"] == "To renew a synthetic test passport, follow this guide."
    assert blocks[1]["title"] == "Documents to bring"
    assert [item["required"] for item in blocks[1]["items"]] == [True, True, False]
    assert blocks[2]["title"] == "Follow these steps"
    assert blocks[2]["items"][0] == {
        "title": "Fill the form",
        "text": "Complete test form TF-1.",
    }
    assert (
        blocks[2]["items"][1]["text"]
        == "Hand it in at the test counter.\nKeep the receipt."
    )
    assert blocks[3]["text"] == "Processing takes about two synthetic weeks."


def test_built_blocks_pass_the_contract():

    blocks = answer_blocks(ENGLISH_ANSWER)

    assert blocks is not None
    assert [block.type for block in blocks] == [
        "text",
        "document_checklist",
        "steps",
        "text",
    ]


def test_bullets_without_a_documents_heading_stay_text():

    answer = "Some facts:\n- One synthetic fact\n- Another synthetic fact"

    assert build_blocks(answer) == []


def test_plain_prose_gives_no_blocks():

    assert build_blocks("A single synthetic paragraph.\n\nAnd a second one.") == []
    assert build_blocks("") == []
    assert build_blocks("   ") == []


def test_never_builds_unverified_block_types():

    answer = (
        "## Fees\n- Normal: LKR 1500\n\n## Office\n- Address: 1 Test Road\n\n"
        "1. Visit https://www.test.gov.lk/form.pdf"
    )

    for block in build_blocks(answer):
        assert block["type"] not in NEVER_BUILT


def test_control_characters_are_removed_and_line_breaks_unified():

    blocks = build_blocks("Intro\u0007 text.\r\n\r\n1. First\r\n2. Second")

    assert blocks[0] == {"type": "text", "text": "Intro text."}
    assert blocks[1]["items"] == [{"text": "First"}, {"text": "Second"}]


def test_html_in_the_answer_drops_all_blocks_but_not_the_answer():

    answer = "Intro <script>x</script>\n\n1. First\n2. Second"

    assert build_blocks(answer) != []
    assert answer_blocks(answer) is None


def test_too_many_items_drop_all_blocks():

    lines = []
    for number in range(1, 23):
        lines.append(f"{number}. Synthetic step {number}")

    assert answer_blocks("\n".join(lines)) is None


# Sinhala and Tamil


def test_sinhala_answer_keeps_its_text_and_zero_width_joiners():

    blocks = build_blocks(SINHALA_ANSWER)

    assert types_of(blocks) == ["text", "document_checklist", "steps"]
    assert blocks[1]["title"] == "අවශ්‍ය ලේඛන"
    assert "‍" in blocks[1]["title"]
    assert [item["required"] for item in blocks[1]["items"]] == [True, False]
    assert answer_blocks(SINHALA_ANSWER) is not None


def test_tamil_answer_with_a_documents_heading():

    blocks = build_blocks(TAMIL_ANSWER)

    assert types_of(blocks) == ["steps", "document_checklist"]
    assert blocks[0]["title"] == "சோதனை கடவுச்சீட்டுக்கு விண்ணப்பிக்க"
    assert blocks[1]["items"][0] == {"text": "தேசிய அடையாள அட்டை", "required": True}
    assert answer_blocks(TAMIL_ANSWER) is not None


# Clarify and failures


def test_clarify_with_listed_options_becomes_a_clarification():

    reply = (
        "Which synthetic service do you mean?\n\n- **New passport**\n"
        "- Renew a passport\n- Lost passport"
    )

    blocks = build_blocks(reply, intent=INTENT_CLARIFY)

    assert blocks == [
        {
            "type": "clarification",
            "question": "Which synthetic service do you mean?",
            "options": [
                {"label": "New passport"},
                {"label": "Renew a passport"},
                {"label": "Lost passport"},
            ],
        }
    ]
    assert answer_blocks(reply, intent=INTENT_CLARIFY) is not None


def test_clarify_without_two_to_six_options_has_no_block():

    assert (
        build_blocks("Could you say which service you mean?", intent=INTENT_CLARIFY)
        == []
    )
    assert build_blocks("Which one?\n- Only option", intent=INTENT_CLARIFY) == []
    many = "Which one?\n" + "\n".join(f"- Option {n}" for n in range(7))
    assert build_blocks(many, intent=INTENT_CLARIFY) == []
    assert build_blocks("- A\n- B", intent=INTENT_CLARIFY) == []


def test_chat_intent_is_parsed_like_an_answer():

    assert build_blocks("Hello! How can I help?", intent=INTENT_CHAT) == []


def test_failures_become_a_notice():

    insufficient = build_blocks(
        INSUFFICIENT_KNOWLEDGE_REPLY, failure=FAILURE_INSUFFICIENT_KNOWLEDGE
    )
    refused = build_blocks(
        "I can't assist with that request.", failure=FAILURE_SAFETY_RESTRICTION
    )
    advice = build_blocks(
        "Please enter a clear question.", failure=FAILURE_INVALID_QUESTION
    )

    assert insufficient == [
        {"type": "notice", "level": "important", "text": INSUFFICIENT_KNOWLEDGE_REPLY}
    ]
    assert refused[0]["level"] == "warning"
    assert advice[0]["level"] == "info"
    assert (
        answer_blocks(
            INSUFFICIENT_KNOWLEDGE_REPLY, failure=FAILURE_INSUFFICIENT_KNOWLEDGE
        )
        is not None
    )
