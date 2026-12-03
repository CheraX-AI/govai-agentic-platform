-- Resolve recipients at send time and distinguish lookup failures from SMTP errors.
ALTER TABLE public.notification_deliveries
    DROP CONSTRAINT notification_deliveries_last_error_code_check;
ALTER TABLE public.notification_deliveries
    ADD CONSTRAINT notification_deliveries_last_error_code_check CHECK (last_error_code IN (
        'invalid_message', 'smtp_4xx', 'connection_failed', 'greeting_failed',
        'sender_rejected', 'recipient_rejected', 'data_rejected', 'timeout',
        'smtp_5xx', 'authentication_failed', 'tls_failed', 'tls_required',
        'canceled', 'submission_unknown', 'attempt_interrupted', 'email_disabled',
        'recipient_unavailable', 'recipient_ineligible', 'template_unavailable'
    ));
GRANT SELECT ON public.notification_schema_migrations TO govai_notifications_app;
