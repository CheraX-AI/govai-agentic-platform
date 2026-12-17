-- Adds review-only application drafts that the Application Agent saves through mcp-tool-service.
-- Field values are AES-256-GCM sealed by core-service; a draft is never submitted.
CREATE TABLE core.application_drafts (
    id uuid PRIMARY KEY,
    issuer text NOT NULL CHECK (length(issuer) BETWEEN 1 AND 255),
    subject text NOT NULL CHECK (length(subject) BETWEEN 1 AND 255),
    form_id text NOT NULL CHECK (form_id ~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}$'),
    form_version text NOT NULL CHECK (form_version ~ '^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$'),
    status text NOT NULL CHECK (status IN ('incomplete', 'ready_for_review', 'reviewed')),
    values_ciphertext bytea NOT NULL CHECK (octet_length(values_ciphertext) BETWEEN 30 AND 131072),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
-- One draft per citizen and form, so a retried turn updates it instead of adding another
CREATE UNIQUE INDEX application_drafts_owner_form ON core.application_drafts (issuer, subject, form_id);

-- The owner, form and created_at never change, and updated_at is set here
CREATE FUNCTION core.application_draft_update() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF ROW(NEW.id, NEW.issuer, NEW.subject, NEW.form_id, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.issuer, OLD.subject, OLD.form_id, OLD.created_at)
    THEN RAISE EXCEPTION 'application draft identity is immutable'; END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION core.application_draft_update() FROM PUBLIC;
CREATE TRIGGER application_draft_update BEFORE UPDATE ON core.application_drafts
    FOR EACH ROW EXECUTE FUNCTION core.application_draft_update();

REVOKE ALL ON core.application_drafts FROM PUBLIC;
GRANT SELECT, INSERT ON core.application_drafts TO govai_core_app;
GRANT UPDATE (form_version, status, values_ciphertext) ON core.application_drafts TO govai_core_app;
