-- Adds the 'stored' extraction status: a Wallet document is kept until the citizen starts its extraction.
ALTER TABLE core.document_extractions DROP CONSTRAINT document_extractions_status_check;
ALTER TABLE core.document_extractions ADD CONSTRAINT document_extractions_status_check
    CHECK (status IN ('stored', 'pending', 'processing', 'completed', 'failed', 'confirmed', 'discarded'));

-- A stored document is also the one open extraction of its type
DROP INDEX core.document_extractions_open;
CREATE UNIQUE INDEX document_extractions_open ON core.document_extractions (issuer, subject, document_type)
    WHERE status IN ('stored', 'pending', 'processing', 'completed');

-- Only Execute (stored -> pending) may move expires_at, and only later
-- Allowed status changes; a stored document may only start extraction or be discarded
CREATE OR REPLACE FUNCTION core.document_extraction_status() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF ROW(NEW.id, NEW.issuer, NEW.subject, NEW.document_type, NEW.consent_version, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.issuer, OLD.subject, OLD.document_type, OLD.consent_version, OLD.created_at)
       OR (NEW.expires_at IS DISTINCT FROM OLD.expires_at
           AND NOT (OLD.status = 'stored' AND NEW.status = 'pending' AND NEW.expires_at > OLD.expires_at))
    THEN RAISE EXCEPTION 'document extraction identity is immutable'; END IF;
    IF NEW.status <> OLD.status AND NOT (
           (OLD.status = 'stored'     AND NEW.status IN ('pending', 'discarded'))
        OR (OLD.status = 'pending'    AND NEW.status IN ('processing', 'discarded'))
        OR (OLD.status = 'processing' AND NEW.status IN ('pending', 'completed', 'failed', 'discarded'))
        OR (OLD.status = 'completed'  AND NEW.status IN ('confirmed', 'discarded'))
        OR (OLD.status = 'failed'     AND NEW.status = 'discarded'))
    THEN RAISE EXCEPTION 'document extraction status change not allowed'; END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION core.document_extraction_status() FROM PUBLIC;
GRANT UPDATE (expires_at) ON core.document_extractions TO govai_core_app;
