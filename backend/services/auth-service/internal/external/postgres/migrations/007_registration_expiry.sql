-- New registrations only. Existing accounts are deliberately not enrolled.
CREATE TABLE auth.registration_expirations (
  operation_id text PRIMARY KEY,
  issuer text NOT NULL,
  idempotency_key uuid NOT NULL,
  deadline timestamptz NOT NULL,
  stage text NOT NULL DEFAULT 'pending' CHECK (stage IN ('pending','quarantined','deleting','verified','expired')),
  quarantined_at timestamptz,
  checked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (issuer,idempotency_key)
);
CREATE INDEX registration_expirations_due ON auth.registration_expirations (issuer,checked_at)
  WHERE stage IN ('pending','quarantined','deleting');

CREATE FUNCTION auth.enroll_registration_expiry() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog,auth AS $$
BEGIN
  IF TG_OP='INSERT' THEN
    INSERT INTO auth.registration_expirations(operation_id,issuer,idempotency_key,deadline)
    VALUES(NEW.operation_id,NEW.issuer,NEW.idempotency_key,NEW.created_at + interval '15 minutes');
  ELSE
    -- Start the full window when the first email request has been accepted.
    UPDATE auth.registration_expirations SET deadline=clock_timestamp()+interval '15 minutes',
      checked_at=clock_timestamp() WHERE operation_id=NEW.operation_id AND stage='pending';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER registration_expiry_enroll AFTER INSERT ON auth.registration_operations
  FOR EACH ROW EXECUTE FUNCTION auth.enroll_registration_expiry();
CREATE TRIGGER registration_expiry_deadline AFTER UPDATE ON auth.registration_operations
  FOR EACH ROW WHEN (OLD.phase<>'completed' AND NEW.phase='completed' AND NEW.email_state='request_accepted')
  EXECUTE FUNCTION auth.enroll_registration_expiry();

-- Retain a password/NIC-free tombstone so replaying an expired idempotency key
-- cannot recreate the account. A new registration must use a fresh key.
CREATE FUNCTION auth.reject_expired_registration_key() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog,auth AS $$
BEGIN
  IF EXISTS (SELECT 1 FROM auth.registration_expirations e
             WHERE e.issuer=NEW.issuer AND e.idempotency_key=NEW.idempotency_key AND e.stage='expired')
  THEN RAISE EXCEPTION 'expired registration key' USING ERRCODE='23514'; END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER registration_expiry_replay BEFORE INSERT ON auth.registration_operations
  FOR EACH ROW EXECUTE FUNCTION auth.reject_expired_registration_key();

CREATE FUNCTION auth.registration_expiry_checkpoint(op text,rev bigint,who text,next_stage text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog,auth AS $$
DECLARE changed integer;
BEGIN
  IF next_stage NOT IN ('touch','quarantined','deleting','verified') THEN RETURN false; END IF;
  PERFORM 1 FROM auth.registration_operations r
    WHERE r.operation_id=op AND r.revision=rev AND r.subject=who
      AND r.phase='completed' AND r.email_state='request_accepted' FOR UPDATE;
  IF NOT FOUND THEN RETURN false; END IF;
  IF next_stage='touch' THEN
    UPDATE auth.registration_expirations SET checked_at=clock_timestamp()
      WHERE operation_id=op AND stage IN ('pending','quarantined','deleting') AND deadline<=clock_timestamp();
    GET DIAGNOSTICS changed=ROW_COUNT;
    RETURN changed=1;
  END IF;
  UPDATE auth.registration_expirations SET stage=next_stage,checked_at=clock_timestamp(),
    quarantined_at=CASE WHEN next_stage='quarantined' THEN clock_timestamp() ELSE quarantined_at END
    WHERE operation_id=op AND deadline<=clock_timestamp()
      AND ((stage='pending' AND next_stage IN ('quarantined','verified'))
        OR (stage='quarantined' AND next_stage IN ('deleting','verified'))
        OR (stage='deleting' AND next_stage IN ('deleting','verified')))
      AND (next_stage<>'deleting' OR quarantined_at IS NOT NULL);
  GET DIAGNOSTICS changed=ROW_COUNT;
  RETURN changed=1;
END $$;

CREATE FUNCTION auth.remove_expired_registration(op text,rev bigint,who text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog,auth AS $$
BEGIN
  PERFORM 1 FROM auth.registration_operations r JOIN auth.registration_expirations e USING(operation_id)
    WHERE r.operation_id=op AND r.revision=rev AND r.subject=who
      AND r.phase='completed' AND r.email_state='request_accepted'
      AND e.stage='deleting' AND e.deadline<=clock_timestamp()
      AND e.quarantined_at IS NOT NULL FOR UPDATE OF r,e;
  IF NOT FOUND THEN RETURN false; END IF;
  DELETE FROM auth.citizen_profiles WHERE operation_id=op AND subject=who;
  DELETE FROM auth.registration_operations WHERE operation_id=op AND revision=rev AND subject=who;
  UPDATE auth.registration_expirations SET stage='expired',checked_at=clock_timestamp() WHERE operation_id=op;
  RETURN true;
END $$;

REVOKE ALL ON auth.registration_expirations FROM PUBLIC;
REVOKE ALL ON FUNCTION auth.enroll_registration_expiry(),auth.reject_expired_registration_key(),
  auth.registration_expiry_checkpoint(text,bigint,text,text),auth.remove_expired_registration(text,bigint,text) FROM PUBLIC;
GRANT SELECT ON auth.registration_expirations TO govai_auth_app;
GRANT EXECUTE ON FUNCTION auth.registration_expiry_checkpoint(text,bigint,text,text),
  auth.remove_expired_registration(text,bigint,text) TO govai_auth_app;
