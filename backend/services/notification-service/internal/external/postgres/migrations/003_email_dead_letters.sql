-- Terminal failures remain durable until a mandatory broker publish is confirmed.
CREATE TABLE public.notification_dead_letters (
    delivery_id uuid PRIMARY KEY REFERENCES public.notification_deliveries (id),
    lease_token uuid,
    lease_expires_at timestamptz,
    published_at timestamptz,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((lease_token IS NULL) = (lease_expires_at IS NULL)),
    CHECK (published_at IS NULL OR lease_token IS NULL)
);
CREATE INDEX notification_dead_letters_due_idx
    ON public.notification_dead_letters (next_attempt_at, delivery_id)
    WHERE published_at IS NULL;

-- Adopt failures recorded before this dispatcher was installed; opt-outs are not errors.
INSERT INTO public.notification_dead_letters (delivery_id)
    SELECT id FROM public.notification_deliveries
    WHERE status = 'failed' AND last_error_code <> 'email_disabled';
GRANT SELECT, INSERT (delivery_id), UPDATE (
    lease_token, lease_expires_at, published_at, next_attempt_at
) ON public.notification_dead_letters TO govai_notifications_app;
