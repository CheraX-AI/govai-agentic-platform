CREATE TABLE public.processed_events (
    event_id uuid PRIMARY KEY,
    event_type text NOT NULL,
    event_version integer NOT NULL CHECK (event_version = 1),
    event_fingerprint bytea NOT NULL CHECK (octet_length(event_fingerprint) = 32),
    processed_at timestamptz NOT NULL DEFAULT now(),
    processing_status text NOT NULL DEFAULT 'processed'
        CHECK (processing_status = 'processed'),
    CONSTRAINT processed_event_type CHECK (event_type IN (
        'citizen.login.succeeded', 'citizen.password.changed', 'citizen.email.verified'
    )),
    UNIQUE (event_id, event_type)
);

CREATE TABLE public.notifications (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_issuer text NOT NULL CHECK (length(owner_issuer) BETWEEN 1 AND 2048),
    owner_subject text NOT NULL CHECK (owner_subject ~ '^[A-Za-z0-9_-]{1,128}$'),
    event_id uuid NOT NULL UNIQUE,
    event_type text NOT NULL,
    priority text NOT NULL,
    locale text NOT NULL DEFAULT 'en' CHECK (locale = 'en'),
    title text NOT NULL CHECK (octet_length(title) <= 256 AND btrim(title) <> ''),
    message_body text NOT NULL CHECK (
        octet_length(message_body) <= 8192 AND btrim(message_body) <> ''
    ),
    action_route text CHECK (action_route = '/notifications/settings'),
    in_app_visible boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (event_id, event_type)
        REFERENCES public.processed_events (event_id, event_type),
    CHECK (
        (event_type IN ('citizen.login.succeeded', 'citizen.password.changed')
            AND priority = 'high' AND in_app_visible)
        OR (event_type = 'citizen.email.verified' AND priority = 'normal')
    ),
    CHECK (read_at IS NULL OR (in_app_visible AND read_at >= created_at)),
    CHECK (updated_at >= created_at)
);

CREATE INDEX notifications_owner_page_idx ON public.notifications
    (owner_issuer, owner_subject, created_at DESC, id DESC) WHERE in_app_visible;
CREATE INDEX notifications_owner_unread_idx ON public.notifications
    (owner_issuer, owner_subject) WHERE in_app_visible AND read_at IS NULL;
CREATE INDEX notifications_created_at_idx ON public.notifications (created_at);

CREATE TABLE public.notification_preferences (
    owner_issuer text NOT NULL CHECK (length(owner_issuer) BETWEEN 1 AND 2048),
    owner_subject text NOT NULL CHECK (owner_subject ~ '^[A-Za-z0-9_-]{1,128}$'),
    in_app_enabled boolean NOT NULL DEFAULT true,
    email_enabled boolean NOT NULL DEFAULT false,
    preferred_locale text NOT NULL DEFAULT 'en' CHECK (preferred_locale = 'en'),
    -- Overrides can opt out of a channel for one known event. Global opt-outs take precedence.
    event_preferences jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (
        jsonb_typeof(event_preferences) = 'object'
        AND (event_preferences - ARRAY[
            'citizen.login.succeeded', 'citizen.password.changed', 'citizen.email.verified'
        ]) = '{}'::jsonb
        AND NOT jsonb_path_exists(event_preferences, '$.* ? (@.type() != "object")')
        AND NOT jsonb_path_exists(event_preferences, '$.*.* ? (@.type() != "boolean")')
        AND NOT jsonb_path_exists(
            event_preferences, '$.*.keyvalue() ? (@.key != "in_app_enabled" && @.key != "email_enabled")'
        )
    ),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now() CHECK (updated_at >= created_at),
    PRIMARY KEY (owner_issuer, owner_subject)
);

CREATE TABLE public.notification_deliveries (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    notification_id uuid NOT NULL REFERENCES public.notifications (id) ON DELETE CASCADE,
    channel text NOT NULL DEFAULT 'email' CHECK (channel = 'email'),
    status text NOT NULL DEFAULT 'pending' CHECK (
        status IN ('pending', 'submitted', 'failed', 'unknown')
    ),
    attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count BETWEEN 0 AND 3),
    next_attempt_at timestamptz DEFAULT now(),
    submitted_at timestamptz,
    last_error_code text CHECK (last_error_code IN (
        'invalid_message', 'smtp_4xx', 'connection_failed', 'greeting_failed',
        'sender_rejected', 'recipient_rejected', 'data_rejected', 'timeout',
        'smtp_5xx', 'authentication_failed', 'tls_failed', 'tls_required',
        'canceled', 'submission_unknown', 'attempt_interrupted', 'email_disabled'
    )),
    attempt_token uuid,
    lease_expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now() CHECK (updated_at >= created_at),
    UNIQUE (notification_id, channel),
    CHECK ((attempt_token IS NULL) = (lease_expires_at IS NULL)),
    CHECK (
        (status = 'pending'
            AND ((next_attempt_at IS NOT NULL AND attempt_token IS NULL AND attempt_count < 3)
                OR (next_attempt_at IS NULL AND attempt_token IS NOT NULL AND attempt_count > 0)))
        OR (status <> 'pending' AND next_attempt_at IS NULL AND attempt_token IS NULL)
    ),
    CHECK ((status = 'submitted') = (submitted_at IS NOT NULL)),
    CHECK (status <> 'submitted' OR (attempt_count > 0 AND last_error_code IS NULL)),
    CHECK (status NOT IN ('failed', 'unknown') OR last_error_code IS NOT NULL)
);

CREATE INDEX notification_deliveries_due_idx ON public.notification_deliveries (next_attempt_at, id)
    WHERE status = 'pending' AND next_attempt_at IS NOT NULL;
CREATE INDEX notification_deliveries_expired_idx ON public.notification_deliveries (lease_expires_at)
    WHERE status = 'pending' AND lease_expires_at IS NOT NULL;

GRANT SELECT, INSERT ON public.processed_events TO govai_notifications_app;
GRANT SELECT, INSERT, UPDATE (read_at, updated_at)
    ON public.notifications TO govai_notifications_app;
GRANT SELECT, INSERT (owner_issuer, owner_subject, email_enabled, in_app_enabled),
    UPDATE (email_enabled, in_app_enabled, updated_at)
    ON public.notification_preferences TO govai_notifications_app;
GRANT SELECT, INSERT (notification_id), UPDATE (
    status, attempt_count, next_attempt_at, submitted_at,
    last_error_code, attempt_token, lease_expires_at, updated_at
) ON public.notification_deliveries TO govai_notifications_app;
