-- Adds document extraction: uploaded NIC / birth certificate images, their extracted candidate
-- fields, and the citizen's confirmed application profile. Every personal value is AES-256-GCM
-- sealed by core-service (the key is in its config, never in the database).
CREATE TABLE core.document_extractions (
    id uuid PRIMARY KEY,
    issuer text NOT NULL CHECK (length(issuer) BETWEEN 1 AND 255),
    subject text NOT NULL CHECK (length(subject) BETWEEN 1 AND 255),
    document_type text NOT NULL CHECK (document_type IN ('nic', 'birth_certificate')),
    consent_version text NOT NULL CHECK (consent_version ~ '^[a-z0-9][a-z0-9._-]{0,39}$'),
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'processing', 'completed', 'failed', 'confirmed', 'discarded')),
    attempts smallint NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 10),
    next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    claimed_at timestamptz,
    failure_code text CHECK (failure_code ~ '^[a-z][a-z0-9_]{0,63}$'),
    extracted_ciphertext bytea CHECK (octet_length(extracted_ciphertext) BETWEEN 30 AND 65536),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL,
    CHECK ((status = 'processing') = (claimed_at IS NOT NULL)),
    CHECK ((status = 'failed') = (failure_code IS NOT NULL)),
    CHECK ((status = 'completed') = (extracted_ciphertext IS NOT NULL))
);
CREATE INDEX document_extractions_owner ON core.document_extractions (issuer, subject, created_at DESC);
CREATE INDEX document_extractions_due ON core.document_extractions (next_attempt_at) WHERE status = 'pending';
CREATE INDEX document_extractions_claimed ON core.document_extractions (claimed_at) WHERE status = 'processing';
-- One open extraction per citizen and document type
CREATE UNIQUE INDEX document_extractions_open ON core.document_extractions (issuer, subject, document_type)
    WHERE status IN ('pending', 'processing', 'completed');

CREATE TABLE core.document_images (
    extraction_id uuid NOT NULL REFERENCES core.document_extractions (id) ON DELETE CASCADE,
    side text NOT NULL CHECK (side IN ('front', 'back')),
    image_ciphertext bytea NOT NULL CHECK (octet_length(image_ciphertext) BETWEEN 30 AND 6291456),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (extraction_id, side)
);

CREATE TABLE core.citizen_personal_details (
    issuer text NOT NULL CHECK (length(issuer) BETWEEN 1 AND 255),
    subject text NOT NULL CHECK (length(subject) BETWEEN 1 AND 255),
    details_ciphertext bytea NOT NULL CHECK (octet_length(details_ciphertext) BETWEEN 30 AND 65536),
    revision bigint NOT NULL DEFAULT 1 CHECK (revision >= 1),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (issuer, subject)
);

-- Allowed status changes; everything else is refused, and updated_at is set here
CREATE FUNCTION core.document_extraction_status() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF ROW(NEW.id, NEW.issuer, NEW.subject, NEW.document_type, NEW.consent_version, NEW.created_at, NEW.expires_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.issuer, OLD.subject, OLD.document_type, OLD.consent_version, OLD.created_at, OLD.expires_at)
    THEN RAISE EXCEPTION 'document extraction identity is immutable'; END IF;
    IF NEW.status <> OLD.status AND NOT (
           (OLD.status = 'pending'    AND NEW.status IN ('processing', 'discarded'))
        OR (OLD.status = 'processing' AND NEW.status IN ('pending', 'completed', 'failed', 'discarded'))
        OR (OLD.status = 'completed'  AND NEW.status IN ('confirmed', 'discarded'))
        OR (OLD.status = 'failed'     AND NEW.status = 'discarded'))
    THEN RAISE EXCEPTION 'document extraction status change not allowed'; END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION core.document_extraction_status() FROM PUBLIC;
CREATE TRIGGER document_extraction_status BEFORE UPDATE ON core.document_extractions
    FOR EACH ROW EXECUTE FUNCTION core.document_extraction_status();

-- Revision moves by one; the owner and created_at never change
CREATE FUNCTION core.citizen_personal_details_revision() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF ROW(NEW.issuer, NEW.subject, NEW.created_at) IS DISTINCT FROM ROW(OLD.issuer, OLD.subject, OLD.created_at)
       OR NEW.revision <> OLD.revision + 1
    THEN RAISE EXCEPTION 'invalid citizen personal details revision' USING ERRCODE = '23514'; END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION core.citizen_personal_details_revision() FROM PUBLIC;
CREATE TRIGGER citizen_personal_details_revision BEFORE UPDATE ON core.citizen_personal_details
    FOR EACH ROW EXECUTE FUNCTION core.citizen_personal_details_revision();

REVOKE ALL ON core.document_extractions, core.document_images, core.citizen_personal_details FROM PUBLIC;
GRANT SELECT, INSERT ON core.document_extractions TO govai_core_app;
GRANT UPDATE (status, attempts, next_attempt_at, claimed_at, failure_code, extracted_ciphertext)
    ON core.document_extractions TO govai_core_app;
GRANT SELECT, INSERT, DELETE ON core.document_images TO govai_core_app;
GRANT SELECT, INSERT ON core.citizen_personal_details TO govai_core_app;
GRANT UPDATE (details_ciphertext, revision) ON core.citizen_personal_details TO govai_core_app;
