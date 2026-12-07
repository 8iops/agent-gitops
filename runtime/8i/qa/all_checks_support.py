from functools import wraps
from schemathesis.generation.meta import CoveragePhaseData,CoverageScenario,CaseMetadata,GenerationInfo,PhaseInfo,ComponentInfo
from schemathesis.core.parameters import ParameterLocation
from schemathesis.generation.modes import GenerationMode
from schemathesis.specs.openapi.checks import is_unexpected_http_status_case

def coverage_meta(scenario,header=False):
 return CaseMetadata(generation=GenerationInfo(time=0,mode=GenerationMode.NEGATIVE),components={ParameterLocation.HEADER:ComponentInfo(mode=GenerationMode.NEGATIVE)} if header else {},phase=PhaseInfo.coverage(scenario,'actual deterministic HTTP coverage probe',parameter='Authorization' if header else None,parameter_location=ParameterLocation.HEADER if header else None))
def instrument(checks,report):
 stats={c.__name__:{'invocations':0,'applicable':0,'passedApplicable':0,'failed':0,'notApplicable':{}} for c in checks};report['checkApplicability']=stats
 def applicability(name,ctx,response,case):
  unexpected=is_unexpected_http_status_case(case)
  if name in ('status_code_conformance','content_type_conformance','response_headers_conformance','response_schema_conformance') and unexpected:return False,'request-shape probe; library intentionally skips operation response conformance'
  mode=case.meta.generation.mode if case.meta else None
  data=case.meta.phase.data if case.meta else None
  if name=='negative_data_rejection':return (mode==GenerationMode.NEGATIVE and not unexpected),'requires generated negative metadata, outside method probes'
  if name=='positive_data_acceptance':return mode==GenerationMode.POSITIVE,'requires generated positive metadata'
  if name=='missing_required_header':return (isinstance(data,CoveragePhaseData) and data.scenario==CoverageScenario.MISSING_PARAMETER and data.parameter_location==ParameterLocation.HEADER),'requires missing-header coverage scenario'
  if name=='unsupported_method':return (isinstance(data,CoveragePhaseData) and data.scenario==CoverageScenario.UNSPECIFIED_HTTP_METHOD and case.method!='OPTIONS'),'requires non-OPTIONS unsupported-method coverage scenario'
  if name=='allow_header_conformance':return (case.method=='OPTIONS' and bool(response.headers.get('allow'))),'requires OPTIONS with Allow header'
  if name in ('use_after_free','ensure_resource_availability'):return False,'no Schemathesis recorder/parent resource graph; explicit create/read/end/revoke flows checked separately'
  if name=='object_level_authorization':return False,'no escalating peer-provider/resource-pool context; actual owner/viewer/foreign isolation tested deterministically'
  if name=='ignored_auth' and ctx.auth_enforced_operations is not None and case.operation.label in ctx.auth_enforced_operations:return False,'library already confirmed this operation auth with actual missing/invalid probes'
  if name=='ignored_auth':return (not unexpected and 200<=response.status_code<300 and not (case.meta and case.meta.is_negative_at(ParameterLocation.PATH))),'requires successful protected response on a served path; explicit missing/invalid auth probes supplement'
  return True,''
 wrappers=[]
 for original in checks:
  def make(original):
   @wraps(original)
   def wrapped(ctx,response,case):
    entry=stats[original.__name__];entry['invocations']+=1;applies,reason=applicability(original.__name__,ctx,response,case)
    if applies:entry['applicable']+=1
    else:entry['notApplicable'][reason]=entry['notApplicable'].get(reason,0)+1
    try:result=original(ctx,response,case)
    except BaseException:entry['failed']+=1;raise
    if applies:entry['passedApplicable']+=1
    return result
   return wrapped
  wrappers.append(make(original))
 return wrappers
