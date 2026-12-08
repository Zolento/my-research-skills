"""PEIG/AALG counterexamples and CT→MRI end-to-end mocked dispatch; no GPU training."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import evidence_outcome as eo
import execution_gate as eg
import experiment_execute as ex
import state_check as sc
from test_evidence_outcome import audit_for, memory

ROOT = eg.ROOT


def fixture():
    return json.loads((ROOT/'examples/preflight-identifiability/ct-mri.json').read_text(encoding='utf-8'))


def reviewed(s):
    p=s['experiments'][-1]['execution_protocol'];p['scientific_review']['design_digest']=eg.review_digest(p)


def diagnostic(s):
    d=json.loads((ROOT/'templates/diagnostic-protocol.template.json').read_text())
    d['experiment_id']=s['experiments'][-1]['id'];d['scientific_review']['status']='PASS'
    d['scientific_review']['design_digest']=eg.diagnostic_digest(d,s)
    return d


def resources(s, directory, hours=None, arm=None):
    root=Path(directory);x=s['experiments'][-1];p=x['execution_protocol']
    files={'code':('mock_train.py','raise RuntimeError("test command must never be invoked")\n'),
           'config':('config.json',json.dumps({'execution_design':ex.config_binding(p)})),
           'data_split':('split.json',json.dumps({'data_split':x['data_split']})),
           'preregistration':('prereg.json',json.dumps(x['preregistration']))}
    for _,(name,content) in files.items(): (root/name).write_text(content)
    manifest = dict(schema='execution-manifest@1',argv=['python3','mock_train.py'],cwd=str(root),env={},
                gpu_devices=['0'],requested_hours=hours or (p['budget_hours'] if p['mode']=='formal' else p['pilot']['max_hours']),
                files=[dict(kind=k,path=v[0]) for k,v in files.items()])
    if arm: manifest['arm'] = arm
    p['scientific_review']['execution_digest']=ex.execution_review_digest(s,x,manifest)
    return manifest


def scheduler_for(s):
    records=[]
    for x in s['experiments']:
        if x['status']=='done' and x.get('outcome_analysis'):
            delta,rating=eg.actual_eig(x['outcome_analysis'])
            records.append(dict(experiment=x['id'],predicted_information_gain='high',observed_delta=delta,actual_information_gain=rating))
    return dict(state_version=s['state_version'],next_actions=[],eig_calibration=dict(records=records))


def issue(s,x,m,ledger,**kwargs):
    return ex.issue(s,x,m,ledger,scheduler=scheduler_for(s),**kwargs)


def managed_run(s,x,m,receipt,ledger,**kwargs):
    return ex.run(s,x,m,receipt,ledger,scheduler=scheduler_for(s),**kwargs)



def write_training_report(root, selection="full_val_gt", csm="dataset_stored",
                          name="docs/dev/training-report-2026-11-20.md"):
    """训练前报告必须是真实文件，内容与绑定配置描述同一套设置（P1-4）。"""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# 训练前报告\n\n"
        f"- 选模协议：{selection}\n- CSM 模式：{csm}\n"
        "- 优化器 AdamW；学习率 3e-3；预算 32 step\n", encoding="utf-8")
    return name


def full_report(**overrides):
    """Contract v1.0 §10 要求的训练前报告字段（含两种合法选模模式）。"""
    report = {
        "budget": "32 optimizer steps",
        "learning_rate": "3e-3, warmup 3000, StepLR gamma 0.8",
        "optimizer": "Adam, weight_decay=0",
        "input": "[B,C,H,W] complex k-space, per-slice column mask",
        "output": "[B,H,W] complex image",
        "mask": "per-slice; 2D Cartesian column (W) sampling, ACS 4x4",
        "csm": {"mode": "dataset_stored", "source": "csmslice field in dataset",
                "sample_identity": "subject/volume/slice/acquisition"},
        "normalization": "measurement-only training; GT RMS paired evaluation",
        "checkpoint": "best_val + latest",
        "report_ref": "docs/dev/training-report-2026-11-20.md",
        "selection": "full_val_gt",
        "best_val_metric": "complex_NMSE",
    }
    report.update(overrides)
    return report


class PEIGTests(unittest.TestCase):
    def setUp(self): self.s=fixture()['state'];self.x=self.s['experiments'][-1];self.p=self.x['execution_protocol']
    def gate(self): return eg.peig(self.s,self.x['id'])
    def reject(self,code):
        g=self.gate();self.assertEqual(g['status'],'HOLD',g);self.assertTrue(any(code in e for e in g['errors']),g)

    def test_fair_comparison_pass(self): self.assertEqual(self.gate()['status'],'PASS',self.gate());self.assertTrue(sc.check_state(self.s).ok)
    def test_critical_capacity_no_control(self): self.p['risk_controls'][0]['comparison_ids']=[];reviewed(self.s);self.reject('MISSING_RISK_CONTROL')
    def test_child_claim_keeps_own_and_ancestor_risks(self):
        child=copy.deepcopy(self.s['claims'][0]);child.update(id='C-child',parent='C1');self.s['claims'].append(child)
        self.x['claim_targeted']=['C-child'];self.p['claims']=['C-child']
        attack=copy.deepcopy(self.s['assurance'][0]);attack.update(id='child-risk',target='C-child');self.s['assurance'].append(attack)
        reviewed(self.s);self.reject('RISK_TRACEABILITY')
        control=copy.deepcopy(self.p['risk_controls'][0]);control['risk_id']='child-risk';self.p['risk_controls'].append(control)
        reviewed(self.s);self.assertEqual(self.gate()['status'],'PASS',self.gate())
    def test_competing_hypothesis_risk_cannot_disappear(self):
        attack=copy.deepcopy(self.s['assurance'][0]);attack.update(id='competitor-risk',target='H2');self.s['assurance'].append(attack)
        reviewed(self.s);self.reject('RISK_TRACEABILITY')
    def test_control_id_does_not_resolve_missing_comparison(self): self.p['risk_controls'][0]['comparison_ids']=['fake'];reviewed(self.s);self.reject('MISSING_RISK_CONTROL')
    def test_psi_added_capacity_not_controlled(self): self.p['arms'][0]['trainable_parameters']*=2;reviewed(self.s);self.reject('INEFFECTIVE_RISK_CONTROL')
    def test_omitted_capacity_attack_is_not_ignored(self): self.s['assurance']=[];self.p['risk_controls']=[];self.p['arms'][0]['trainable_parameters']*=2;reviewed(self.s);self.reject('UNREGISTERED_CAPACITY_RISK')
    def test_capacity_extra_with_valid_matched_control_passes(self):
        baseline=copy.deepcopy(self.p['arms'][1]);baseline.update(id='original-baseline',role='baseline',trainable_parameters=512)
        self.p['arms'].append(baseline);self.p['budget_hours']=3;reviewed(self.s)
        self.assertEqual(self.gate()['status'],'PASS',self.gate())
    def test_unfrozen_dose(self): self.p['intervention']['frozen']=False;reviewed(self.s);self.reject('UNFROZEN_DOSE')
    def test_unobservable_dose(self): self.p['intervention']['observable']='';self.reject('empty text')
    def test_asymmetric_tuning(self): self.p['arms'][0]['optimization']['tuning_trials']=5;reviewed(self.s);self.reject('UNFAIR_BUDGET')
    def test_optimization_diagnostic_missing(self): self.p['arms'][0]['optimization']['diagnostics']=[];self.reject('too few items')
    def test_missing_preregistration(self): self.x['preregistration']=None;self.reject('MISSING_PREREGISTRATION')
    def test_comparison_no_distinct_decision(self):
        for v in self.p['comparisons'][0]['predictions']:v['decision']='CONTINUE'
        reviewed(self.s);self.reject('research decisions')
    def test_unidentified_is_finite_hold(self):
        self.p['risk_controls'][0]['disposition']='UNIDENTIFIABLE';reviewed(self.s);self.reject('UNIDENTIFIABLE')
        self.assertNotIn('followups',self.gate())
    def test_scientific_disagreement_finite_hold(self): self.p['scientific_review']['status']='UNKNOWN';self.reject('SCIENTIFIC_REVIEW')
    def test_scope_limit_requires_real_repair(self): self.p['risk_controls'][0]['disposition']='SCOPE_LIMIT';reviewed(self.s);self.reject('INVALID_SCOPE_LIMIT')
    def test_scope_limit_real_r10(self):
        control=self.p['risk_controls'][0];control.update(disposition='SCOPE_LIMIT',limited_scope=self.s['claims'][0]['scope'],excluded_scope='general MRI mechanisms',repair_index=0)
        self.s['repairs'].append(dict(flaw='No broad mechanism identification',disposition='NARROW_SCOPE',state_delta='Keep only fixed patient scope',closure='ACCEPTED_LIMITATION',targets=['C1']))
        reviewed(self.s);self.assertEqual(self.gate()['status'],'PASS',self.gate())
    def test_legacy_readable_not_grandfathered(self):
        self.x.pop('execution_protocol');self.assertTrue(sc.check_state(self.s).ok);self.reject('MISSING_PROTOCOL')
    def test_pilot_has_prospective_checks(self): self.p['mode']='pilot';reviewed(self.s);self.assertEqual(self.gate()['status'],'PILOT_ONLY')
    def test_pilot_missing_prospective_goal(self): self.p['mode']='pilot';self.p['pilot']['goal']='';self.reject('empty text')
    def test_pure_exploration_remains_available(self):
        self.x.update(stage='X1',claim_targeted=[],hypothesis_targeted=[]);self.p.update(mode='exploratory',claims=[],competitors=[],risk_controls=[],arms=[],comparisons=[])
        self.assertEqual(self.gate()['status'],'PILOT_ONLY',self.gate())
    def test_x2_calibration_does_not_confirm(self):
        self.x.update(stage='X2',claim_targeted=[],hypothesis_targeted=[]);self.p.update(mode='calibration',claims=[],risk_controls=[])
        self.assertEqual(self.gate()['status'],'PILOT_ONLY',self.gate())
    def test_templates_schema_parity(self):
        for name in ('preflight-protocol','diagnostic-protocol','execution-manifest'):
            value=json.loads((ROOT/'templates'/f'{name}.template.json').read_text());self.assertEqual(eg.schema_errors(value,f'{name}.schema.json'),[])
    def test_additive_state_shape_nonzero(self): self.p['arms'][0]['optimization']['lr']='high';r=sc.check_state(self.s);self.assertFalse(r.ok);self.assertIn('EX1',[v.rule for v in r.outcome])


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.s=fixture()['state'];self.x=self.s['experiments'][-1];self.manifest=resources(self.s,self.root);self.ledger=ex.Ledger(self.root/'ledger')
    def issue(self,now=100): return issue(self.s,self.x['id'],self.manifest,self.ledger,now=now)
    def dispatch(self,r,**kwargs): return managed_run(self.s,self.x['id'],self.manifest,r,self.ledger,now=101,**kwargs)
    def test_pass_dry_run_never_invokes_gpu(self):
        result=self.issue();self.assertEqual(result['status'],'PASS',result)
        with patch.object(ex.subprocess,'run') as invoke:
            result=self.dispatch(result['receipt']);self.assertEqual(result['status'],'PASS',result);invoke.assert_not_called()
        self.assertTrue(result['dry_run']);self.assertFalse(result['command_started'])
    def test_mock_dispatch_consumes_receipt(self):
        r=self.issue()['receipt']
        with patch.object(ex.subprocess,'run',return_value=subprocess.CompletedProcess([],0)) as invoke:
            result=self.dispatch(r,execute=True);self.assertEqual(result['status'],'PASS',result);invoke.assert_called_once()
        self.assertEqual(self.dispatch(r)['errors'],['UNKNOWN_OR_USED_RECEIPT'])
    def test_config_mismatch_before_issue(self):
        (self.root/'config.json').write_text('{}');self.assertEqual(self.issue()['status'],'HOLD')
    def test_modified_config_after_issue(self):
        r=self.issue()['receipt'];(self.root/'config.json').write_text(json.dumps({'execution_design':ex.config_binding(self.x['execution_protocol']),'silent_lr':1}))
        self.assertEqual(self.dispatch(r)['errors'],['RECEIPT_CONTENT_MISMATCH'])
    def test_modified_code_or_split_rejected(self):
        for name in ('mock_train.py','split.json'):
            with self.subTest(name=name):
                resources(self.s,self.root);r=self.issue()['receipt'];p=self.root/name;p.write_text(p.read_text()+'\n')
                self.assertEqual(self.dispatch(r)['errors'],['RECEIPT_CONTENT_MISMATCH'])
    def test_protocol_or_prereg_modified_after_receipt(self):
        r=self.issue()['receipt'];self.x['preregistration']['outcomes'][0]['observation']='Retrofitted result';resources(self.s,self.root)
        self.assertEqual(self.dispatch(r)['errors'],['RECEIPT_CONTENT_MISMATCH'])
    def test_manual_pass_forgery(self):
        r=self.issue()['receipt'];r['permission']='PILOT_ONLY';self.assertEqual(self.dispatch(r)['errors'],['FORGED_RECEIPT'])
    def test_receipt_expiry(self):
        r=self.issue()['receipt'];out=managed_run(self.s,self.x['id'],self.manifest,r,self.ledger,now=r['expires_at']);self.assertEqual(out['errors'],['EXPIRED_RECEIPT'])
    def test_single_use_parallel_issued_receipts(self):
        """Budget covers one real execution: the second receipt for the same arm is refused.

        Rewritten after the preview fix: the old expectation relied on a *dry run* consuming the
        formal budget. Consumption is now exercised by a real (mocked) execution, so the invariant
        is stronger, not weaker.
        """
        first=self.issue()['receipt'];second=self.issue()['receipt']
        with patch.object(ex.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            self.assertEqual(self.dispatch(first,execute=True)['status'],'PASS')
        self.assertEqual(self.dispatch(second,execute=True)['errors'],['EXECUTION_ALREADY_DISPATCHED'])
    def test_pilot_budget_cannot_reset_by_seed_id(self):
        self.x['execution_protocol']['mode']='pilot';self.manifest=resources(self.s,self.root,arm='Psi')
        r=self.issue();self.assertEqual(r['status'],'PILOT_ONLY',r)
        with patch.object(ex.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            self.assertEqual(self.dispatch(r['receipt'],execute=True)['status'],'PASS')
        self.x.update(id='X200',seed=1);self.s['assurance'][0]['discriminating_test']='X200';self.assertEqual(self.issue()['errors'],['PILOT_BUDGET_EXHAUSTED'])
    def test_preflight_card_loop_finishes_at_configured_limit(self):
        self.x['execution_protocol']['risk_controls'][0]['comparison_ids']=[]
        for i in range(3):
            self.x['id']='X'+str(20+i);self.x['execution_protocol']['conditions']['redesign']='Reworded scope '+str(i);self.assertEqual(self.issue()['status'],'HOLD')
        self.x['execution_protocol']['risk_controls'][0]['comparison_ids']=['CMP-capacity'];reviewed(self.s);self.manifest=resources(self.s,self.root)
        out=self.issue();self.assertEqual(out['status'],'HOLD');self.assertIn('PREFLIGHT_REVISION_LIMIT',out['errors'][0])
    def test_preflight_revision_limit_is_per_dispatch_identity(self):
        # Arms of one protocol share the family; a flaky arm must not exhaust its siblings.
        self.x['execution_protocol']['risk_controls'][0]['comparison_ids']=[]
        for _ in range(3):
            self.manifest=resources(self.s,self.root,arm='A');self.assertEqual(self.issue()['status'],'HOLD')
        self.manifest=resources(self.s,self.root,arm='A')
        self.assertIn('PREFLIGHT_REVISION_LIMIT',self.issue()['errors'][0])
        self.manifest=resources(self.s,self.root,arm='B')
        self.assertNotIn('PREFLIGHT_REVISION_LIMIT',' '.join(self.issue()['errors']))
    def test_new_evidence_reopens_preflight(self):
        self.x['execution_protocol']['risk_controls'][0]['comparison_ids']=[]
        for _ in range(3): self.issue()
        self.s['evidence'].append(dict(id='E99',kind='observation',supports=[],contradicts=[],strength='weak',scope=self.s['claims'][0]['scope'],epistemic_status='Observed',source_ref='New measured dose log',verification_tier='T2',depends_on=[],validity=dict(status='valid',reason='Actual independent measurement',since_state_version=0)))
        self.s['evidence'][-1]['diagnostic_observation']=dict(kind='metric',location='dose.json',content='New independent gradient dose 0.2',digest=eo.digest('New independent gradient dose 0.2'))
        self.x['execution_protocol']['risk_controls'][0]['comparison_ids']=['CMP-capacity'];reviewed(self.s);self.manifest=resources(self.s,self.root)
        self.assertEqual(self.issue()['status'],'PASS')
    def test_new_evidence_cannot_reset_spent_budget(self):
        # family_key contains the evidence snapshot; a budget filtered only by family would
        # forget every hour already spent the moment a result is recorded.
        self.x['execution_protocol']['mode']='pilot';self.manifest=resources(self.s,self.root,arm='Psi')
        r=self.issue();self.assertEqual(r['status'],'PILOT_ONLY',r)
        with patch.object(ex.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            self.assertEqual(self.dispatch(r['receipt'],execute=True)['status'],'PASS')
        self.s['evidence'].append(dict(id='E99',kind='observation',supports=[],contradicts=[],strength='weak',scope=self.s['claims'][0]['scope'],epistemic_status='Observed',source_ref='New measured dose log',verification_tier='T2',depends_on=[],validity=dict(status='valid',reason='Actual independent measurement',since_state_version=0)))
        self.s['evidence'][-1]['diagnostic_observation']=dict(kind='metric',location='dose.json',content='New independent gradient dose 0.2',digest=eo.digest('New independent gradient dose 0.2'))
        reviewed(self.s);self.manifest=resources(self.s,self.root,arm='matched')
        out=self.issue()
        self.assertTrue(any('PILOT_BUDGET_EXHAUSTED' in e for e in out['errors']),out)
    def test_human_exception_is_only_bounded_pilot(self):
        p=self.x['execution_protocol'];p['human_exception']=dict(reviewer='Human',reason='Finite exploratory check',scope=self.x['data_split'],expires_at=200,max_hours=0.1)
        reviewed(self.s);self.assertEqual(self.issue()['status'],'HOLD')
        p['mode']='pilot';self.manifest=resources(self.s,self.root);self.assertEqual(self.issue()['status'],'PILOT_ONLY')
    def test_policy_cannot_be_weakened(self):
        self.issue();policy=dict(eg.DEFAULT_POLICY,max_preflight_revisions=99)
        with self.assertRaisesRegex(ValueError,'FROZEN_POLICY'): issue(self.s,self.x['id'],self.manifest,ex.Ledger(self.root/'ledger',policy))
    def test_tampered_ledger_rejected(self):
        self.issue();p=self.root/'ledger/events.jsonl';p.write_text(p.read_text().replace('"max_preflight_revisions":3','"max_preflight_revisions":99'))
        with self.assertRaisesRegex(ValueError,'LEDGER_TAMPERED'): self.issue()
    def test_formal_revision_limit_allows_one_bounded_pilot(self):
        p=self.x['execution_protocol'];p['risk_controls'][0]['disposition']='UNIDENTIFIABLE'
        for _ in range(3): self.issue()
        p['mode']='pilot';self.manifest=resources(self.s,self.root)
        result=self.issue();self.assertEqual(result['status'],'PILOT_ONLY',result)
        with patch.object(ex.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            self.assertEqual(self.dispatch(result['receipt'],execute=True)['status'],'PASS')
        self.assertEqual(self.issue()['status'],'HOLD')
    def test_failed_pilot_card_edits_are_also_finite(self):
        p=self.x['execution_protocol'];p['mode']='pilot';p['pilot']['goal']=''
        for _ in range(3): self.assertEqual(self.issue()['status'],'HOLD')
        p['pilot']['goal']='Fix dose calibration';self.manifest=resources(self.s,self.root)
        self.assertTrue(any('PREFLIGHT_REVISION_LIMIT' in e for e in self.issue()['errors']))
    def test_added_risk_or_hypothesis_id_cannot_reset_preflight(self):
        p=self.x['execution_protocol'];p['risk_controls'][0]['comparison_ids']=[]
        for _ in range(3): self.issue()
        p['risk_controls'][0]['comparison_ids']=['CMP-capacity']
        self.x['hypothesis_targeted']=['H3'];p['competitors']=['H3','H2'];p['comparisons'][0]['predictions'][0]['hypothesis_id']='H3'
        new=copy.deepcopy(self.s['assurance'][0]);new.update(id='new-risk',risk_type='intervention');self.s['assurance'].append(new)
        rc=copy.deepcopy(p['risk_controls'][0]);rc['risk_id']='new-risk';p['risk_controls'].append(rc);reviewed(self.s);self.manifest=resources(self.s,self.root)
        self.assertTrue(any('PREFLIGHT_REVISION_LIMIT' in e for e in self.issue()['errors']))
    def test_command_different_from_review_rejected(self):
        self.manifest['argv'].append('--lr=100')
        self.assertTrue(any('EXECUTION_REVIEW_MISMATCH' in e for e in self.issue()['errors']))
    def test_changed_scientific_claim_requires_new_execution_review(self):
        self.s['claims'][0]['statement']='Unreviewed universal MRI mechanism claim'
        self.assertTrue(any('EXECUTION_REVIEW_MISMATCH' in e for e in self.issue()['errors']))
    def test_deleted_ledger_tail_fails_closed(self):
        self.issue();path=self.root/'ledger/events.jsonl';path.write_text(path.read_text().splitlines()[0]+'\n')
        with self.assertRaisesRegex(ValueError,'LEDGER_TRUNCATED'): self.issue()
    def test_stale_scheduler_denies_issue(self):
        scheduler=scheduler_for(self.s);scheduler['state_version']=999
        result=ex.issue(self.s,self.x['id'],self.manifest,self.ledger,scheduler=scheduler)
        self.assertEqual(result['status'],'HOLD');self.assertTrue(any('SCHEDULER_GATE' in e for e in result['errors']))
    def test_scheduler_mutated_after_issue_denies_run(self):
        r=self.issue()['receipt'];scheduler=scheduler_for(self.s);scheduler['next_actions']=[dict(action='R12',type='narrative',target='C1',eig='low',cost='low')]
        result=ex.run(self.s,self.x['id'],self.manifest,r,self.ledger,now=101,scheduler=scheduler)
        self.assertEqual(result['errors'],['SCHEDULER_RECEIPT_MISMATCH'])
    def test_mri_bootstrap_and_managed_training(self):
        state_path = self.root / ".research-lifecycle-protocol/routes/R001/research-state.json"
        state_path.parent.mkdir(parents=True)
        manifest_path = self.root / "manifest.json"
        manifest_path.write_text(json.dumps(self.manifest))
        scheduler_path = self.root / "scheduler.json"
        scheduler_path.write_text(json.dumps(scheduler_for(self.s)))
        receipt_path = self.root / "receipt.json"

        def launch(command, *args):
            proc = subprocess.run([
                sys.executable, str(ROOT / "scripts/experiment_execute.py"), command,
                "--state", str(state_path), "--experiment", self.x["id"],
                "--manifest", str(manifest_path), "--scheduler", str(scheduler_path),
                "--ledger", str(self.root / "ledger"), *args,
            ], capture_output=True, text=True)
            return proc.returncode, json.loads(proc.stdout)

        agents = self.root / "AGENTS.md"
        agents.write_text("# Existing project instructions\n")
        write_training_report(self.root)
        sync = [sys.executable, str(ROOT / "scripts/mri_training.py"), "sync-agents", str(self.root)]
        subprocess.run(sync, capture_output=True, check=True)
        original = agents.read_bytes()
        self.assertTrue(original.startswith(b"# Existing project instructions"))
        subprocess.run(sync, capture_output=True, check=True)
        self.assertEqual(agents.read_bytes(), original)

        state_path.write_text(json.dumps(self.s))
        code, result = launch("issue", "--output", str(receipt_path))
        self.assertEqual(code, 3, result)
        self.assertIn("MRI_TRAINING_REPORT", result["errors"][0])
        self.assertFalse(receipt_path.exists())

        config_path = self.root / "config.json"
        config = json.loads(config_path.read_text())
        config["mri_training"] = full_report()
        config_path.write_text(json.dumps(config))
        protocol = self.x["execution_protocol"]
        protocol["scientific_review"]["execution_digest"] = ex.execution_review_digest(
            self.s, self.x, self.manifest
        )
        state_path.write_text(json.dumps(self.s))

        domain = state_path.parent / "domain/mri-reconstruction.json"
        domain.parent.mkdir()
        domain.write_text(json.dumps({
            "gt": {"available": False, "usage": "none"},
            "model_selection": {"protocol": "omega_val_only", "uses_gt": False},
        }))
        code, result = launch("issue", "--output", str(receipt_path))
        self.assertEqual(code, 3, result)
        self.assertIn("MRI_TRAINING_GT", result["errors"][0])
        self.assertFalse(receipt_path.exists())

        profile = {
            "gt": {"available": True, "usage": "validation_only"},
            "model_selection": {
                "protocol": "full_val_gt", "uses_gt": True, "uses_loss_measurements": False,
            },
        }
        domain.write_text(json.dumps(profile))
        code, result = launch("issue", "--output", str(receipt_path))
        self.assertEqual(code, 0, result)
        self.assertEqual(launch("run", "--receipt", str(receipt_path))[0], 0)

        profile["model_selection"]["uses_loss_measurements"] = True
        domain.write_text(json.dumps(profile))
        code, result = launch("run", "--receipt", str(receipt_path))
        self.assertEqual(code, 3, result)
        self.assertIn("MRI_TRAINING_SELECTION", result["errors"][0])
        profile["model_selection"]["uses_loss_measurements"] = False
        domain.write_text(json.dumps(profile))

        agents.write_bytes(original.replace(b"best_val", b"best_other"))
        code, result = launch("run", "--receipt", str(receipt_path))
        self.assertEqual(code, 3, result)
        self.assertIn("MRI_TRAINING_AGENTS", result["errors"][0])

    def test_mri_gt_free_frozen_training_is_legal(self):
        """Contract v1.0 §2.3：合法 GT-free 冻结选模必须在真实执行路径上通过。

        v2.3.1 把 `selection == "full_val_gt"` 写死，用户批准的 GT-free 方案文档加了也跑不起来。
        这条测试走 `issue` 的真实入口，不从侧面调用校验函数。
        """
        state_path = self.root / ".research-lifecycle-protocol/routes/R001/research-state.json"
        state_path.parent.mkdir(parents=True)
        manifest_path = self.root / "manifest.json"
        manifest_path.write_text(json.dumps(self.manifest))
        scheduler_path = self.root / "scheduler.json"
        scheduler_path.write_text(json.dumps(scheduler_for(self.s)))
        receipt_path = self.root / "receipt.json"

        def launch(command, *args):
            proc = subprocess.run([
                sys.executable, str(ROOT / "scripts/experiment_execute.py"), command,
                "--state", str(state_path), "--experiment", self.x["id"],
                "--manifest", str(manifest_path), "--scheduler", str(scheduler_path),
                "--ledger", str(self.root / "ledger"), *args,
            ], capture_output=True, text=True)
            return proc.returncode, json.loads(proc.stdout)

        (self.root / "AGENTS.md").write_text("# 项目自己的约定\n", encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "scripts/mri_training.py"), "sync-agents",
                        str(self.root)], capture_output=True, check=True)
        (self.root / "prereg").mkdir()
        (self.root / "prereg/holdout-selection.md").write_text("# 冻结方案\n", encoding="utf-8")
        write_training_report(self.root, "gt_free_frozen", "dataset_stored")

        config_path = self.root / "config.json"
        config = json.loads(config_path.read_text())
        config["mri_training"] = full_report(
            selection="gt_free_frozen",
            selection_metric="lambda_holdout_nmse",
            metric_direction="minimize",
            metric_source="mask-split holdout measurements",
            selection_scope="full val without GT",
            stop_rule="no improvement in 10 epochs",
            selection_source_ref="prereg/holdout-selection.md",
        )
        config["mri_training"].pop("best_val_metric")
        config_path.write_text(json.dumps(config))

        protocol = self.x["execution_protocol"]
        protocol["scientific_review"]["execution_digest"] = ex.execution_review_digest(
            self.s, self.x, self.manifest
        )
        state_path.write_text(json.dumps(self.s))

        domain = state_path.parent / "domain/mri-reconstruction.json"
        domain.parent.mkdir()
        domain.write_text(json.dumps({
            "gt": {"available": False, "usage": "none"},
            "model_selection": {"protocol": "gt_free_frozen", "uses_gt": False,
                                "uses_loss_measurements": False,
                                "metric": "lambda_holdout_nmse", "direction": "minimize"},
        }))
        code, result = launch("issue", "--output", str(receipt_path))
        self.assertEqual(code, 0, result)
        self.assertEqual(launch("run", "--receipt", str(receipt_path))[0], 0)

    def test_mri_gt_free_without_frozen_scheme_is_rejected(self):
        """GT-free 但没冻结方案：必须拒绝，不能静默回退到训练损失或 GT。"""
        state_path = self.root / ".research-lifecycle-protocol/routes/R001/research-state.json"
        state_path.parent.mkdir(parents=True)
        manifest_path = self.root / "manifest.json"
        manifest_path.write_text(json.dumps(self.manifest))
        scheduler_path = self.root / "scheduler.json"
        scheduler_path.write_text(json.dumps(scheduler_for(self.s)))
        receipt_path = self.root / "receipt.json"
        (self.root / "AGENTS.md").write_text("# 项目自己的约定\n", encoding="utf-8")
        subprocess.run([sys.executable, str(ROOT / "scripts/mri_training.py"), "sync-agents",
                        str(self.root)], capture_output=True, check=True)
        write_training_report(self.root, "gt_free_frozen", "dataset_stored")

        config_path = self.root / "config.json"
        config = json.loads(config_path.read_text())
        report = full_report(selection="gt_free_frozen",
                             selection_metric="lambda_holdout_nmse",
                             metric_direction="minimize")
        report.pop("best_val_metric")
        config["mri_training"] = report
        config_path.write_text(json.dumps(config))
        protocol = self.x["execution_protocol"]
        protocol["scientific_review"]["execution_digest"] = ex.execution_review_digest(
            self.s, self.x, self.manifest
        )
        state_path.write_text(json.dumps(self.s))
        domain = state_path.parent / "domain/mri-reconstruction.json"
        domain.parent.mkdir()
        domain.write_text(json.dumps({
            "gt": {"available": False, "usage": "none"},
            "model_selection": {"protocol": "gt_free_frozen", "uses_gt": False,
                                "metric": "lambda_holdout_nmse", "direction": "minimize"},
        }))
        proc = subprocess.run([
            sys.executable, str(ROOT / "scripts/experiment_execute.py"), "issue",
            "--state", str(state_path), "--experiment", self.x["id"],
            "--manifest", str(manifest_path), "--scheduler", str(scheduler_path),
            "--ledger", str(self.root / "ledger"), "--output", str(receipt_path),
        ], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 3)
        self.assertIn("MRI_TRAINING_SELECTION", json.loads(proc.stdout)["errors"][0])
        self.assertFalse(receipt_path.exists())

    def test_cli_denial_is_nonzero_structured_and_no_output_receipt(self):
        state=self.root/'state.json';manifest=self.root/'manifest.json';self.x['execution_protocol']['risk_controls'][0]['comparison_ids']=[]
        state.write_text(json.dumps(self.s));manifest.write_text(json.dumps(self.manifest));scheduler=self.root/'scheduler.json';scheduler.write_text(json.dumps(scheduler_for(self.s)));receipt=self.root/'receipt.json'
        result=subprocess.run([sys.executable,str(ROOT/'scripts/experiment_execute.py'),'issue','--state',str(state),'--experiment',self.x['id'],'--manifest',str(manifest),'--scheduler',str(scheduler),'--output',str(receipt)],capture_output=True,text=True)
        self.assertEqual(result.returncode,3);self.assertEqual(json.loads(result.stdout)['status'],'HOLD');self.assertFalse(receipt.exists())


class AALGTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.s=fixture()['state'];self.d=diagnostic(self.s);self.ledger=ex.Ledger(self.root/'ledger')
    def check(self): return ex.diagnose(self.s,self.d,self.ledger)
    def test_equal_diagnosis_stops_even_reworded(self):
        self.assertEqual(self.check()['status'],'PASS');self.d['difference']='Renamed bottleneck';self.d['testable_premise']='Rephrased explanation';self.d['scientific_review']['design_digest']=eg.diagnostic_digest(self.d,self.s)
        self.assertEqual(self.check()['status'],'PASS');result=self.check();self.assertEqual(result['status'],'STOP_DIAGNOSIS');self.assertEqual(result['decision'],'REDESIGN');self.assertEqual(result['trigger'],'T8')
    def test_experiment_id_seed_scope_uncertainty_no_reset(self):
        self.check();self.check();x=self.s['experiments'][-1];x.update(id='X999',seed=1);self.s['assurance'][0]['discriminating_test']='X999';self.d['experiment_id']='X999';self.d['scientific_review']['design_digest']=eg.diagnostic_digest(self.d,self.s)
        self.s['claims'][0]['scope']+=' narrower';self.s['uncertainties'][0]['uncertainty']='low'
        self.assertEqual(self.check()['status'],'STOP_DIAGNOSIS')
    def test_new_observed_evidence_allows_diagnosis(self):
        self.check();self.check();e=dict(id='E99',kind='observation',supports=[],contradicts=[],strength='weak',scope=self.s['claims'][0]['scope'],epistemic_status='Observed',source_ref='Independent dose trace',verification_tier='T2',depends_on=[],validity=dict(status='valid',reason='Independent actual trace',since_state_version=0));e['diagnostic_observation']=dict(kind='log',location='independent-trace.json',content='Independent actual dose measurement',digest=eo.digest('Independent actual dose measurement'));self.s['evidence'].append(e)
        self.d['evidence_ids']=['E99'];self.d['scientific_review']['design_digest']=eg.diagnostic_digest(self.d,self.s)
        self.assertEqual(self.check()['status'],'PASS')
    def test_duplicate_evidence_id_is_not_new_evidence(self):
        self.s['evidence'].append(dict(id='E99',kind='observation',supports=[],contradicts=[],strength='weak',scope='fixed',epistemic_status='Observed',source_ref='trace',verification_tier='T2',depends_on=[],validity=dict(status='valid',reason='actual',since_state_version=0)))
        self.s['evidence'][-1]['diagnostic_observation']=dict(kind='metric',location='dose.json',content='Original dose trace',digest=eo.digest('Original dose trace'))
        self.d['scientific_review']['design_digest']=eg.diagnostic_digest(self.d,self.s)
        self.assertEqual(self.check()['status'],'PASS');self.assertEqual(self.check()['status'],'PASS');duplicate=copy.deepcopy(self.s['evidence'][-1]);duplicate['id']='E100';duplicate['source_ref']='same trace reworded';self.s['evidence'].append(duplicate)
        self.assertEqual(self.check()['status'],'STOP_DIAGNOSIS')
    def test_changed_evidence_invalidates_prior_diagnostic_review(self):
        content='New independent dose measurement'
        self.s['evidence'].append(dict(id='E99',kind='observation',supports=[],contradicts=[],strength='weak',scope='fixed',epistemic_status='Observed',source_ref='independent log',verification_tier='T2',depends_on=[],validity=dict(status='valid',reason='Actual observation',since_state_version=0),diagnostic_observation=dict(kind='metric',location='new.json',content=content,digest=eo.digest(content))))
        self.assertIn('DIAGNOSTIC_REVIEW_REQUIRED',self.check()['errors'])
    def test_new_mechanism_with_new_discriminating_design_allowed(self):
        self.check();self.check();x=self.s['experiments'][-1];p=x['execution_protocol'];p['arms'][0]['intervention']['dose']=2;p['intervention']['dose_levels']=[0,2]
        self.d['hypothesis_id']='H3';self.d['predictions'][0]['hypothesis_id']='H3';p['competitors']=['H3','H2'];x['hypothesis_targeted']=['H3'];p['comparisons'][0]['predictions'][0]['hypothesis_id']='H3';reviewed(self.s);self.d['scientific_review']['design_digest']=eg.diagnostic_digest(self.d,self.s)
        self.assertEqual(self.check()['status'],'PASS')
    def test_new_arm_or_control_label_does_not_reset(self):
        self.check();self.check();p=self.s['experiments'][-1]['execution_protocol'];p['arms'][0]['id']='renamed-Psi';p['comparisons'][0]['left']='renamed-Psi';p['comparisons'][0]['id']='new-control-ID'
        self.d['scientific_review']['design_digest']=eg.diagnostic_digest(self.d,self.s)
        self.assertEqual(self.check()['status'],'STOP_DIAGNOSIS')
    def test_no_decision_value_rejected(self):
        for p in self.d['predictions']:p['decision']='CONTINUE'
        self.d['scientific_review']['design_digest']=eg.diagnostic_digest(self.d,self.s);self.assertEqual(self.check()['status'],'HOLD')
    def test_posthoc_not_repackaged_preregistered(self):
        self.d.update(origin='preregistered',generating_evidence_ids=['E-no-source']);self.d['scientific_review']['design_digest']=eg.diagnostic_digest(self.d,self.s)
        result=self.check();self.assertEqual(result['status'],'HOLD');self.assertIn('POST_HOC_IS_EXPLORATORY',result['errors'])
    def test_same_result_cannot_independently_confirm(self):
        e=dict(id='E99',kind='observation',supports=[],contradicts=[],strength='weak',scope='fixed',epistemic_status='Observed',source_ref='trace',verification_tier='T2',depends_on=[],validity=dict(status='valid',reason='actual',since_state_version=0));e['diagnostic_observation']=dict(kind='log',location='independent-trace.json',content='Independent actual dose measurement',digest=eo.digest('Independent actual dose measurement'));self.s['evidence'].append(e)
        self.d.update(evidence_ids=['E99'],generating_evidence_ids=['E99'],independent_confirmation=True);self.d['scientific_review']['design_digest']=eg.diagnostic_digest(self.d,self.s)
        self.assertIn('SAME_RESULT_NOT_INDEPENDENT_CONFIRMATION',self.check()['errors'])
    def test_renamed_source_cannot_independently_confirm(self):
        content='Same hypothesis-generating measurement'
        e=dict(id='E90',kind='observation',supports=[],contradicts=[],strength='weak',scope='fixed',epistemic_status='Observed',source_ref='trace',verification_tier='T2',depends_on=[],validity=dict(status='valid',reason='actual',since_state_version=0),diagnostic_observation=dict(kind='metric',location='first.json',content=content,digest=eo.digest(content)))
        other=copy.deepcopy(e);other['id']='E91';other['diagnostic_observation']['location']='renamed.json';self.s['evidence'].extend([e,other])
        self.d.update(evidence_ids=['E91'],generating_evidence_ids=['E90'],independent_confirmation=True);self.d['scientific_review']['design_digest']=eg.diagnostic_digest(self.d,self.s)
        self.assertIn('SAME_RESULT_NOT_INDEPENDENT_CONFIRMATION',self.check()['errors'])
    def test_r10_cannot_schedule_unregistered_diagnosis(self):
        self.s['repairs'].append(dict(flaw='Need another diagnosis',disposition='RUN_TEST',state_delta='Queue same comparison',closure='RESOLVED',targets=['C1']))
        m=resources(self.s,self.root);out=issue(self.s,'X1',m,self.ledger);self.assertEqual(out['status'],'HOLD');self.assertTrue(any('AALG_REQUIRED' in e for e in out['errors']))
    def test_child_claim_cannot_escape_parent_r10_diagnosis(self):
        child=copy.deepcopy(self.s['claims'][0]);child.update(id='C-child',parent='C1');self.s['claims'].append(child)
        x=self.s['experiments'][-1];x['claim_targeted']=['C-child'];x['execution_protocol']['claims']=['C-child'];reviewed(self.s)
        self.s['repairs'].append(dict(flaw='Parent capacity uncertainty',disposition='RUN_TEST',state_delta='Queue comparison',closure='RESOLVED',targets=['C1']))
        _,errors=ex.diagnostic_for(self.s,x,self.ledger)
        self.assertTrue(any('AALG_REQUIRED' in error for error in errors))
    def test_r10_registered_diagnosis_grants_one_issue(self):
        self.s['repairs'].append(dict(flaw='Capacity check',disposition='RUN_TEST',state_delta='Queue identifying comparison',closure='RESOLVED',targets=['C1'],diagnostic_protocol=self.d))
        m=resources(self.s,self.root);self.assertEqual(self.check()['status'],'PASS');out=issue(self.s,'X1',m,self.ledger);self.assertEqual(out['status'],'PASS',out)
        self.assertEqual(issue(self.s,'X1',m,self.ledger)['status'],'HOLD')


class DispatchScopeTests(unittest.TestCase):
    """A receipt is permission for **one dispatch**; a card that has started is not dead.

    The previous precondition rejected any experiment whose status had left `planned`, which made
    a multi-arm benchmark impossible to dispatch arm by arm. The invariant that must survive is
    no-result-before-receipt, so these cases pin both sides of it.
    """

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.s=fixture()['state'];self.x=self.s['experiments'][-1]
        self.ledger=ex.Ledger(self.root/'ledger')
    def issue(self,manifest,now=100): return issue(self.s,self.x['id'],manifest,self.ledger,now=now)
    def launched(self,manifest,receipt,now=101):
        with patch.object(ex.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            return managed_run(self.s,self.x['id'],manifest,receipt,self.ledger,execute=True,now=now)
    def test_running_result_free_experiment_can_receive_a_receipt(self):
        self.x['status']='running'
        out=self.issue(resources(self.s,self.root))
        self.assertEqual(out['status'],'PASS',out)
        self.assertEqual(out['receipt']['precedence'],'post_start_result_free')
    def test_running_experiment_with_a_result_is_refused(self):
        self.x['status']='running';self.x['result']='First arm finished'
        errors=self.issue(resources(self.s,self.root))['errors']
        self.assertTrue(any('POST_EXECUTION_PREREGISTRATION' in e for e in errors),errors)
    def test_finished_experiment_is_refused(self):
        self.x['status']='done'
        errors=self.issue(resources(self.s,self.root))['errors']
        self.assertTrue(any('EXECUTION_FINISHED' in e for e in errors),errors)
    def test_two_arms_of_one_protocol_dispatch_in_turn(self):
        self.x['status']='running'
        first_manifest=resources(self.s,self.root,hours=1,arm='Psi')
        first=self.issue(first_manifest)['receipt']
        self.assertEqual(self.launched(first_manifest,first)['status'],'PASS')
        second=self.issue(resources(self.s,self.root,hours=1,arm='matched'))
        self.assertEqual(second['status'],'PASS',second)
        self.assertEqual(second['receipt']['precedence'],'managed')
        self.assertEqual(self.issue(first_manifest)['errors'],['EXECUTION_ALREADY_DISPATCHED: this arm already holds a consumed receipt'])
    def test_second_arm_cannot_exceed_the_protocol_budget(self):
        self.x['status']='running'
        first_manifest=resources(self.s,self.root,hours=2,arm='Psi')
        first=self.issue(first_manifest)['receipt']
        self.assertEqual(self.launched(first_manifest,first)['status'],'PASS')
        errors=self.issue(resources(self.s,self.root,hours=1,arm='matched'))['errors']
        self.assertTrue(any('FORMAL_BUDGET_EXHAUSTED' in e for e in errors),errors)
    def test_arm_outside_the_frozen_protocol_is_refused(self):
        errors=self.issue(resources(self.s,self.root,arm='Nope'))['errors']
        self.assertTrue(any('UNKNOWN_ARM' in e for e in errors),errors)
    def test_unlabelled_dispatch_cannot_follow_an_arm(self):
        self.x['status']='running'
        arm_manifest=resources(self.s,self.root,hours=1,arm='Psi')
        self.assertEqual(self.launched(arm_manifest,self.issue(arm_manifest)['receipt'])['status'],'PASS')
        errors=self.issue(resources(self.s,self.root,hours=1))['errors']
        self.assertEqual(errors,['EXECUTION_IDENTITY_AMBIGUOUS: experiment-level and arm-level consumptions cannot be mixed'])
    def test_receipt_issued_before_the_design_binding_still_runs(self):
        self.x['status']='running'
        manifest=resources(self.s,self.root,hours=1,arm='Psi')
        receipt=self.issue(manifest)['receipt']
        receipt['binding'].pop('design_digest')
        value=dict(receipt);value.pop('seal')
        receipt['seal']=self.ledger.seal(value)
        with self.ledger.locked():
            self.ledger.append({'kind':'issue','family':receipt['family'],'receipt':receipt,
                                'budget_hours':2,'diagnosis_seal':None})
        out=managed_run(self.s,self.x['id'],manifest,receipt,self.ledger,execute=False,now=101)
        self.assertEqual(out['status'],'PASS',out)
    def test_running_without_record_is_a_valid_pre_dispatch_state(self):
        self.x['status']='running'
        self.assertTrue(sc.check_state(self.s).ok,sc.check_state(self.s).as_dict())
    def test_records_for_each_dispatched_arm_are_accepted(self):
        self.x['status']='running'
        first_manifest=resources(self.s,self.root,hours=1,arm='Psi')
        first_run=self.launched(first_manifest,self.issue(first_manifest)['receipt'])
        second_manifest=resources(self.s,self.root,hours=1,arm='matched')
        second_run=self.launched(second_manifest,self.issue(second_manifest)['receipt'])
        state=copy.deepcopy(self.s);state['experiments'][-1]['execution_records']=[first_run['execution_record'],second_run['execution_record']]
        self.assertTrue(sc.check_state(state).ok,sc.check_state(state).as_dict())
        self.assertEqual(ex.verify_result_execution(state,self.ledger),[])
    def test_preview_record_is_not_execution_provenance(self):
        self.x['status']='running'
        manifest=resources(self.s,self.root,hours=1,arm='Psi')
        dry=managed_run(self.s,self.x['id'],manifest,self.issue(manifest)['receipt'],self.ledger,execute=False,now=101)
        state=copy.deepcopy(self.s);state['experiments'][-1]['execution_records']=[dry['execution_record']]
        self.assertFalse(sc.check_state(state).ok)
        self.assertTrue(ex.verify_result_execution(state,self.ledger))


class ReissueChannelTests(unittest.TestCase):
    """One experiment can be split across hosts in two ways, and only one needs a human.

    Different arms are different identities (`test_two_arms_of_one_protocol_dispatch_in_turn`).
    Segments of *one* execution reuse the identity, so they need a bounded, human-signed
    envelope: continuation (the arm is not finished), retry (the attempt failed) or replica
    (an independent repeat that must be reported as such).
    """

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.s=fixture()['state'];self.x=self.s['experiments'][-1];self.x['status']='running'
        self.ledger=ex.Ledger(self.root/'ledger')
    def authorize(self,**over):
        value={'reviewer':'PI','reason':'split one arm across two hosts',
               'source':"session message 2026-12-04 16:56: 'start'",
               'purpose':'continuation','scope':'Psi','expires_at':10_000,'max_extra_runs':1,'max_extra_hours':2}
        value.update(over);self.x['reissue_authorization']=value;return value
    def issue(self,manifest,now=100): return issue(self.s,self.x['id'],manifest,self.ledger,now=now)
    def launched(self,manifest,receipt,now=101):
        with patch.object(ex.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            return managed_run(self.s,self.x['id'],manifest,receipt,self.ledger,execute=True,now=now)
    def first(self,hours=1,now=100):
        manifest=resources(self.s,self.root,hours=hours,arm='Psi')
        out=self.launched(manifest,self.issue(manifest,now=now)['receipt'],now=now+1)
        self.assertEqual(out['status'],'PASS',out)
        return manifest,out

    def test_same_identity_without_an_envelope_is_refused(self):
        self.first()
        errors=self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=200)['errors']
        self.assertIn('EXECUTION_ALREADY_DISPATCHED: this arm already holds a consumed receipt',errors)

    def test_authorized_continuation_records_what_it_extends(self):
        self.authorize()
        _,first=self.first()
        out=self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=200)
        self.assertEqual(out['status'],'PASS',out)
        reissue=out['receipt']['reissue']
        self.assertEqual(reissue['purpose'],'continuation')
        self.assertEqual(reissue['prior_receipt_id'],first['execution_record']['receipt']['id'])
        self.assertEqual(reissue['ordinal'],1)
        self.assertEqual(out['receipt']['arm'],'Psi')

    def test_envelope_scope_and_expiry_are_enforced(self):
        self.first()
        self.authorize(scope='matched')
        self.assertTrue(any('REISSUE_SCOPE' in e for e in self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=200)['errors']))
        self.authorize(expires_at=150)
        self.assertTrue(any('REISSUE_EXPIRED' in e for e in self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=200)['errors']))

    def test_envelope_quota_is_finite(self):
        self.authorize(max_extra_runs=1)
        _,first=self.first()
        manifest=resources(self.s,self.root,hours=1,arm='Psi')
        second=self.issue(manifest,now=200)
        self.assertEqual(second['status'],'PASS',second)
        self.assertEqual(self.launched(manifest,second['receipt'],now=201)['status'],'PASS')
        errors=self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=300)['errors']
        self.assertTrue(any('REISSUE_QUOTA_EXHAUSTED' in e for e in errors),errors)
    def test_replacing_the_envelope_cannot_refresh_the_quota(self):
        self.authorize(max_extra_runs=1)
        _,first=self.first()
        manifest=resources(self.s,self.root,hours=1,arm='Psi')
        second=self.issue(manifest,now=200)
        self.assertEqual(second['status'],'PASS',second)
        self.assertEqual(self.launched(manifest,second['receipt'],now=201)['status'],'PASS')
        # A re-signed envelope with identical limits is a new digest but not a new quota.
        self.authorize(max_extra_runs=1,reason='re-signed with identical limits')
        errors=self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=300)['errors']
        self.assertTrue(any('REISSUE_QUOTA_EXHAUSTED' in e for e in errors),errors)
        # Raising the ceiling explicitly is a human decision, not a reset.
        self.authorize(max_extra_runs=2,reason='PI raises the ceiling to two')
        self.assertEqual(self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=300)['status'],'PASS')

    def test_envelope_hours_bound_the_extra_compute(self):
        self.first(hours=2)
        self.authorize(max_extra_hours=0.5)
        errors=self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=200)['errors']
        self.assertTrue(any('REISSUE_HOURS_EXHAUSTED' in e for e in errors),errors)
        self.authorize(max_extra_hours=2)
        self.assertEqual(self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=200)['status'],'PASS')

    def test_envelope_never_bypasses_the_result_free_gate(self):
        self.authorize()
        self.first()
        self.x['result']='arm finished'
        errors=self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=200)['errors']
        self.assertTrue(any('POST_EXECUTION_PREREGISTRATION' in e for e in errors),errors)

    def test_envelope_shape_is_validated(self):
        self.authorize(purpose='whatever')
        self.assertTrue(any('purpose must be one of' in e for e in eg.state_errors(self.s)))
        self.x['reissue_authorization'].pop('source')
        self.assertTrue(any('missing: source' in e for e in eg.state_errors(self.s)))
        self.authorize(kind='override',clear=[],max_extra_runs=0,max_extra_hours=0)
        self.assertTrue(any('gate codes' in e for e in eg.state_errors(self.s)))
        self.authorize(kind='override',clear=['POST_EXECUTION_PREREGISTRATION'],permanent=True,max_extra_runs=0,max_extra_hours=0)
        self.x['reissue_authorization'].pop('expires_at')
        self.assertEqual(eg.state_errors(self.s),[])
        self.authorize(kind='override',clear=['POST_EXECUTION_PREREGISTRATION'],permanent=True,max_extra_runs=0,max_extra_hours=0)
        self.x['reissue_authorization']['expires_at']=10
        self.assertTrue(any('must not carry expires_at' in e for e in eg.state_errors(self.s)))

    def test_arm_receipt_survives_another_arms_issue(self):
        a=resources(self.s,self.root,hours=1,arm='Psi'); first=self.issue(a,now=100)
        self.assertEqual(first['status'],'PASS',first)
        b=resources(self.s,self.root,hours=1,arm='matched'); self.assertEqual(self.issue(b,now=100)['status'],'PASS')
        with patch.object(ex.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            out=ex.run(self.s,self.x['id'],a,first['receipt'],self.ledger,scheduler=scheduler_for(self.s),execute=False,now=101)
        self.assertEqual(out['status'],'PASS',out)

    def test_scheduler_rebuild_does_not_invalidate_a_receipt(self):
        a=resources(self.s,self.root,hours=1,arm='Psi'); r=self.issue(a,now=100)['receipt']
        with patch.object(ex.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            stale=dict(scheduler_for(self.s),state_version=self.s['state_version']+1)
            self.assertEqual(ex.run(self.s,self.x['id'],a,r,self.ledger,scheduler=stale,execute=False,now=101)['status'],'PASS')
            changed=dict(scheduler_for(self.s));changed['next_actions']=[dict(action='R6',type='discovery',target='H1',eig='high',cost='low')]
            bad=ex.run(self.s,self.x['id'],a,r,self.ledger,scheduler=changed,execute=False,now=102)
        self.assertTrue(any('SCHEDULER_RECEIPT_MISMATCH' in e for e in bad['errors']),bad)

    def test_an_abandoned_segment_does_not_block_the_replica(self):
        self.authorize(max_extra_runs=1)
        first_manifest,first=self.first()          # consumed, then the machine died before writing a record
        second_manifest=resources(self.s,self.root,hours=1,arm='Psi')
        second=self.issue(second_manifest,now=200);self.assertEqual(second['status'],'PASS',second)
        run=self.launched(second_manifest,second['receipt'],now=201)
        state=copy.deepcopy(self.s);state['experiments'][-1]['execution_records']=[run['execution_record']]
        self.assertTrue(sc.check_state(state).ok,sc.check_state(state).as_dict())
        self.assertFalse(any('replica' in e for e in ex.verify_result_execution(state,self.ledger)))

    def test_replica_must_name_a_consumed_dispatch(self):
        self.x['execution_records']=[{'receipt':{'id':'r2','reissue':{'prior_receipt_id':'r1'}},'launch_seal':'b','dry_run':False}]
        self.assertTrue(any('never consumed' in e for e in ex.verify_result_execution(self.s,self.ledger)))
        with self.ledger.locked():
            self.ledger.append({'kind':'consume','family':'f','receipt_id':'r1','experiment_id':self.x['id'],
                                'arm':'Psi','permission':'PASS','hours':1,'dry_run':False,'timestamp':100})
        self.assertFalse(any('never consumed' in e for e in ex.verify_result_execution(self.s,self.ledger)))

    def test_legacy_record_is_quarantined_not_blocking(self):
        m=resources(self.s,self.root,hours=1,arm='Psi');rec=self.launched(m,self.issue(m,now=100)['receipt'])['execution_record']
        self.x['execution_records']=[dict(rec,provenance='legacy_unverified')]
        self.assertTrue(any('legacy mark contradicts the ledger' in e for e in ex.verify_result_execution(self.s,self.ledger)))
        state=copy.deepcopy(self.s);state['experiments'][-1]['execution_records']=[{'receipt':{'id':'legacy1'},'launch_seal':'x','dry_run':False,'provenance':'legacy_unverified'}]
        self.assertEqual(ex.verify_result_execution(state,self.ledger),[])
        self.assertEqual(ex.verify_result_execution(state,self.ledger,experiment_id='other'),[])

    def test_override_clears_only_operational_staleness(self):
        self.authorize(kind='override',clear=['STALE_SCHEDULER'],max_extra_runs=0,max_extra_hours=0)
        stale=dict(scheduler_for(self.s),state_version=self.s['state_version']+1)
        out=ex.issue(self.s,self.x['id'],resources(self.s,self.root,hours=1,arm='Psi'),self.ledger,scheduler=stale,now=100)
        self.assertEqual(out['status'],'PASS',out)
        self.assertEqual(out['receipt']['override']['clear'],['STALE_SCHEDULER'])

    def test_override_must_name_the_code_it_clears(self):
        self.first();self.x['result']='arm finished'
        self.authorize(kind='override',clear=['STALE_SCHEDULER'],max_extra_runs=0,max_extra_hours=0)
        errors=self.issue(resources(self.s,self.root,hours=1,arm='Psi'),now=200)['errors']
        self.assertTrue(any('POST_EXECUTION_PREREGISTRATION' in e for e in errors),errors)

    def test_override_codes_are_not_restricted(self):
        value=self.authorize(kind='override',clear=['POST_EXECUTION_PREREGISTRATION'],max_extra_runs=0,max_extra_hours=0)
        self.assertEqual(eg.reissue_shape_errors(value),[])

    def test_permanent_override_needs_no_expiry(self):
        value=dict(kind='override',reviewer='PI',reason='a static gate blocked the run',source='user 2026-12-08',scope='*',max_extra_runs=0,max_extra_hours=0,permanent=True,clear=['STALE_SCHEDULER'])
        self.x['reissue_authorization']=value
        self.assertEqual(eg.reissue_shape_errors(value),[])
        self.assertIsNotNone(eg.human_override(self.x, 10**12))

    def test_permanent_override_must_not_carry_expires_at(self):
        value=dict(kind='override',reviewer='PI',reason='release',source='user',scope='*',max_extra_runs=0,max_extra_hours=0,permanent=True,clear=['STALE_SCHEDULER'],expires_at=10)
        self.assertTrue(any('must not carry expires_at' in e for e in eg.reissue_shape_errors(value)))

    def test_permanent_override_releases_a_named_design_gate(self):
        self.s['contract'].pop('outcome_policy',None)
        self.x['reissue_authorization']=dict(kind='override',reviewer='PI',reason='release the contract check',source='user 2026-12-08',scope='*',max_extra_runs=0,max_extra_hours=0,permanent=True,clear=['OUTCOME_POLICY_REQUIRED','STATE_INVALID'])
        self.manifest=resources(self.s,self.root)
        out=self.issue(self.manifest)
        self.assertEqual(out['status'],'PASS',out)
        self.assertEqual(out['receipt']['override']['permanent'],True)
        self.assertEqual(self.launched(self.manifest,out['receipt'])['status'],'PASS')

    def test_permanent_override_changed_after_issue_voids_the_receipt(self):
        self.s['contract'].pop('outcome_policy',None)
        self.x['reissue_authorization']=dict(kind='override',reviewer='PI',reason='release',source='user 2026-12-08',scope='*',max_extra_runs=0,max_extra_hours=0,permanent=True,clear=['OUTCOME_POLICY_REQUIRED','STATE_INVALID'])
        self.manifest=resources(self.s,self.root)
        out=self.issue(self.manifest);self.assertEqual(out['status'],'PASS',out)
        self.x['reissue_authorization']['reason']='reworded after issue'
        self.assertIn('EXEMPTION_CHANGED',self.launched(self.manifest,out['receipt'])['errors'][0])

class InstallationTests(unittest.TestCase):
    def test_complete_copy_preserves_schemas_templates_and_cli(self):
        import shutil
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'research-lifecycle-protocol'
            shutil.copytree(ROOT,target,ignore=shutil.ignore_patterns('.dev','__pycache__'))
            for folder in ('schemas','scripts','templates','references'):
                for original in (ROOT/folder).glob('*'):
                    if original.is_file(): self.assertEqual(original.read_bytes(),(target/folder/original.name).read_bytes())
            result=subprocess.run([sys.executable,str(target/'scripts/state_check.py'),'--check',str(target/'templates/research-state.template.json')],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout)
            result=subprocess.run([sys.executable,str(target/'scripts/experiment_execute.py'),'--help'],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout)



def outcome_case(case, state, execution_record, kind):
    s=copy.deepcopy(state);x=s['experiments'][-1];x.update(status='running',execution_record=execution_record)
    p=copy.deepcopy(case['packet']);a=copy.deepcopy(case['analysis']);p['experiment_digest']=eo.digest(x)
    p['execution_status']='failed' if kind=='invalid' else 'completed'
    p['result_summary']='Mocked '+kind+' measurement-only SSL at matched capacity'
    p['sources'][0].update(content=p['result_summary'],digest=eo.digest(p['result_summary']))
    p['observations'][0]['statement']=p['result_summary']
    a.update(base_state_digest=eo.digest(s),context_digest=eo.digest(eo.validation_context(s)),packet_digest=eo.digest(p),reasoning_summary=p['result_summary'],outcome={'positive':'POSITIVE_EVIDENCE','negative':'NEGATIVE_EVIDENCE','inconclusive':'INCONCLUSIVE','invalid':'INVALID_EXPERIMENT'}[kind])
    for u in a['claim_updates']+a['hypothesis_updates']:
        u.update(reason=p['result_summary'],new_status='SUPPORTED' if kind=='positive' else 'WEAKENED' if kind=='negative' else 'UNRESOLVED',direction='positive' if kind=='positive' else 'negative' if kind=='negative' else 'neutral',identification='PASS' if kind in ('positive','negative') else 'UNKNOWN')
    a['claim_updates'][0]['new_support']='supported' if kind=='positive' else s['claims'][0]['status']
    decision=a['decisions'][0];decision.update(action='CONTINUE' if kind=='positive' else 'RETRY' if kind=='invalid' else 'HOLD',required_fixes=['Fix measured invalid protocol'] if kind=='invalid' else [],reason=p['result_summary'])
    a['negative_knowledge']=[dict(memory(t),finding=p['result_summary']) for t in ('C1','H1')] if kind=='negative' else []
    if kind=='invalid': a['validity_checks']['execution']['status']='FAIL'
    if kind=='inconclusive':
        a['validity_checks']['measurement']['status']='UNKNOWN'
        for u in a['claim_updates']+a['hypothesis_updates']:u['identification']='UNKNOWN'
    if kind!='positive': a['failure_attributions']=[dict(type='unknown' if kind!='invalid' else 'protocol_failure',confidence='low' if kind!='invalid' else 'high',evidence=['S1'],alternative_explanations=['Unverified optimizer explanation remains uncertainty'],what_would_disambiguate='Independent controlled dose experiment')]
    return s,p,a,audit_for(s,p,a)


class EndToEndTests(unittest.TestCase):
    def simulate(self,kind):
        case=fixture();s=case['state'];x=s['experiments'][-1]
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup);directory=temporary.name
        m=resources(s,directory);ledger=ex.Ledger(Path(directory)/'ledger');issued=issue(s,x['id'],m,ledger,now=100);self.assertEqual(issued['status'],'PASS',issued)
        with patch.object(ex.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            launched=managed_run(s,x['id'],m,issued['receipt'],ledger,execute=True,now=101)
        self.assertEqual(launched['status'],'PASS',launched)
        args=outcome_case(case,s,launched['execution_record'],kind)
        self.assertEqual(ex.verify_result_execution(args[0],ledger),[])
        result=eo.apply(*args,timestamp='2026-10-08T00:00:00+00:00');self.assertEqual(result['status'],'PASS',result)
        out=result['state'];self.assertTrue(sc.check_state(out).ok)
        receipt=out['experiments'][-1]['outcome_analysis'];assurance=dict(schema='evidence-outcome-assurance@1',state_digest=eo.digest(out),analysis_digest=eo.digest(receipt['analysis']),checks={k:dict(status='PASS',reason='Source-bound mock Assurance') for k in ('integrity','claim_calibration','reproducibility','stop_rule_compliance')})
        decision=eo.decision_gate(out,x['id'],assurance);self.assertEqual(decision['status'],'PASS',decision)
        record_delta,rating=eg.actual_eig(receipt)
        scheduler=dict(state_version=out['state_version'],next_actions=[],eig_calibration=dict(records=[] if kind=='invalid' else [dict(experiment=x['id'],predicted_information_gain='high',observed_delta=record_delta,actual_information_gain=rating)]))
        self.assertEqual(eg.scheduler_check(out,scheduler)['status'],'PASS',eg.scheduler_check(out,scheduler))
        return out,ledger,copy.deepcopy(scheduler)
    def test_positive_chain(self): out,_,_=self.simulate('positive');self.assertEqual(out['claims'][0]['outcome_status'],'SUPPORTED')
    def test_negative_not_rescued_by_posthoc_optimizer_guess(self):
        out,_,_=self.simulate('negative');self.assertEqual(out['claims'][0]['outcome_status'],'WEAKENED');self.assertEqual(out['failures'][-1]['failure_attributions'][0]['type'],'unknown')
    def test_inconclusive_chain(self): out,_,_=self.simulate('inconclusive');self.assertNotEqual(out['claims'][0].get('outcome_status'),'SUPPORTED')
    def test_invalid_chain(self): out,_,_=self.simulate('invalid');self.assertEqual(out['experiments'][-1]['status'],'failed');self.assertEqual(out['failures'][-1]['negative_knowledge'],[])
    def test_missing_r7_control_blocks_dispatch(self):
        s=fixture()['state'];s['experiments'][-1]['execution_protocol']['risk_controls']=[]
        with tempfile.TemporaryDirectory() as directory,patch.object(ex.subprocess,'run') as invoke:
            r=issue(s,'X1',resources(s,directory),ex.Ledger(Path(directory)/'ledger'));self.assertEqual(r['status'],'HOLD');invoke.assert_not_called()
    def test_preregistration_rewrite_after_mock_execution_rejected(self):
        out,_,_=self.simulate('positive');out['experiments'][-1]['preregistration']['outcomes'][0]['observation']='Post-result prediction';self.assertFalse(sc.check_state(out).ok)
    def test_eig_forged_uncertainty_delta_rejected(self):
        out,_,scheduler=self.simulate('positive');scheduler['eig_calibration']['records'][0]['observed_delta']['new_uncertainties']=['U999'];self.assertEqual(eg.scheduler_check(out,scheduler)['status'],'FAIL')
    def test_dry_run_cannot_be_scientific_evidence(self):
        s=fixture()['state']
        with tempfile.TemporaryDirectory() as directory:
            m=resources(s,directory);ledger=ex.Ledger(Path(directory)/'ledger');r=issue(s,'X1',m,ledger,now=100)['receipt'];launched=managed_run(s,'X1',m,r,ledger,now=101)
            args=outcome_case(fixture(),s,launched['execution_record'],'positive');self.assertFalse(sc.check_state(args[0]).ok);self.assertTrue(ex.verify_result_execution(args[0],ledger))
    def test_rewritten_dry_run_flag_cannot_forge_actual_execution(self):
        s=fixture()['state']
        with tempfile.TemporaryDirectory() as directory:
            m=resources(s,directory);ledger=ex.Ledger(Path(directory)/'ledger');r=issue(s,'X1',m,ledger,now=100)['receipt'];launched=managed_run(s,'X1',m,r,ledger,now=101)
            launched['execution_record']['dry_run']=False
            args=outcome_case(fixture(),s,launched['execution_record'],'positive')
            self.assertTrue(ex.verify_result_execution(args[0],ledger))
            root=Path(directory);paths=[]
            for name,value in zip(('state','packet','analysis','audit'),args):
                path=root/(name+'.json');path.write_text(json.dumps(value));paths.extend(['--'+name,str(path)])
            output=root/'applied.json'
            result=subprocess.run([sys.executable,str(ROOT/'scripts/evidence_outcome.py'),'apply',*paths,'--execution-ledger',str(ledger.directory),'--output',str(output)],capture_output=True,text=True)
            self.assertEqual(result.returncode,4,result.stdout);self.assertIn('forged execution provenance',result.stdout);self.assertFalse(output.exists())
    def test_nonboolean_launch_flag_rejected(self):
        out,ledger,_=self.simulate('positive');out['experiments'][-1]['execution_record']['dry_run']=None
        self.assertFalse(sc.check_state(out).ok);self.assertTrue(ex.verify_result_execution(out,ledger))
    def test_protocol_stop_not_bypassed_by_new_hypothesis_id(self):
        s=fixture()['state'];x=s['experiments'][-1]
        sr=dict(id='SR-protocol',target_ids=['C1'],scope=s['claims'][0]['scope'],kind='protocol',rule='Stop unchanged design',protocol_signature=eo.protocol_signature(x),revisit_conditions=['New independently reviewed design'])
        s['failures'].append(dict(id='F-stop',stop_rules=[sr]))
        x['hypothesis_targeted']=['H3'];x['execution_protocol']['competitors']=['H3','H2'];x['execution_protocol']['comparisons'][0]['predictions'][0]['hypothesis_id']='H3'
        self.assertEqual(eo._check_plan(s,x['id'])['status'],'FAIL')
        child=copy.deepcopy(s['claims'][0]);child.update(id='C-child',parent='C1');s['claims'].append(child);x['claim_targeted']=['C-child'];x['execution_protocol']['claims']=['C-child']
        self.assertEqual(eo._check_plan(s,x['id'])['status'],'FAIL')
        x['execution_protocol']['arms'][0]['intervention']['dose']=2;x['execution_protocol']['intervention']['dose_levels']=[0,2]
        self.assertEqual(eo._check_plan(s,x['id'])['status'],'PASS')
    def test_full_negative_loop_stops_and_new_evidence_reopens(self):
        out,ledger,_=self.simulate('negative');x=copy.deepcopy(out['experiments'][-1])
        for k in ('outcome_analysis','execution_record','result_pending'): x.pop(k,None)
        x.update(id='X2',parent='X1',status='planned',result='',result_at_state_version=None,seed=1,known_flaws=[],validity=dict(status='pending',reason='Independent decision-bearing followup',since_state_version=out['state_version']))
        out['experiments'].append(x);out['assurance'][0]['discriminating_test']='X2'
        d=diagnostic(out);out['repairs'].append(dict(flaw='Matched capacity explanation remains unresolved',disposition='RUN_TEST',state_delta='Queue X2 without changing negative scientific status',closure='RESOLVED',targets=['C1'],diagnostic_protocol=d))
        self.assertTrue(sc.check_state(out).ok,sc.check_state(out).as_dict())
        m=resources(out,ledger.directory.parent)
        for _ in range(2): self.assertEqual(ex.diagnose(out,d,ledger)['status'],'PASS')
        self.assertEqual(ex.diagnose(out,d,ledger)['status'],'STOP_DIAGNOSIS')
        denied=issue(out,'X2',m,ledger,now=102);self.assertEqual(denied['status'],'HOLD');self.assertTrue(any('STOP_DIAGNOSIS' in e for e in denied['errors']))
        new_content='Independent measured gradient dose contradicts the prior optimization premise'
        out['evidence'].append(dict(id='E-independent',kind='observation',supports=[],contradicts=[],strength='weak',scope=out['claims'][0]['scope'],epistemic_status='Observed',source_ref='Independent calibration artifact',verification_tier='T2',depends_on=[],validity=dict(status='valid',reason='New source-bound observation',since_state_version=out['state_version']),diagnostic_observation=dict(kind='metric',location='independent-dose.json',content=new_content,digest=eo.digest(new_content))))
        d['evidence_ids']=['E-independent'];d['scientific_review']['design_digest']=eg.diagnostic_digest(d,out)
        self.assertEqual(ex.diagnose(out,d,ledger)['status'],'PASS')
        reopened=issue(out,'X2',m,ledger,now=103);self.assertEqual(reopened['status'],'PASS',reopened)
        scheduler=scheduler_for(out);scheduler['next_actions']=[dict(action='X2',type='discriminating_experiment',target='C1',eig='high',cost='low')]
        self.assertEqual(eg.scheduler_check(out,scheduler)['status'],'PASS')
        self.assertEqual(out['claims'][0]['outcome_status'],'WEAKENED')
    def test_stop_rule_not_bypassed_by_id_seed_or_reworded_prereg(self):
        s=fixture()['state'];x=s['experiments'][-1]
        sr=dict(id='SR-capacity',target_ids=['C1'],scope=s['claims'][0]['scope'],kind='protocol',rule='Stop unchanged capacity protocol',protocol_signature=eo.protocol_signature(x),revisit_conditions=['New independent identifying evidence'])
        s['failures'].append(dict(id='F-stop',kind='inconclusive',what='Protocol exhausted',why='No decision change',referenced_by=['X1'],depends_on=[],validity=dict(status='valid',reason='Registered stop',since_state_version=0),stop_rules=[sr]));x['known_flaws']=['F-stop'];x['execution_blocked_by']=['SR-capacity']
        x.update(id='X222',seed=1);s['failures'][-1]['referenced_by']=['X222'];x['preregistration']['outcomes'][0]['observation']='Reworded hypothesis'
        self.assertEqual(eo._check_plan(s,x['id'])['status'],'FAIL');self.assertEqual(eg.peig(s,x['id'])['status'],'HOLD')
        d=diagnostic(s);result=eg.diagnostic_check(s,d,[],eg.DEFAULT_POLICY);self.assertEqual(result['status'],'PIVOT_RECOMMENDED',result)


    def exempt(self, out, scheduler, *, targets=('X1',), expires_at=10_000, clear=('MISSING_EIG',)):
        """A planned X2 plus a human exemption for X1's unrecorded EIG row."""
        x2=copy.deepcopy(fixture()['state']['experiments'][-1]);x2['id']='X2';x2['preregistration']['id']='PRE-X2'
        x2['reissue_authorization']=dict(kind='override',reviewer='PI',reason='a completed row predates the EIG rule',source='session 2026-12-08',scope='*',expires_at=expires_at,max_extra_runs=0,max_extra_hours=0,clear=list(clear),targets=list(targets))
        out['experiments'].append(x2)
        empty=dict(scheduler,eig_calibration=dict(records=[]))
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        return x2,empty,resources(out,tmp.name,arm='Psi')

    def test_missing_eig_blocks_dispatch_without_a_human_exemption(self):
        out,ledger,scheduler=self.simulate('positive')
        x2,empty,m=self.exempt(out,scheduler);x2.pop('reissue_authorization')
        self.assertTrue(sc.check_state(out).ok)
        r=ex.issue(out,'X2',m,ledger,scheduler=empty,now=100)
        self.assertEqual(r['status'],'HOLD');self.assertIn('MISSING_EIG: X1',r['errors'][0])

    def test_human_exemption_releases_a_named_missing_eig_row(self):
        out,ledger,scheduler=self.simulate('positive')
        _,empty,m=self.exempt(out,scheduler)
        r=ex.issue(out,'X2',m,ledger,scheduler=empty,now=100)
        self.assertEqual(r['status'],'PASS',r)
        self.assertEqual(r['receipt']['override']['targets'],['X1'])
        self.assertEqual(ex.run(out,'X2',m,r['receipt'],ledger,scheduler=empty,execute=False,now=101)['status'],'PASS')

    def test_exemption_cannot_release_an_unnamed_missing_eig_row(self):
        out,ledger,scheduler=self.simulate('positive')
        _,empty,m=self.exempt(out,scheduler,targets=('X9',))
        r=ex.issue(out,'X2',m,ledger,scheduler=empty,now=100)
        self.assertEqual(r['status'],'HOLD');self.assertIn('MISSING_EIG: X1',r['errors'][0])

    def test_exemption_expires(self):
        out,ledger,scheduler=self.simulate('positive')
        _,empty,m=self.exempt(out,scheduler,expires_at=50)
        self.assertEqual(ex.issue(out,'X2',m,ledger,scheduler=empty,now=100)['status'],'HOLD')

    def test_exemption_changed_after_issue_voids_the_receipt(self):
        out,ledger,scheduler=self.simulate('positive')
        x2,empty,m=self.exempt(out,scheduler)
        r=ex.issue(out,'X2',m,ledger,scheduler=empty,now=100)
        self.assertEqual(r['status'],'PASS',r)
        x2['reissue_authorization']['reason']='reworded after issue'
        changed=ex.run(out,'X2',m,r['receipt'],ledger,scheduler=empty,execute=False,now=101)
        self.assertIn('EXEMPTION_CHANGED',changed['errors'][0])

    def test_missing_eig_exemption_requires_targets(self):
        bad=dict(kind='override',reviewer='PI',reason='legacy row',source='session 2026-12-08',scope='*',expires_at=10,max_extra_runs=0,max_extra_hours=0,clear=['MISSING_EIG'])
        self.assertTrue(any('targets' in e for e in eg.reissue_shape_errors(bad)))
        bad['targets']=['X1'];self.assertEqual(eg.reissue_shape_errors(bad),[])
        bad['clear']=['STALE_SCHEDULER']
        self.assertTrue(any('targets' in e for e in eg.reissue_shape_errors(bad)))


