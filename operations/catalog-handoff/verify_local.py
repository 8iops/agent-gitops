"""Actual PostgreSQL ownership handoff, compatibility and denial regression."""
import json
import os
import subprocess
import time
import uuid
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
IMAGES = {'16':'public.ecr.aws/docker/library/postgres@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a',
          '18':'public.ecr.aws/docker/library/postgres@sha256:e3d24f6906d0760bf4da0dae872415391ededefad23fd471c47dc53b0ddf3c42'}
IMAGE = IMAGES[os.getenv('CATALOG_HANDOFF_PG_VERSION','18')]
name = 'catalog-owner-' + uuid.uuid4().hex[:10]

def sql(statement, *, ok=True):
    result = subprocess.run(['docker','exec','-i',name,'psql','-X','-h','127.0.0.1','-U','postgres','-v','ON_ERROR_STOP=1','-d','re8ch_billing','-Atq'], input=statement, text=True, capture_output=True, timeout=45)
    if ok and result.returncode:
        raise RuntimeError(result.stderr)
    if not ok:
        assert result.returncode != 0, 'expected authorization failure'
    return result.stdout.strip()

IMAGE = subprocess.check_output([sys.executable, ROOT / 'operations/ci_image.py', IMAGE], text=True).strip()
try:
    subprocess.run(['docker','run','--pull=never','-d','--name',name,'-e','POSTGRES_HOST_AUTH_METHOD=trust',IMAGE],check=True,capture_output=True, timeout=45)
    for _ in range(100):
        if subprocess.run(['docker','exec',name,'pg_isready','-h','127.0.0.1','-U','postgres'],capture_output=True, timeout=45).returncode == 0:
            break
        time.sleep(.1)
    else:
        raise RuntimeError('PostgreSQL not ready')
    subprocess.run(['docker','exec',name,'createdb','-h','127.0.0.1','-U','postgres','re8ch_billing'],check=True,capture_output=True, timeout=45)
    sql('CREATE ROLE re8ch_billing_owner; CREATE ROLE re8ch_billing_migrator; CREATE ROLE billing_commerce_runtime; GRANT re8ch_billing_owner TO re8ch_billing_migrator; GRANT billing_commerce_runtime TO re8ch_billing_migrator WITH ADMIN OPTION; ALTER DATABASE re8ch_billing OWNER TO re8ch_billing_owner;')
    sql((ROOT/'operations/migrations/fixtures/catalog-v2.sql').read_text())
    sql((ROOT/'operations/migrations/catalog-audience-v3/migration.sql').read_text())
    sql((ROOT/'operations/migrations/catalog-notifications-v1/migration.sql').read_text())
    # The mixed schema contains non-Catalog business objects; never transfer them.
    sql('SET ROLE re8ch_billing_migrator; CREATE TABLE bifurcate.billing_unrelated(id integer PRIMARY KEY); INSERT INTO bifurcate.billing_unrelated VALUES(7); RESET ROLE;')
    fixture=json.loads((ROOT/'operations/migrations/catalog-audience-v3/fixture.json').read_text())
    actor, reviewer, reg = [fixture[k] for k in ['REQUESTOR','REVIEWER','REGISTRATION']]
    sql(f"SELECT * FROM bifurcate_api.submit_mcp_server_revision('org_one','{actor}',{fixture['submission']});")
    sql(f"SELECT * FROM bifurcate_api.request_mcp_catalog_registration('{reg}','org_one','{fixture['SERVER']}','{fixture['REVISION']}','{actor}','owner-migration','{fixture['DIGEST']}','oauthcl_abcdefghijklmnop');")
    for before,after,who in [('requested','validated',actor),('validated','approved',reviewer),('approved','published',reviewer)]:
        sql(f"SELECT * FROM bifurcate_api.transition_mcp_catalog_registration('{reg}','{before}','{after}','{who}',null);")
    sql(f"SELECT * FROM bifurcate_api.activate_mcp_catalog_revision('{reg}','{reviewer}');")
    sql('CREATE ROLE supabase_admin CREATEROLE CREATEDB; GRANT re8ch_billing_migrator TO supabase_admin;')
    migration=(ROOT/'operations/catalog-handoff/migration.sql').read_text()
    # Abort the whole transaction and prove that neither data nor roles escape.
    sql('BEGIN; SET LOCAL ROLE supabase_admin;'+migration+'ROLLBACK;')
    assert sql("SELECT count(*) FROM pg_roles WHERE rolname='re8ch_catalog_owner'")=='0'
    # Pre-existing inherited access must not be turned into Catalog ownership.
    sql('CREATE ROLE re8ch_catalog_owner; CREATE ROLE re8ch_catalog_migrator; CREATE ROLE unexpected_catalog_member; GRANT re8ch_catalog_migrator TO unexpected_catalog_member;')
    sql('BEGIN; SET LOCAL ROLE supabase_admin;'+migration+'COMMIT;',ok=False)
    assert sql("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='bifurcate.mcp_servers'::regclass")=='re8ch_billing_migrator'
    sql('REVOKE re8ch_catalog_migrator FROM unexpected_catalog_member; DROP ROLE unexpected_catalog_member; DROP ROLE re8ch_catalog_migrator; DROP ROLE re8ch_catalog_owner;')
    sql('CREATE ROLE re8ch_catalog_owner; CREATE ROLE re8ch_catalog_migrator; ALTER TABLE bifurcate.billing_unrelated OWNER TO re8ch_catalog_owner;')
    sql('BEGIN; SET LOCAL ROLE supabase_admin;'+migration+'COMMIT;',ok=False)
    assert sql("SELECT count(*) FROM pg_auth_members WHERE roleid='re8ch_catalog_owner'::regrole AND member='re8ch_catalog_migrator'::regrole")=='0'
    sql('ALTER TABLE bifurcate.billing_unrelated OWNER TO re8ch_billing_migrator; DROP ROLE re8ch_catalog_migrator; DROP ROLE re8ch_catalog_owner;')
    # An overload cannot hide a missing exact reviewed signature.
    sql('ALTER FUNCTION bifurcate_api.ack_mcp_catalog_projection_event(bigint) RENAME TO saved_ack_mcp_catalog_projection_event; SET ROLE re8ch_billing_migrator; CREATE FUNCTION bifurcate_api.ack_mcp_catalog_projection_event(text) RETURNS text LANGUAGE sql AS $$ SELECT $1 $$;')
    sql('BEGIN; SET LOCAL ROLE supabase_admin;'+migration+'COMMIT;',ok=False)
    sql('DROP FUNCTION bifurcate_api.ack_mcp_catalog_projection_event(text); ALTER FUNCTION bifurcate_api.saved_ack_mcp_catalog_projection_event(bigint) RENAME TO ack_mcp_catalog_projection_event;')
    for _ in range(2):
        sql('BEGIN; SET LOCAL ROLE supabase_admin;'+migration+'COMMIT;')
    assert sql("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='bifurcate.mcp_servers'::regclass")=='re8ch_catalog_owner'
    assert sql("SELECT count(*) FROM pg_auth_members WHERE member='supabase_admin'::regrole AND roleid='re8ch_catalog_owner'::regrole AND (inherit_option OR set_option)")=='0'
    assert sql("SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid='bifurcate.billing_unrelated'::regclass")=='re8ch_billing_migrator'
    assert sql('SET ROLE billing_commerce_runtime; SELECT count(*) FROM bifurcate.active_mcp_catalog WHERE audience_org_ref=\'org_one\';')=='1'
    assert sql('SET ROLE billing_commerce_runtime; SELECT count(*) FROM bifurcate.active_mcp_catalog WHERE audience_org_ref=\'org_other\';')=='0'
    sql('SET ROLE re8ch_catalog_migrator; CREATE TABLE bifurcate.forbidden_new(id integer);',ok=False)
    sql('SET ROLE re8ch_catalog_migrator; SELECT count(*) FROM bifurcate.mcp_servers;')
    sql('SET ROLE re8ch_catalog_migrator; SELECT * FROM bifurcate.billing_unrelated;',ok=False)
    sql('SET ROLE re8ch_billing_migrator; ALTER TABLE bifurcate.mcp_servers ADD COLUMN forbidden integer;',ok=False)
    sql('SET ROLE billing_commerce_runtime; SELECT * FROM bifurcate.mcp_revision_audiences;',ok=False)
    sql(f"SET ROLE billing_commerce_runtime; SELECT * FROM bifurcate_api.transition_mcp_catalog_registration('{reg}','published','revoked','{reviewer}','local migration regression');")
    assert sql('SET ROLE billing_commerce_runtime; SELECT count(*) FROM bifurcate.active_mcp_catalog;')=='0'
    print('PASS: transactional rollback; repeat handoff; owner separation; existing publication; runtime RPC/revocation; cross-org/base-table denial; unrelated billing isolation')
finally:
    subprocess.run(['docker','rm','-f',name],capture_output=True, timeout=15, check=True)
