"""Build the ApplicationFlow states and draft cards the Application Agent returns."""

from app.agents.application_agent.schemas import ApplicationFlow, CardField, DraftCard

MAX_CARD_FIELDS = 20


# Public functions

def new_flow(form, draft_id, fields, flow):

    # The fields stage keeps the citizen's consent and choice
    names = []
    for field in fields:
        names.append(field.name)

    new = ApplicationFlow(
        form_id=form.form_id,
        form_version=form.version,
        draft_id=draft_id,
        stage="fields",
        consent=flow.consent,
        manual=flow.manual,
        pending_fields=names,
    )

    return new


def stage_flow(form, flow, stage):

    # A waiting stage has no pending fields; the current form version and the draft are kept
    new = ApplicationFlow(
        form_id=form.form_id,
        form_version=form.version,
        draft_id=flow.draft_id,
        stage=stage,
        consent=flow.consent,
        manual=flow.manual,
    )

    return new


def review_flow(form, draft_id, flow):

    # The review stage keeps the consent and choice, and waits for no field
    new = ApplicationFlow(
        form_id=form.form_id,
        form_version=form.version,
        draft_id=draft_id,
        stage="review",
        consent=flow.consent,
        manual=flow.manual,
    )

    return new


def draft_card_of(form, draft_id):

    # No card without a saved draft and its form
    if form is None or not draft_id:
        return None

    fields = []
    for field in form.fields[:MAX_CARD_FIELDS]:
        fields.append(CardField(name=field.name, label=field.label))

    card = DraftCard(draft_id=draft_id, title=form.title, fields=fields)

    return card


def changed_flow(flow, **changes):

    # Validate again, so a change can never break the stage rules
    data = flow.model_dump()
    data.update(changes)
    new = ApplicationFlow.model_validate(data)

    return new


def labels_of(fields):

    labels = []
    for field in fields:
        labels.append(field.label)

    return labels
