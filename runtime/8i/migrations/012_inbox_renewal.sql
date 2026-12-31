-- The binding authority still provisions and revokes. It sets renew_for on a row
-- that should live on while its holder stays active; NULL keeps a fixed end date.
-- The runtime keeps SELECT only and gets EXECUTE on this function. An expired row
-- is never revived, so revoking through expires_at stays final.
BEGIN;
ALTER TABLE eighti.inbox_routes ADD COLUMN IF NOT EXISTS renew_for interval
  CHECK (renew_for BETWEEN interval '1 hour' AND interval '90 days');
ALTER TABLE eighti.inbox_grants ADD COLUMN IF NOT EXISTS renew_for interval
  CHECK (renew_for BETWEEN interval '1 hour' AND interval '90 days');
CREATE OR REPLACE FUNCTION eighti.renew_inbox(p_tenant text, p_subject text) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
 UPDATE eighti.inbox_routes SET expires_at=now()+renew_for
 WHERE tenant=p_tenant AND recipient=p_subject AND expires_at>now() AND expires_at<now()+renew_for/2;
 UPDATE eighti.inbox_grants SET expires_at=now()+renew_for
 WHERE tenant=p_tenant AND sender=p_subject AND expires_at>now() AND expires_at<now()+renew_for/2;
$$;
REVOKE ALL ON FUNCTION eighti.renew_inbox(text,text) FROM PUBLIC;
COMMIT;
