"""Generic complete V20 prompt budget probe, private prompts, tokenizer-only.

prepare: pure compiler, zero model/tokenizer/HTTP/Run/DB/business actions.
run: one explicitly selected stage, exactly one locked llama-tokenize invocation.
Never writes prompt text, token IDs, model output, or exception text to metrics.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import sys
import tempfile
from copy import deepcopy
from pathlib import Path

ROOT=Path('/Users/mahansen/Work/ai-platform/ai-capability-platform')
sys.path[:0]=[str(ROOT/'services/runtime/tests'),str(ROOT/'services/console-api/tests')]+[
    str(p) for family in ['services','packages','harness-adapters','mcp-servers'] for p in (ROOT/family).glob('*/src')]
from runtime.execution import builder_tool_decision_v20 as decision
from runtime.execution import builder_model14_resource_v20 as resource
from runtime.rag import generative_model as engine

PUBLIC=ROOT/'docs/evidence/builder-next-mainline-20261109'
SOURCES=[
    'services/runtime/src/runtime/execution/builder_tool_decision_v20.py',
    'services/runtime/src/runtime/execution/builder_model14_resource_v20.py',
    'services/runtime/src/runtime/execution/builder_resource_diagnostics_v20.py',
    'services/console-api/src/console_api/builder_rag_discovery_v3.py',
    'services/console-api/tests/test_builder_rag_discovery_v2.py',
    'services/console-api/tests/test_builder_rag_discovery_v3.py',
    'docs/models/builder-planner-qwen14b-v20.json',
]


def sha(data):return hashlib.sha256(data).hexdigest()


def fullwrite(path,data,mode=0o600):
    path.write_bytes(data);path.chmod(mode)
    if path.read_bytes()!=data:raise RuntimeError('Diagnostic artifact readback failed')


def private_directory(path):
    if not path.is_absolute() or path.is_symlink() or any(x.is_symlink() for x in path.parents):raise ValueError('Unsafe prompt directory')
    info=path.stat()
    if info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:raise ValueError('Prompt directory must be owner-only')


def prepare(args):
    from console_api.builder_rag_discovery_v3 import wrap_observation
    def load(path, expected=None):
        data=path.read_bytes()
        if expected is not None and sha(data)!=expected:raise ValueError('Input hash mismatch')
        return json.loads(data)
    manifest=load(args.manifest)
    if manifest['case_id']!='P0-NL02':raise ValueError('Wrong case')
    original=load(ROOT/manifest['input_path'],manifest['input_sha256'])
    oracle=load(ROOT/manifest['groundtruth_path'],manifest['groundtruth_sha256'])
    authority=load(args.authority,args.authority_sha256)
    sourcefile=load(args.sources,args.sources_sha256)
    deployment=load(args.deployment,args.deployment_sha256)
    fixture_hash=sha(args.fixture.read_bytes())
    if authority['fixture_sha256']!=fixture_hash or sourcefile['fixture_info_sha256']!=fixture_hash:raise ValueError('Fixture mismatch')
    if authority['input_sha256']!=manifest['input_sha256'] or authority['source_file_sha256']!=args.sources_sha256:raise ValueError('Authority mismatch')
    if (authority['tenant_id'],authority['user_id'])!=('default','alice'):raise ValueError('Actor mismatch')
    if deployment['planning_policy']!=decision.POLICY or deployment['managed_version']!='managed-builder-v12':raise ValueError('Deployment policy mismatch')
    if deployment['planner_manifest_digest']!=resource.manifest()['manifest_digest'] or deployment['planner_resource_contract_digest']!=resource.resource_contract_digest():raise ValueError('Resource mismatch')
    source=authority['source']
    if decision.canonical(source)!=decision.canonical(sourcefile['sources'][0]):raise ValueError('Source mismatch')
    if (source.get('content',source.get('text')))!=original['source']['text']:raise ValueError('Source text mismatch')
    neural=authority['profile'];keyword=authority['keyword_profile']
    if neural['profile_id']!='local-neural-generation-14b-json-v4' or keyword['profile_id']!='local-synthetic-keyword-v1':raise ValueError('Actual profiles required')
    for profile in [keyword,neural]:
        for key in ['document_id','version','sha256','filename']:
            if profile['document'][key]!=source[key]:raise ValueError('Profile source mismatch')
    for key in ['neural_index_digest','embedding_manifest_digest','reranker_manifest_digest']:
        if neural['document'][key]!=source[key]:raise ValueError('Neural profile pin mismatch')
    if neural['config']['synthetic_rag']['generation']['policy']!=original['generation_policy']:raise ValueError('Generation mismatch')
    items=[{'profile_ref':decision.digest(p),'profile':p} for p in [keyword,neural]]
    context={'protocol':'builder-rag-planning-context-v1','status':'verified_matches','items':items,'complete':False,'selection_is_authorization':False}
    context['context_digest']=decision.digest(context)
    wrapped=wrap_observation(context,generation='structured_14b_v4')
    plan_input={'message':original['message'].replace('<authorized_filename>',source['filename']),'history':[],'baseline':None,'capabilities':None}
    read={'tool_name':'read_current_draft','result':{'baseline':None}}
    rag={'tool_name':'discover_rag','result':wrapped}
    literal=oracle['expected_four_fields']
    expected={'system_prompt':literal['system_prompt'],'model_alias':literal['model_alias'],'harness':literal['harness'],'config':deepcopy(neural['config'])}
    expected['config']['x_materials']=deepcopy(literal['config']['x_materials'])
    intent={'decision':'propose','persona':{'kind':'set','value':literal['system_prompt']},'execution':{'selection':'rag.neural_generation.structured_14b_v4'},'harness':{'kind':'keep'},'config':{'kind':'merge','value':{'x_materials':deepcopy(literal['config']['x_materials'])}},'question':None}
    compiled,_=decision.compile_observed_intent(intent,plan_input,[read,rag])
    four=compiled.draft.model_dump(mode='json')
    if decision.canonical(four)!=decision.canonical(expected):raise ValueError('Compiler differs from independent complete-four oracle')
    candidate={'tool_name':'propose_intent','result':{'candidate':four,'candidate_digest':decision.digest(four),'confirmable':False,'executes_actions':False}}
    body=decision.build_input(plan_input,[read,rag,candidate],step=3,remaining_tokens=20000,remaining_seconds=1800,remaining_native_calls=5)
    view=decision.prompt_view(body)
    for key in ['message','history','baseline']:
        if decision.canonical(view['request'][key])!=decision.canonical(plan_input[key]):raise ValueError('Original dynamic input lost')
    if decision.canonical(view['latest_candidate']['draft'])!=decision.canonical(expected):raise ValueError('Full candidate lost')
    prompt=decision.prompt(body).encode()
    directory=Path(tempfile.mkdtemp(prefix='builder-nl02-private-preflight-')).resolve();directory.chmod(0o700)
    fullwrite(directory/'candidate.prompt',prompt)
    fullwrite(directory/'candidate.body.json',decision.canonical(body.model_dump(mode='json')).encode())
    result={'protocol':'nl02-private-hypothetical-prompt-preflight-v1','scope':'Actual fresh factory profiles and frozen NL02 full input, pure expected hypothetical postproposal; NOT actual Run replay or model output. Fixed remaining budget values and only read/rag/propose observations; extra discovery/history/candidates not covered. No runtime authorization or quality claim.',
       'policy':decision.POLICY,'resource_manifest_digest':resource.manifest()['manifest_digest'],'resource_contract_digest':resource.resource_contract_digest(),
       'script_sha256':sha(Path(__file__).read_bytes()),'sources':{p:sha((ROOT/p).read_bytes()) for p in SOURCES},
       'input_sha256':manifest['input_sha256'],'oracle_sha256':manifest['groundtruth_sha256'],'authority_sha256':args.authority_sha256,'source_file_sha256':args.sources_sha256,'fixture_sha256':fixture_hash,'deployment_sha256':args.deployment_sha256,
       'states':{'candidate':{'prompt_sha256':sha(prompt),'prompt_utf8_bytes':len(prompt),'full_body_sha256':decision.digest(body.model_dump(mode='json')),'actual_tokens':None,'full_candidate_exact':True}},'tokenizer_calls':0,'LLM_calls':0,'business_writes':0}
    fullwrite(directory/'prepared.json',(json.dumps(result,indent=2)+'\n').encode())
    if args.output.exists():raise ValueError('Never overwrite prior safe result')
    fullwrite(args.output,(json.dumps(result,indent=2)+'\n').encode())
    print(json.dumps({'prepared_metadata':str(directory/'prepared.json'),'safe_metrics':str(args.output),'tokenizer_calls':0,'LLM_calls':0}))


def run(metadata,stage,output):
    if output.exists():raise ValueError("Never overwrite a prior tokenizer result")
    metadata=metadata.resolve();directory=metadata.parent;private_directory(directory)
    prepared=json.loads(metadata.read_bytes())
    if prepared['script_sha256']!=sha(Path(__file__).read_bytes()):raise ValueError('Frozen budget script changed')
    if any(sha((ROOT/p).read_bytes())!=h for p,h in prepared['sources'].items()):raise ValueError('Frozen source changed')
    selected=prepared['states'][stage];prompt=directory/(stage+'.prompt')
    if prompt.is_symlink() or sha(prompt.read_bytes())!=selected['prompt_sha256']:raise ValueError('Prompt bytes changed')
    if resource.manifest()['manifest_digest']!=prepared['resource_manifest_digest']:raise ValueError('Resource changed')
    result={'protocol':'nl02-private-tokenizer-only-result-v1','stage':stage,'prompt_sha256':selected['prompt_sha256'],
            'prompt_utf8_bytes':selected['prompt_utf8_bytes'],'resource_manifest_digest':prepared['resource_manifest_digest'],
            'resource_contract_digest':prepared['resource_contract_digest'],'tokenizer_calls':0,'LLM_calls':0,'Run_created':False,
            'private_snapshot_removed':False,'actual_tokens':None,'context_tokens':4096,'reserved_output_tokens':512,
            'scope':prepared['scope']}
    fd=os.open(directory/('run-'+stage+'.lock'),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    os.close(fd)
    snapshot_temp_path=None
    previous_deadline=getattr(engine._thread_state,'deadline',None)
    previous_cancel=getattr(engine._thread_state,'cancel',None)
    try:
        engine._thread_state.cancel=None
        setup_deadline=resource._now()+60
        engine._thread_state.deadline=setup_deadline
        spec=resource.verify(deadline=setup_deadline,cancel=None) # Real locked bytes, no model generation.
        with tempfile.TemporaryDirectory(prefix='builder-v20-tokenizer-snapshot-') as tmp:
            snapshot_temp_path=Path(tmp)
            snapshot=Path(tmp)/'model';resource.snapshot(resource.root(),snapshot,spec,setup_deadline)
            resource.check_deadline(setup_deadline,cancel=None)
            executable=snapshot/spec['tokenizer_executable']
            if executable.name!='llama-tokenize':raise ValueError('Only tokenizer executable permitted')
            env={'PATH':'/usr/bin:/bin','HOME':tmp,'TMPDIR':tmp,'LC_ALL':'en_US.UTF-8'}
            result['tokenizer_calls']=1
            completed=engine._run([str(executable),'-m',str(snapshot/spec['weight']),'-f',str(prompt),
                                   '--ids','--offline','--no-escape'],env)
            ids=json.loads(completed.stdout.strip())
            if completed.returncode or type(ids) is not list or any(type(x) is not int for x in ids):raise ValueError('Tokenizer result invalid')
            result.update(actual_tokens=len(ids),fits_context=len(ids)+512<4096,required_with_output=len(ids)+512,
                          raw_token_ids_persisted=False,prompt_publicly_persisted=False)
        result['private_snapshot_removed']=True
        result['status']='MEASURED'
    except Exception as error:
        result['status']='FAILED_NO_RETRY'
        result['failure_kind']=type(error).__name__ if type(error).__name__ in {'ValueError','OSError','GenerativeModelError','TimeoutError'} else 'other'
        result['failure_code']=getattr(error,'code',None) if getattr(error,'code',None) in {'RAG_GENERATIVE_TIMEOUT','RAG_GENERATIVE_CANCELLED'} else None
    finally:
        engine._thread_state.deadline=previous_deadline;engine._thread_state.cancel=previous_cancel
        result['private_snapshot_removed']=snapshot_temp_path is None or not snapshot_temp_path.exists()
        fullwrite(output,(json.dumps(result,ensure_ascii=False,indent=2)+'\n').encode())
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='mode',required=True)
    p=sub.add_parser('prepare')
    for name in ['manifest','authority','sources','fixture','deployment','output']:p.add_argument('--'+name,type=Path,required=True)
    for name in ['authority','sources','deployment']:p.add_argument('--'+name+'-sha256',required=True)
    p=sub.add_parser('run');p.add_argument('--prepared',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--execute-tokenizer',action='store_true',required=True)
    args=parser.parse_args()
    if args.mode=='prepare':prepare(args)
    else:run(args.prepared,'candidate',args.output)
