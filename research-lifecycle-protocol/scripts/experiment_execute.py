#!/usr/bin/env python3
"""Managed execution permission/dispatch. Default run is dry; --execute is explicit.

Route-local receipts are integrity controls, not an adversarial security boundary.
No shell is used. Remote/detaching jobs require an external scheduler adapter.
"""
from __future__ import annotations

import argparse
import copy
from contextlib import contextmanager
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import time

import evidence_outcome as eo
import execution_gate as eg
import mri_training
import state_check as sc


def write_new(path, value):
    with Path(path).open('x', encoding='utf-8') as f: f.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


class Ledger:
    """A locked, authenticated append-only event chain; no scientific state writes."""
    def __init__(self, directory, policy=None):
        self.directory = Path(directory)
        self.requested_policy = policy

    @contextmanager
    def locked(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / 'lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            keypath, events = self.directory / 'key', self.directory / 'events.jsonl'
            created = not keypath.exists()
            if created:
                if events.exists(): raise ValueError('LEDGER_KEY_MISSING: do not reset history')
                fd = os.open(keypath, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, 'wb') as out: out.write(secrets.token_bytes(32))
                events.touch(exist_ok=False)
            elif not events.exists(): raise ValueError('LEDGER_HISTORY_MISSING: do not reset counters')
            self.key = keypath.read_bytes(); self.events = []
            for line in events.read_text(encoding='utf-8').splitlines():
                event = json.loads(line); seal = event.pop('seal')
                if not hmac.compare_digest(seal, self.seal(event)) or event['previous'] != (eo.digest(self.events[-1]) if self.events else None): raise ValueError('LEDGER_TAMPERED')
                event['seal'] = seal; self.events.append(event)
            head = self.directory / 'head'
            if not created and (not self.events or not head.exists() or head.read_text().strip() != eo.digest(self.events[-1])): raise ValueError('LEDGER_TRUNCATED_OR_INCOMPLETE')
            if not self.events:
                policy = self.requested_policy or eg.DEFAULT_POLICY
                if set(policy) != set(eg.DEFAULT_POLICY) or any(type(v) not in (int,float) or v <= 0 for v in policy.values()) or any(type(policy[k]) is not int for k in ('max_preflight_revisions','max_equivalent_diagnostics','max_pilot_runs','receipt_ttl_seconds')):
                    raise ValueError('INVALID_EXECUTION_POLICY')
                self.append({'kind': 'policy', 'policy': policy})
            self.policy = self.events[0]['policy']
            if self.requested_policy is not None and self.policy != self.requested_policy: raise ValueError('FROZEN_POLICY: cannot reset budgets through config')
            yield self

    def seal(self, value):
        return hmac.new(self.key, eo.digest(value).encode('ascii'), hashlib.sha256).hexdigest()

    def append(self, event):
        event = dict(event, previous=eo.digest(self.events[-1]) if self.events else None)
        event['seal'] = self.seal(event)
        with (self.directory / 'events.jsonl').open('a', encoding='utf-8') as out:
            out.write(json.dumps(event, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n'); out.flush(); os.fsync(out.fileno())
        self.events.append(event)
        pending = self.directory / '.head.pending'
        with pending.open('w',encoding='ascii') as out:
            out.write(eo.digest(event)); out.flush(); os.fsync(out.fileno())
        os.replace(pending,self.directory/'head')
        return event


def config_binding(protocol):
    return {k: protocol[k] for k in ('arms', 'intervention', 'evaluation')}


def effective_spend(ledger, family, permission, experiment_id=None):
    """(A4/B1) 实际生效的消费 = consume 事件减去被退还的 launch_failed 事件。

    归属按「实验身份 ∪ 等价设计族」判定，而不是只按 family。family_key 含证据快照，
    每记一条结果它都会变；若只按 family 过滤，记录一次结果就会把已消耗的时长从预算里
    抹掉——协议预算被静默重置，既往限额也随之失效。取并集是单调的：无关证据只会增加、
    不会减少已计入的消耗，换一张同名实验卡也逃不掉同一设计族的既往消耗。

    损坏的账本行（非对象）会被跳过而不是抛异常：一个坏行不能让预算核算整条崩掉。
    """
    def in_scope(event):
        return ((experiment_id is not None and event.get('experiment_id') == experiment_id)
                or (family is not None and event.get('family') == family))

    events = [e for e in (getattr(ledger, 'events', None) or []) if isinstance(e, dict)]
    consumed = [e for e in events if e.get('kind') == 'consume'
                and e.get('dry_run') is not True
                and in_scope(e) and e.get('permission') == permission]
    seals = {e.get('seal'): e.get('receipt_id') for e in consumed}
    refunded = [e for e in events if e.get('kind') == 'launch_failed'
                and in_scope(e) and e.get('permission') == permission
                and e.get('consume_seal') in seals
                and seals.get(e.get('consume_seal')) == e.get('receipt_id')]
    refund_ids = {e.get('receipt_id') for e in refunded}
    return [e for e in consumed if e.get('receipt_id') not in refund_ids]


def ensure_executable(path):
    """生成编排脚本后置 +x（A5）。返回是否具备可执行位。"""
    try:
        target = Path(path)
    except TypeError:
        return False
    if not target.is_file():
        return False
    mode = target.stat().st_mode
    target.chmod(mode | 0o111)
    return os.access(str(target), os.X_OK)


def launch_probe(manifest):
    """A2：在**不启动外部命令**的前提下，机械判定"这条命令能否被 exec"。

    只做 OS 在 exec 时真正检查的事：argv[0] 能否解析（绝对/相对文件或 PATH）、是否具备可执行位
    与可读位、cwd 是否存在且可进入、argv[1:] 中的解释器参数文件是否可读。它**不**证明科学正确性，
    也**不**证明命令会成功——只排除启动期必然失败的命令。
    """
    cwd = Path(manifest['cwd']).resolve()
    argv = manifest.get('argv')
    if not isinstance(argv, list) or not argv or not str(argv[0]).strip():
        return {'ok': False, 'error': 'UNLAUNCHABLE_ARGV: argv 为空或不是非空列表'}
    argv0 = str(argv[0])
    # subprocess/execvp semantics: a bare name (no path separator) is resolved through PATH;
    # only a path ("/x", "./x", "a/b") is opened directly. Treating "train.sh" in cwd as
    # launchable was wrong: subprocess would search PATH and fail.
    has_separator = os.sep in argv0 or bool(os.altsep and os.altsep in argv0)
    if has_separator or argv0.startswith('.'):
        local = Path(argv0) if os.path.isabs(argv0) else (cwd / argv0)
        if not local.is_file():
            return {'ok': False, 'error': 'UNLAUNCHABLE_ARGV: 文件不存在: ' + argv0, 'argv0': argv0}
        resolved, via_path = str(local), False
    else:
        found = shutil.which(argv0)
        if not found:
            return {'ok': False, 'argv0': argv0,
                    'error': 'UNLAUNCHABLE_ARGV: 裸命令按 PATH 解析但未找到: ' + argv0
                             + '（项目内脚本请写 ./name）'}
        resolved, via_path = found, True
    if not os.access(resolved, os.X_OK):
        return {'ok': False, 'error': 'UNLAUNCHABLE_ARGV: argv[0] 缺少可执行位（chmod +x）: ' + argv0,
                'argv0': argv0, 'resolved': resolved}
    if not os.access(resolved, os.R_OK):
        return {'ok': False, 'error': 'UNLAUNCHABLE_ARGV: argv[0] 不可读: ' + argv0,
                'argv0': argv0, 'resolved': resolved}
    if not os.access(str(cwd), os.X_OK):
        return {'ok': False, 'error': 'UNLAUNCHABLE_CWD: 工作目录不可进入: ' + str(cwd)}
    for arg in manifest['argv'][1:]:
        probe = Path(arg)
        local_arg = probe if probe.is_absolute() else (cwd / probe)
        if local_arg.is_file() and not os.access(str(local_arg), os.R_OK):
            return {'ok': False, 'error': 'UNLAUNCHABLE_ARGV: 参数文件不可读: ' + arg}
    return {'ok': True, 'resolved': resolved, 'via_path': via_path, 'argv0': argv0}


def argv_launch_error(cwd, argv, bound_paths, manifest):
    """A1：argv[0] 是项目内文件时必须有可执行位；随后由 `launch_probe` 做启动探测。

    返回错误字符串或 None。抽成独立函数以便在不构造完整 manifest 的情况下测试该判据。
    """
    if not isinstance(argv, list) or not argv:
        return 'UNLAUNCHABLE_ARGV: argv 为空或不是非空列表'
    probe = launch_probe(manifest)
    if not probe['ok']:
        return probe['error']
    argv0 = str(argv[0])
    if os.sep in argv0 or argv0.startswith('.'):
        local = Path(argv0) if os.path.isabs(argv0) else cwd / argv0
        if local.is_file() and str(local.resolve()) not in bound_paths:
            return 'UNBOUND_EXECUTABLE'
    return None


def manifest_binding(state, experiment, manifest, *, state_path=None):
    errors = eg.schema_errors(manifest, 'execution-manifest.schema.json')
    if errors: raise ValueError('INVALID_MANIFEST: ' + '; '.join(errors))
    cwd = Path(manifest['cwd']).resolve()
    if not cwd.is_dir(): raise ValueError('EXECUTION_CWD_MISSING')
    bindings = []; kinds = set(); paths = set()
    configs = []
    for item in manifest['files']:
        path = Path(item['path']); path = path if path.is_absolute() else cwd / path
        path = path.resolve(); data = path.read_bytes()
        if str(path) in paths: raise ValueError('DUPLICATE_MANIFEST_FILE')
        paths.add(str(path)); kinds.add(item['kind'])
        bindings.append({'kind': item['kind'], 'path': str(path), 'sha256': hashlib.sha256(data).hexdigest()})
        if item['kind'] == 'config':
            config = json.loads(data)
            if not isinstance(config, dict) or config.get('execution_design') != config_binding(experiment['execution_protocol']):
                raise ValueError('CONFIG_PROTOCOL_MISMATCH')
            configs.append(config)
        if item['kind'] == 'data_split' and json.loads(data).get('data_split') != experiment['data_split']: raise ValueError('SPLIT_PROTOCOL_MISMATCH')
        if item['kind'] == 'preregistration' and json.loads(data) != experiment['preregistration']: raise ValueError('PREREGISTRATION_FILE_MISMATCH')
    if kinds != {'code','config','data_split','preregistration'}: raise ValueError('MISSING_CONTENT_BINDING')
    mask = ','.join(manifest['gpu_devices'])
    if any(',' in d for d in manifest['gpu_devices']) or manifest['env'].get('CUDA_VISIBLE_DEVICES',mask) != mask: raise ValueError('GPU_MASK_MISMATCH')
    argv = manifest['argv']
    launch_error = argv_launch_error(cwd, argv, paths, manifest)
    if launch_error:
        raise ValueError(launch_error)
    for arg in argv[1:]:
        local = cwd / arg
        if local.is_file() and str(local.resolve()) not in paths: raise ValueError('UNBOUND_COMMAND_FILE: ' + arg)
    engine = {str(path.relative_to(eg.ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted((eg.ROOT/'schemas').glob('*.json'))}
    for name in ('execution_gate.py','experiment_execute.py','mri_training.py','domain_profile.py','evidence_outcome.py','state_check.py'):
        engine['scripts/'+name] = hashlib.sha256((eg.ROOT/'scripts'/name).read_bytes()).hexdigest()
    binding = {'scientific_digest': eo.digest(eg.scientific_projection(state, experiment)),
            'experiment_id': experiment['id'],
            'experiment_design': {k: experiment.get(k) for k in ('stage','claim_targeted','hypothesis_targeted','alternative_targeted','code_commit','data_split','seed','metric','outcome_protocol')},
            'protocol_digest': eo.digest(experiment['execution_protocol']),
            # The frozen scientific design, without the reviewed per-command block. One protocol
            # legitimately carries one reviewed command per dispatch, so this is the digest that
            # must stay constant across arms while `protocol_digest` may legitimately move.
            'design_digest': eg.review_digest(experiment['execution_protocol']),
            'preregistration_digest': eo.digest(experiment['preregistration']),
            'manifest_digest': eo.digest(manifest), 'files': bindings, 'engine': engine}
    if state_path is not None:
        mri = mri_training.execution_binding(Path(state_path), state, configs)
        if mri is not None:
            binding['mri_training'] = mri
    return binding


def execution_review_digest(state, experiment, manifest):
    binding = manifest_binding(state,experiment,manifest)
    targets = set(eg.target_lineage(state,experiment['claim_targeted'] + experiment.get('hypothesis_targeted',[]) + experiment.get('alternative_targeted',[])))
    scientific_targets = {collection:sorted([obj for obj in state[collection] if obj['id'] in targets],key=lambda obj:obj['id']) for collection in ('claims','hypotheses')}
    return eo.digest({'design':eg.review_digest(experiment['execution_protocol']),
                      'experiment_design':binding['experiment_design'],
                      'scientific_targets':scientific_targets,
                      'preregistration':experiment['preregistration'],
                      'manifest':manifest,'files':binding['files']})


def diagnose(state, diagnostic, ledger):
    if not sc.check_state(state).ok: return {'status': 'HOLD', 'errors': ['STATE_INVALID']}
    with ledger.locked():
        result = eg.diagnostic_check(state, diagnostic, ledger.events, ledger.policy)
        ledger.append({'kind':'diagnosis','key':result.get('key'), 'state_digest':eo.digest(state),
                       'diagnostic_digest':eg.diagnostic_digest(diagnostic,state), 'result':result})
        return result


def diagnostic_for(state, x, ledger):
    lineage = set(eg.target_lineage(state,x['claim_targeted']))
    targeted = [r for r in state.get('repairs', []) if set(eg.target_lineage(state,r.get('targets', []))) & lineage and r.get('disposition') in ('RUN_TEST','NARROW_SCOPE','FIX_IMPLEMENTATION')]
    prior_negative = any(old.get('outcome_analysis') and old['outcome_analysis']['analysis']['outcome'] != 'POSITIVE_EVIDENCE' and set(eg.target_lineage(state,old['claim_targeted'])) & lineage for old in state['experiments'])
    diagnoses = [r['diagnostic_protocol'] for r in targeted if r.get('diagnostic_protocol') and r['diagnostic_protocol']['experiment_id'] == x['id']]
    if not targeted and not prior_negative: return None, []
    if len(diagnoses) != 1: return None, ['AALG_REQUIRED: register one decision-bearing diagnosis in the R10 repair']
    d = diagnoses[0]; dg = eg.diagnostic_digest(d,state)
    used = {event.get('diagnosis_seal') for event in ledger.events if event.get('kind') == 'issue'}
    matches = [event for event in ledger.events if event.get('kind') == 'diagnosis' and event.get('diagnostic_digest') == dg and event.get('state_digest') == eo.digest(state) and event['result']['status'] == 'PASS' and event['seal'] not in used]
    if not matches: return None, ['AALG_REQUIRED: bounded diagnosis authorization missing or already used']
    if any(event.get('kind') == 'diagnosis' and event.get('key') == matches[-1]['key'] and event['result']['status'] == 'STOP_DIAGNOSIS' for event in ledger.events): return None, ['STOP_DIAGNOSIS: finite REDESIGN/T8 required']
    return matches[-1]['seal'], []


def dispatch_errors(experiment, manifest):
    """Precondition for one dispatch: result-free, and an arm the protocol actually froze.

    The old precondition demanded `status == planned`. That conflated "the experiment has
    started" with "a result exists", and made a seven-arm benchmark impossible to dispatch
    one arm at a time. What must stay impossible is a receipt (or a protocol) that arrives
    after a result: the claim would then be fitted to data it is supposed to predict.
    """
    errors = []
    if not eg.result_free(experiment):
        errors.append('POST_EXECUTION_PREREGISTRATION: a result-free experiment is required')
    elif experiment['status'] in ('done', 'failed'):
        errors.append('EXECUTION_FINISHED: a finished experiment cannot receive a new receipt')
    elif experiment['status'] not in ('planned', 'running'):
        errors.append('INVALID_EXPERIMENT_STATUS: ' + str(experiment['status']))
    arm, protocol = eg.dispatch_arm(manifest), experiment.get('execution_protocol') or {}
    arms = {a.get('id') for a in protocol.get('arms', []) if isinstance(a, dict)}
    if arm is not None and arms and arm not in arms:
        errors.append('UNKNOWN_ARM: ' + arm + ' is not an arm of the frozen protocol')
    return errors


def dispatch_precedence(experiment, ledger):
    """Did a managed receipt already bind this exact protocol before this dispatch?

    `preregistered`: the experiment has not started.
    `managed`: an earlier receipt carries the same design digest, so the design provably
    predates every dispatch of this experiment.
    `post_start_result_free`: the experiment started outside the runner and no receipt binds
    the protocol. The design is still result-free, but the start order is unverified, so the
    receipt says so instead of claiming a precedence the machine cannot prove.

    The digest compared is the **design** digest (the protocol without its reviewed
    `scientific_review` block): one protocol legitimately carries one reviewed command per
    dispatch, so the per-command `execution_digest` changes with each arm while the frozen
    scientific design must not.
    """
    if experiment['status'] == 'planned': return 'preregistered'
    design = eg.review_digest(experiment.get('execution_protocol'))
    for event in ledger.events:
        if event.get('kind') != 'issue' or not isinstance(event.get('receipt'), dict): continue
        binding = event['receipt'].get('binding') or {}
        if binding.get('experiment_id') == experiment['id'] and binding.get('design_digest') == design:
            return 'managed'
    return 'post_start_result_free'


def issue(state, experiment_id, manifest, ledger, now=None, scheduler=None, *, state_path=None):
    now = time.time() if now is None else now
    x = eo.index(state, 'experiments')[experiment_id]
    family = eg.family_key(state, x)
    with ledger.locked():
        gate_kind = 'formal' if (x.get('execution_protocol') or {}).get('mode') == 'formal' else 'diagnostic'
        identity = eg.dispatch_arm(manifest)
        # Finite REDESIGN counts one *dispatch identity* under one evidence base: a flaky
        # arm cannot exhaust the revision budget of its siblings, renaming the card cannot
        # reset it (family still matches), and genuinely new evidence reopens it.
        holds = sum(e.get('kind') == 'preflight' and e.get('gate_kind') == gate_kind
                    and e['result']['status'] == 'HOLD' and e.get('family') == family
                    and (e.get('arm') == identity if 'arm' in e
                         else (e.get('experiment_id') == experiment_id if 'experiment_id' in e
                               else e.get('family') == family))
                    for e in ledger.events)
        override = eg.human_override(x, now)
        gate = eg.peig(state, experiment_id)
        if holds >= ledger.policy['max_preflight_revisions']:
            gate = {'status': 'HOLD', 'errors': ['PREFLIGHT_REVISION_LIMIT: finite REDESIGN; no automatic card/document loop'], 'decision': 'REDESIGN'}
        # A human authorization releases the gate codes it names; any code it leaves unnamed
        # still blocks, and the decision is recorded on the receipt.
        standing = eg.waived(override, gate.get('errors', []))
        if gate['status'] == 'HOLD':
            if standing:
                gate = {'status': 'HOLD', 'errors': standing}
            else:
                formal = (x.get('execution_protocol') or {}).get('mode') == 'formal'
                gate = {'status': 'PASS' if formal else 'PILOT_ONLY', 'errors': [],
                        'unresolved_risks': gate.get('unresolved_risks', []),
                        'design_digest': gate.get('design_digest'), 'budget_hours': gate['budget_hours']}
        if not sc.check_state(state).ok:
            block = eg.waived(override, ['STATE_INVALID'])
            if block: gate = {'status':'HOLD','errors':gate.get('errors', []) + block}
        scheduling = eg.scheduler_check(state,scheduler or {})
        used_override = None
        if scheduling['status'] != 'PASS':
            if eg.override_covers(override, scheduling['errors']): used_override = override
            else: gate = {'status':'HOLD','errors':gate.get('errors',[]) + ['SCHEDULER_GATE: ' + '; '.join(scheduling['errors'])]}
        dispatch = eg.waived(override, dispatch_errors(x, manifest))
        if dispatch: gate = {'status':'HOLD','errors':list(gate.get('errors', [])) + dispatch}
        diagnosis_seal, diagnostics = diagnostic_for(state, x, ledger)
        diagnostics = eg.waived(override, diagnostics)
        if diagnostics: gate = {'status':'HOLD','errors':gate.get('errors', []) + diagnostics}
        if gate['status'] != 'HOLD':
            budget = gate['budget_hours']; requested = manifest.get('requested_hours', 0)
            auth = eg.reissue_authorization(x)
            authorized = auth is not None and eg.reissue_scope_ok(auth, identity) and auth['expires_at'] > now
            ceiling = budget + (auth['max_extra_hours'] if authorized else 0)
            if type(requested) not in (float,int) or not 0 < requested <= ceiling:
                block = eg.waived(override, ['REQUESTED_BUDGET_EXCEEDS_PROTOCOL'])
                if block: gate = {'status':'HOLD','errors':block}
            spent = (effective_spend(ledger, family, 'PILOT_ONLY', experiment_id)
                     + effective_spend(ledger, family, 'PASS', experiment_id))
            mine = [e for e in spent if e['experiment_id'] == experiment_id]
            reissue, extra_hours = None, 0
            if gate['status'] != 'HOLD':
                mixed = ((identity is None and any(e.get('arm') is not None for e in mine))
                         or (identity is not None and any(e.get('arm') is None for e in mine)))
                duplicate = any(e.get('arm') == identity for e in mine)
                if mixed:
                    block = eg.waived(override, ['EXECUTION_IDENTITY_AMBIGUOUS: experiment-level and arm-level consumptions cannot be mixed'])
                    if block: gate = {'status':'HOLD','errors':block}
                else:
                    if duplicate:
                        problems = [] if auth is None else eg.reissue_problems(auth, experiment_id, identity, requested, ledger, now)
                        problems = eg.waived(override, problems)
                        if problems:
                            gate = {'status':'HOLD','errors':problems}
                        elif auth is None:
                            block = eg.waived(override, ['EXECUTION_ALREADY_DISPATCHED: this arm already holds a consumed receipt'])
                            if block: gate = {'status':'HOLD','errors':block}
                        else:
                            usage = eg.reissue_usage(ledger, experiment_id, None, now)
                            reissue = {'authorization_digest':eo.digest(auth), 'prior_receipt_id':mine[-1]['receipt_id'],
                                       'ordinal':usage['runs'] + 1, 'scope':auth['scope'], 'reviewer':auth['reviewer'],
                                       'purpose':auth['purpose']}
                            extra_hours = max(0, auth['max_extra_hours'] - usage['hours'])
                    elif authorized and requested <= auth['max_extra_hours']:
                        usage = eg.reissue_usage(ledger, experiment_id, None, now)
                        extra_hours = max(0, auth['max_extra_hours'] - usage['hours'])
                    if gate['status'] == 'PILOT_ONLY':
                        limits = x['execution_protocol']['pilot']
                        pilots = [e for e in spent if e['permission'] == 'PILOT_ONLY']
                        if len(pilots) >= min(limits['max_runs'], ledger.policy['max_pilot_runs']) or sum(e['hours'] for e in pilots) + requested > min(limits['max_hours'],ledger.policy['max_pilot_hours']):
                            block = eg.waived(override, ['PILOT_BUDGET_EXHAUSTED'])
                            if block: gate = {'status':'HOLD','errors':block}
                    elif gate['status'] == 'PASS':
                        formal = [e for e in spent if e['permission'] == 'PASS']
                        prior_limits = [e['budget_hours'] for e in ledger.events
                                        if e.get('kind') == 'issue' and e['receipt']['permission'] == 'PASS'
                                        and ((e.get('family') == family)
                                             or (e.get('receipt', {}).get('binding', {}).get('experiment_id') == experiment_id))]
                        cap = min([budget] + prior_limits) + extra_hours
                        if sum(e['hours'] for e in formal) + requested > cap:
                            block = eg.waived(override, ['FORMAL_BUDGET_EXHAUSTED'])
                            if block: gate = {'status':'HOLD','errors':block}
        binding = None
        if gate['status'] != 'HOLD':
            try:
                binding = manifest_binding(state, x, manifest, state_path=state_path)
                if x['execution_protocol']['scientific_review']['execution_digest'] != execution_review_digest(state,x,manifest): raise ValueError('EXECUTION_REVIEW_MISMATCH: review the actual argv and file contents')
            except (OSError, ValueError, TypeError) as exc:
                block = eg.waived(override, [str(exc)])
                if block: gate = {'status':'HOLD','errors':block}
        ledger.append({'kind':'preflight','experiment_id':experiment_id,'arm':identity,'family':family,'mode':(x.get('execution_protocol') or {}).get('mode'),'gate_kind':gate_kind,'result':gate})
        if gate['status'] == 'HOLD': return gate
        exception = x['execution_protocol'].get('human_exception')
        if exception and (exception['expires_at'] <= now or manifest['requested_hours'] > exception['max_hours'] or exception['scope'] not in (x['data_split'], x['execution_protocol']['pilot']['goal'])):
            return {'status':'HOLD','errors':['EXPIRED_OR_OUT_OF_SCOPE_HUMAN_EXCEPTION']}
        receipt = {'schema':'execution-receipt@1', 'id':secrets.token_hex(16), 'binding':binding,
                   'issued_at':now, 'expires_at':now + ledger.policy['receipt_ttl_seconds'],
                   'permission':gate['status'],'family':family, 'requested_hours':manifest['requested_hours'],
                   'arm':eg.dispatch_arm(manifest), 'precedence':dispatch_precedence(x, ledger),
                   'reissue':reissue,
                   'peig':gate, 'human_exception':copy.deepcopy(exception), 'override':copy.deepcopy(used_override),
                   'scheduler_digest':eo.digest(scheduler),
                   'scheduler_projection_digest':eo.digest(eg.scheduler_projection(scheduler))}
        receipt['seal'] = ledger.seal(receipt)
        ledger.append({'kind':'issue','family':family,'receipt':receipt,'budget_hours':gate['budget_hours'],'diagnosis_seal':diagnosis_seal})
        return {'status':gate['status'], 'errors':[], 'receipt':receipt}


def run(state, experiment_id, manifest, receipt, ledger, execute=False, now=None, scheduler=None, *, state_path=None):
    now = time.time() if now is None else now
    with ledger.locked():
        value = dict(receipt); seal = value.pop('seal', '')
        if not isinstance(seal, str) or not hmac.compare_digest(seal, ledger.seal(value)): return {'status':'HOLD','errors':['FORGED_RECEIPT']}
        registered = any(e.get('kind') == 'issue' and e['receipt'] == receipt for e in ledger.events)
        # A preview never consumes; historical ledgers may still carry `dry_run: true` consume
        # events from before the preview semantics were fixed, and those must not block the one
        # legitimate execution either (the ledger itself is never rewritten or reset).
        consumed = any(e.get('kind') == 'consume' and e['receipt_id'] == receipt['id']
                       and e.get('dry_run') is not True for e in ledger.events)
        if not registered or consumed: return {'status':'HOLD','errors':['UNKNOWN_OR_USED_RECEIPT']}
        if now < receipt['issued_at'] or now >= receipt['expires_at']: return {'status':'HOLD','errors':['EXPIRED_RECEIPT']}
        x = eo.index(state,'experiments')[experiment_id]
        exemption = receipt.get('override')
        if exemption is not None and eg.human_override(x, now) != exemption:
            return {'status':'HOLD','errors':['EXEMPTION_CHANGED: the human exemption was replaced or expired after issue']}
        if 'scheduler_projection_digest' in receipt:
            aligned = dict(scheduler or {}); aligned['state_version'] = state['state_version']
            current = eo.digest(eg.scheduler_projection(scheduler))
            scheduling = eg.scheduler_check(state, aligned)
            if current != receipt['scheduler_projection_digest'] or (scheduling['status'] != 'PASS' and not eg.override_covers(exemption, scheduling['errors'])):
                return {'status':'HOLD','errors':['SCHEDULER_RECEIPT_MISMATCH']}
        else:
            scheduling = eg.scheduler_check(state, scheduler or {})
            if eo.digest(scheduler) != receipt['scheduler_digest'] or (scheduling['status'] != 'PASS' and not eg.override_covers(exemption, scheduling['errors'])):
                return {'status':'HOLD','errors':['SCHEDULER_RECEIPT_MISMATCH']}
        failed = sum(e.get('kind') == 'preflight' and e.get('family') == receipt['family'] and e.get('gate_kind') == ('formal' if receipt['permission'] == 'PASS' else 'diagnostic') and e['result']['status'] == 'HOLD' for e in ledger.events)
        if failed >= ledger.policy['max_preflight_revisions']: return {'status':'HOLD','errors':['PREFLIGHT_REVISION_LIMIT']}
        issue_event = next(e for e in ledger.events if e.get('kind') == 'issue' and e['receipt'] == receipt)
        if issue_event.get('diagnosis_seal'):
            diagnosis_event = next(e for e in ledger.events if e['seal'] == issue_event['diagnosis_seal'])
            if any(e.get('kind') == 'diagnosis' and e.get('key') == diagnosis_event['key'] and e['result']['status'] == 'STOP_DIAGNOSIS' for e in ledger.events): return {'status':'HOLD','errors':['STOP_DIAGNOSIS']}
        try: binding = manifest_binding(state, x, manifest, state_path=state_path)
        except (OSError, ValueError, TypeError) as exc: return {'status':'HOLD','errors':[str(exc)]}
        # A short-lived receipt issued before the design binding existed is still usable: its
        # binding simply has one field fewer, and the receipt TTL keeps that window small.
        expected = dict(receipt['binding'])
        if 'design_digest' in expected and 'design_digest' in binding:
            # Multi-dispatch: the frozen design is the contract, while the reviewed
            # per-command block legitimately differs between arms and between runs.
            binding.pop('protocol_digest', None); expected.pop('protocol_digest', None)
        else:
            # Legacy receipt: the whole protocol has to match byte for byte.
            binding.pop('design_digest', None); expected.pop('design_digest', None)
            binding['protocol_digest'] = eo.digest(x['execution_protocol'])
            expected.setdefault('protocol_digest', binding['protocol_digest'])
        if 'scientific_digest' not in expected:
            binding.pop('scientific_digest', None); binding['state_digest'] = eo.digest(state)
        else:
            expected.pop('state_digest', None)
        if binding != expected: return {'status':'HOLD','errors':['RECEIPT_CONTENT_MISMATCH']}
        gate = eg.peig(state, experiment_id)
        reasons = [] if sc.check_state(state).ok else ['STATE_INVALID']
        if x['status'] not in ('planned','running'): reasons = reasons + ['STATUS_NOT_DISPATCHABLE']
        if not eg.result_free(x): reasons = reasons + ['POST_EXECUTION_PREREGISTRATION']
        # The gate may still report HOLD, but if every error it names is covered by the
        # human authorization, the receipt was issued under that authorization and is not
        # "changed" -- only an uncovered error counts as a change.
        if gate['status'] != receipt['permission'] and eg.waived(exemption, list(gate.get('errors', []))):
            reasons = reasons + ['GATE_CHANGED']
        reasons = eg.waived(exemption, reasons)
        if reasons: return {'status':'HOLD','errors':reasons}
        # Recheck reservations under the same lock: issued receipts do not reserve yet.
        spent = effective_spend(ledger, receipt['family'], receipt['permission'], experiment_id)
        p = x['execution_protocol']; hours = receipt['requested_hours']
        identity = eg.dispatch_arm(manifest)
        mine = [e for e in spent if e['experiment_id'] == experiment_id]
        reissue = receipt.get('reissue')
        if any(e.get('arm') == identity for e in mine):
            if not isinstance(reissue, dict):
                block = eg.waived(exemption, ['EXECUTION_ALREADY_DISPATCHED'])
                if block: return {'status':'HOLD','errors':block}
            auth = eg.reissue_authorization(x)
            # The envelope that backed this receipt must still be the one on record; a
            # replacement is a new human decision, not a way to refresh an old quota.
            if auth is None or eo.digest(auth) != reissue.get('authorization_digest'):
                return {'status':'HOLD','errors':['REISSUE_NOT_AUTHORIZED: authorization changed after issue']}
            problems = eg.waived(exemption, eg.reissue_problems(auth, experiment_id, identity, hours, ledger, now, exclude=receipt['id']))
            if problems: return {'status':'HOLD','errors':problems}
        if (identity is None and any(e.get('arm') is not None for e in mine)) \
                or (identity is not None and any(e.get('arm') is None for e in mine)):
            block = eg.waived(exemption, ['EXECUTION_IDENTITY_AMBIGUOUS'])
            if block: return {'status':'HOLD','errors':block}
        # B2 裁定：先在**资源预算闸门之前**校验人工授权。授权只可解除"预算/资源"限制，
        # 绝不越过证据、完整性、预注册与执行资格门禁（那些检查在本函数与 PEIG 中位于此处之前/之外）。
        exception_ok = bool(receipt['human_exception']) and now < receipt['human_exception']['expires_at']
        if receipt['human_exception'] and not exception_ok:
            return {'status':'HOLD','errors':['EXPIRED_HUMAN_EXCEPTION']}
        if exception_ok:
            budget_gate = None
        elif receipt['permission'] == 'PILOT_ONLY':
            if len(spent) >= min(p['pilot']['max_runs'],ledger.policy['max_pilot_runs']) or sum(e['hours'] for e in spent) + hours > min(p['pilot']['max_hours'],ledger.policy['max_pilot_hours']):
                block = eg.waived(exemption, ['PILOT_BUDGET_EXHAUSTED'])
                if block: return {'status':'HOLD','errors':block}
        else:
            caps = [e['budget_hours'] for e in ledger.events if e.get('kind') == 'issue' and e['receipt']['permission'] == 'PASS'
                    and (e.get('family') == receipt['family'] or (e['receipt'].get('binding') or {}).get('experiment_id') == experiment_id)]
            cap = min(caps)
            auth = eg.reissue_authorization(x)
            if auth is not None and eg.reissue_scope_ok(auth, identity) and auth['expires_at'] > now:
                usage = eg.reissue_usage(ledger, experiment_id, None, now, exclude=receipt['id'])
                cap += max(0, auth['max_extra_hours'] - usage['hours'])
            if sum(e['hours'] for e in spent) + hours > cap:
                block = eg.waived(exemption, ['FORMAL_BUDGET_EXHAUSTED'])
                if block: return {'status':'HOLD','errors':block}
        if not execute:
            # Preview: every gate above has been re-checked under the lock and nothing is
            # consumed, so it cannot burn GPU hours, pilot runs or the single-use receipt.
            # What it *does* prove about launchability is limited: argv[0] resolves and is
            # executable, cwd is enterable, argument files are readable (see `launch_probe`).
            # It does NOT start the command, so it cannot promise the run will proceed.
            return {'status':'PASS','errors':[],'dry_run':True,'preview':True,'consumed':False,
                    'command_started':False,'receipt_id':receipt['id'],
                    'launch_probe':launch_probe(manifest),
                    'execution_record':{'receipt':receipt,'launch_seal':None,'dry_run':True},
                    'would_execute':{'argv':list(manifest['argv']),'cwd':manifest['cwd'],
                                     'gpu_devices':list(manifest['gpu_devices']),
                                     'requested_hours':hours,'permission':receipt['permission'],
                                     'family':receipt['family']},
                    'budget':{'spent_runs':len(spent),'spent_hours':sum(e['hours'] for e in spent)}}
        # Real execution consumes atomically before the external command can start (no double launch).
        consumption = ledger.append({'kind':'consume','family':receipt['family'],'receipt_id':receipt['id'], 'experiment_id':experiment_id,
                       'arm':identity,'permission':receipt['permission'],'hours':hours,'dry_run':False,'timestamp':now,
                       'reissue_digest':(reissue or {}).get('authorization_digest'),'reissue_of':(reissue or {}).get('prior_receipt_id')})
    execution_record = {'receipt':receipt, 'launch_seal':consumption['seal'], 'dry_run':False}
    if identity is not None: execution_record['arm'] = identity
    # Invoke only after atomic consumption. No retries or implicit detached jobs.
    try:
        log_path = ledger.directory / ('run-' + receipt['id'] + '.log')
        environment = dict(os.environ); environment.update(manifest['env']); environment['CUDA_VISIBLE_DEVICES']=','.join(manifest['gpu_devices'])
        with log_path.open('x',encoding='utf-8') as log:
            completed = subprocess.run(manifest['argv'], cwd=manifest['cwd'], env=environment, timeout=hours*3600/len(manifest['gpu_devices']), stdout=log, stderr=subprocess.STDOUT, check=False)
        return {'status':'PASS' if completed.returncode == 0 else 'FAIL','errors':[] if completed.returncode == 0 else ['EXECUTION_FAILED'],'returncode':completed.returncode,'log_path':str(log_path),'receipt_id':receipt['id'], 'execution_record':execution_record}
    except (PermissionError, FileNotFoundError, NotADirectoryError) as exc:
        # A4: the OS refused to start the command (exec-time failure); B1: such a run never
        # started, so it must not consume the budget. The refund is written **inside the lock**
        # and against a freshly re-read chain: appending it outside the lock used the stale
        # `self.events` from the previous critical section and corrupted the hash chain when
        # another writer had appended in between (reproduced: LEDGER_TAMPERED afterwards).
        refunded, refund = False, None
        with ledger.locked():
            consume = [e for e in ledger.events
                       if e.get('kind') == 'consume' and e.get('receipt_id') == receipt['id']
                       and e.get('dry_run') is False]
            already = [e for e in ledger.events if e.get('kind') == 'launch_failed'
                       and e.get('receipt_id') == receipt['id']]
            binding_ok = bool(consume) and not already \
                and consume[-1].get('family') == receipt['family'] \
                and consume[-1].get('permission') == receipt['permission'] \
                and consume[-1].get('hours') == hours \
                and consume[-1].get('experiment_id') == experiment_id
            if binding_ok:
                refund = ledger.append({'kind':'launch_failed','family':receipt['family'],
                                        'receipt_id':receipt['id'],
                                        'experiment_id':experiment_id,
                                        'permission':receipt['permission'],'hours':hours,
                                        'timestamp':now,'reason':type(exc).__name__,
                                        'consume_seal':consume[-1]['seal']})
                refunded = True
        return {'status':'FAIL','errors':['LAUNCH_FAILED: '+type(exc).__name__+': '+str(exc)],
                'receipt_id':receipt['id'],'execution_record':execution_record,
                'budget_refunded':refunded,
                'refund_seal':refund['seal'] if refund else None,
                'note': ('命令未启动：收据已消费（防双发），预算已按 launch_failed 事件退还'
                         if refunded else
                         '命令未启动：但没有可绑定的消费事件（或已退还过），本次不退款')}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'status':'FAIL','errors':['EXECUTION_FAILED: '+str(exc)],'receipt_id':receipt['id'], 'execution_record':execution_record}


def verify_result_execution(state, ledger, experiment_id=None):
    """Ledger-authenticated provenance for managed executions.

    Scope: when `experiment_id` is given, only that experiment is checked, so a legacy gap
    in one experiment cannot block applying another experiment's result. Records marked
    `provenance: legacy_unverified` are skipped -- but only when the ledger has no event for
    their receipt at all; a mark that contradicts the ledger is forged.
    """
    errors = []
    with ledger.locked():
        for x in state['experiments']:
            if experiment_id is not None and x['id'] != experiment_id: continue
            if not x.get('execution_protocol'): continue
            records, shape = eg.execution_records(x)
            errors.extend(x['id'] + ': ' + e for e in shape)
            if x['status'] in ('done','failed') and not records:
                errors.append(x['id'] + ': missing execution record'); continue
            # A running experiment may carry no record yet: provenance is required where
            # evidence is produced (done/failed), not merely because a dispatch was issued.
            receipt_ids = {(r.get('receipt') or {}).get('id') for r in records
                           if isinstance(r, dict) and isinstance(r.get('receipt'), dict)}
            for record in records:
                receipt = record.get('receipt') if isinstance(record, dict) else None
                if not isinstance(record,dict) or set(record) - {'arm','provenance'} != {'receipt','launch_seal','dry_run'} or not isinstance(receipt,dict) or not receipt.get('id'):
                    errors.append(x['id'] + ': missing execution record'); continue
                touched = any(e.get('kind') in ('issue','consume') and (e.get('receipt_id') == receipt['id'] or (e.get('receipt') or {}).get('id') == receipt['id']) for e in ledger.events)
                if record.get('provenance') == 'legacy_unverified':
                    # A gap the operator explicitly quarantined: it may stay in the record for
                    # history, but it can never authenticate a result and never blocks others.
                    if touched: errors.append(x['id'] + ': legacy mark contradicts the ledger')
                    elif experiment_id is not None: errors.append(x['id'] + ': a quarantined record cannot back a new result')
                    continue
                if record.get('provenance') not in (None, 'managed'):
                    errors.append(x['id'] + ': unknown provenance label'); continue
                issued = any(e.get('kind') == 'issue' and e['receipt'] == receipt for e in ledger.events)
                consumed = any(e.get('kind') == 'consume' and e['receipt_id'] == receipt['id'] and e['seal'] == record['launch_seal'] and e['experiment_id'] == x['id'] and e['dry_run'] is False for e in ledger.events)
                if not issued or not consumed or record['dry_run'] is not False: errors.append(x['id'] + ': unexecuted or forged execution provenance')
                # A repeated dispatch must not replace the run it repeats. If the earlier
                # segment produced a record, that record has to stay; if the machine died
                # after consuming the receipt, the ledger shows it and the segment is
                # legitimately abandoned (no result existed to keep).
                reissue = receipt.get('reissue')
                if isinstance(reissue, dict):
                    prior = reissue.get('prior_receipt_id')
                    if prior not in receipt_ids and not any(e.get('kind') == 'consume' and e.get('receipt_id') == prior and e.get('experiment_id') == x['id'] for e in ledger.events):
                        errors.append(x['id'] + ': replica names a dispatch that was never consumed')
    return errors
def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest='command',required=True)
    for command in ('issue','run','diagnose','scheduler-check'):
        p=sub.add_parser(command);p.add_argument('--state',type=Path,required=True)
        if command in ('issue','run'): p.add_argument('--experiment',required=True);p.add_argument('--manifest',type=Path,required=True);p.add_argument('--scheduler',type=Path,required=True)
        if command in ('issue','run','diagnose'): p.add_argument('--ledger',type=Path);p.add_argument('--policy',type=Path)
        if command == 'issue': p.add_argument('--output',type=Path,required=True)
        if command == 'run': p.add_argument('--receipt',type=Path,required=True);p.add_argument('--execute',action='store_true')
        if command == 'diagnose': p.add_argument('--diagnostic',type=Path,required=True)
        if command == 'scheduler-check': p.add_argument('--scheduler',type=Path,required=True)
    args=parser.parse_args(argv)
    def read(path): return json.loads(path.read_text(encoding='utf-8'))
    _guard=None
    try:
        state=read(args.state)
        # v2.1.0 storage gate: managed execution is formal research — a legacy-only
        # project must migrate its control root first (scheduler-check stays read-only).
        if args.command in ('issue','run'):
            import rlp_paths as _rlp
            try:
                _project=_rlp.project_root_from_state(Path(args.state).expanduser().resolve())
            except _rlp.LayoutError:
                _project=None   # bare fixture layout: not a real project, nothing to gate
            _report=_rlp.runtime_status(_project) if _project else {'status':_rlp.RUNTIME_STATUS_NEW_PROJECT,'reason':None}
            if _report['status']==_rlp.RUNTIME_STATUS_AMBIGUOUS: raise _rlp.AmbiguousStorageRoot(_report['reason'])
            if _report['status']==_rlp.RUNTIME_STATUS_MIGRATION_REQUIRED: raise _rlp.MigrationRequired(_report['reason'])
            if _report['status']==_rlp.RUNTIME_STATUS_INVALID: raise _rlp.InvalidStorageRoot(_report['reason'])
            # cooperative maintenance lock: managed execution is a control-plane write
            # (bare fixture layouts have no project root and no control root to guard)
            if _project is not None:
                _guard=_rlp.maintenance_guard(_project); _guard.__enter__()
        if args.command == 'scheduler-check': result=eg.scheduler_check(state,read(args.scheduler))
        else:
            ledger=Ledger(args.ledger or args.state.parent/'.execution',read(args.policy) if args.policy else None)
            if args.command == 'diagnose': result=diagnose(state,read(args.diagnostic),ledger)
            elif args.command == 'issue':
                if args.output.exists(): raise ValueError('Receipt output exists; choose a new path')
                result=issue(state,args.experiment,read(args.manifest),ledger,scheduler=read(args.scheduler),state_path=args.state)
                if 'receipt' in result: write_new(args.output,result.pop('receipt'));result['receipt_path']=str(args.output)
            else: result=run(state,args.experiment,read(args.manifest),read(args.receipt),ledger,args.execute,scheduler=read(args.scheduler),state_path=args.state)
    except (OSError,UnicodeError,ValueError,TypeError,KeyError,AttributeError) as exc:
        result={'status':'INVALID','errors':[str(exc)]}
    except Exception as exc:
        if type(exc).__name__ == 'MaintenanceInProgress':
            result={'status':'INVALID','errors':[str(exc)]}
        else:
            raise
    finally:
        if _guard is not None:
            try: _guard.__exit__(None, None, None)
            except Exception: pass
    print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    return 0 if result['status'] in ('PASS','PILOT_ONLY') else 4 if result['status']=='INVALID' else 3


if __name__ == '__main__': raise SystemExit(main())
