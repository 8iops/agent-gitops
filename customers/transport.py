"""Create private OIDC kube transport; configuration values must not be printed."""
import base64,json,os
from pathlib import Path
from urllib.parse import urlsplit

def configure():
    endpoint=os.environ['CUSTOMER_KUBE_API_SERVER'];u=urlsplit(endpoint)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ('','/'):raise ValueError('HTTPS API origin required')
    binding=json.loads(os.environ['CUSTOMER_REPORT_BINDING'])
    root=Path(os.environ['RUNNER_TEMP']);ca=root/'customer-report-ca.pem';private=root/'customer-report-binding.json';config=root/'customer-report.kubeconfig'
    value={'apiVersion':'v1','kind':'Config','clusters':[{'name':'customer','cluster':{'server':endpoint,'certificate-authority-data':base64.b64encode(os.environ['CUSTOMER_API_CA_PEM'].encode()).decode()}}],'users':[{'name':'reporter','user':{'token':os.environ['CUSTOMER_REPORT_TOKEN']}}],'contexts':[{'name':'reporter','context':{'cluster':'customer','user':'reporter','namespace':binding['namespace']}}],'current-context':'reporter'}
    for path,data in [(ca,os.environ['CUSTOMER_API_CA_PEM']),(private,json.dumps(binding)),(config,json.dumps(value))]:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as handle:handle.write(data)
    with open(os.environ['GITHUB_ENV'],'a') as f:
        for key,path in [('KUBECONFIG',config),('CUSTOMER_API_CA_FILE',ca),('CUSTOMER_REPORT_BINDING_FILE',private)]:f.write(key+'='+str(path)+'\n')
if __name__=='__main__':
    try:configure()
    except Exception:raise SystemExit('private report transport unavailable') from None
