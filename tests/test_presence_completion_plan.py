import importlib.util
from pathlib import Path
ROOT=Path(__file__).parents[1]
def test_completion_is_a_separate_eight_table_plan_with_exact_legacy_custody():
 path=ROOT/'operations/customers/re8ch/generate-presence-completion.py';spec=importlib.util.spec_from_file_location('presence_completion',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 sql=m.render();assert sql==(path.parent/'8i-presence-completion.sql').read_text()
 assert "'catalog_revisions','catalog_heads','catalog_audiences'" in sql
 assert 'presence already complete or partial' in sql
 assert 'schema ACL or role custody changed' in sql and 'product rows changed' in sql
 assert 'REVOKE ALL ON SCHEMA eighti FROM PUBLIC' not in sql
 assert 'CREATE TABLE IF NOT EXISTS eighti.catalog_' not in sql
 assert sql.index('END $guard$;')<sql.index('GRANT SELECT,INSERT ON _eighti_completion_rows')
 assert sql.index('INSERT INTO _eighti_completion_after')<sql.index('RESET ROLE;')
 assert 'GRANTED BY CURRENT_USER RESTRICT' in sql