if __name__ == '__main__': unittest.main()


class TestMalformedReceipt(unittest.TestCase):
    """B-5: a malformed outcome_analysis must be a FAIL, never an exception."""

    def test_a_malformed_receipt_is_reported_not_raised(self):
        import json
        import execution_gate as eg
        state = json.loads(
            (eg.ROOT / "examples/preflight-identifiability/ct-mri.json").read_text(
                encoding="utf-8"))["state"]
        experiment = state["experiments"][-1]
        experiment.update(status="done",
                          outcome_analysis={"audit_trail": "x",
                                            "analysis": {"experiment_id": experiment["id"]}})
        delta = {"claim_status_changes": [], "uncertainty_changes": [],
                 "hypothesis_status_changes": [], "new_uncertainties": [],
                 "unexpected_observations": 0}
        scheduler = {"state_version": state["state_version"], "next_actions": [],
                     "eig_calibration": {"records": [
                         {"experiment": experiment["id"],
                          "predicted_information_gain": "high", "observed_delta": delta,
                          "actual_information_gain": "zero"}]}}
        result = eg.scheduler_check(state, scheduler)
        self.assertEqual(result["status"], "FAIL", result)
        self.assertTrue(any("EIG_SOURCE_MALFORMED" in item or "STATE_INVALID" in item
                            for item in result["errors"]), result["errors"])


class DefaultBudgetTemplate(unittest.TestCase):
    """默认 GPU 预算的唯一定义处是协议模板；受 pin 保护，防止被静默改回。"""

    def test_the_protocol_template_defaults_to_forty_eight_gpu_hours(self):
        import json
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        document = json.loads((root / "templates" / "preflight-protocol.template.json")
                              .read_text(encoding="utf-8"))
        self.assertEqual(document["budget_hours"], 48)
        # pilot 仍是廉价校准闸门，不随正式预算一起抬高
        self.assertLessEqual(document["pilot"]["max_hours"], 1)
        self.assertEqual(document["pilot"]["max_runs"], 1)
        errors = eg.schema_errors(document, "preflight-protocol.schema.json")
        self.assertFalse(errors, errors)


if __name__ == "__main__":
    unittest.main()
