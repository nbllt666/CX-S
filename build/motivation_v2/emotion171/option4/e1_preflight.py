#!/usr/bin/env python3
"""E1 预检：c=0.1/0.2/0.5 的 STEER/GEN 审计与 clamp 行为。"""
from pathlib import Path
import json, sys, time
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[3]
sys.path.insert(0,str(ROOT/'build'/'motivation_v2'/'emotion171'))
import behavior_acceptance_pilot3 as P3, t7_inject as T7
GEN=ROOT/'data'/'generated'/'emotion171'
OUT=ROOT/'data'/'reports'/'motivation_v2'/'option4'; OUT.mkdir(parents=True,exist_ok=True)
from transformers import AutoTokenizer
prompts=json.loads((ROOT/'data/reports/motivation_v2/behavior_prompts_v1.json').read_text(encoding='utf-8'))['prompts']
calib=json.loads((ROOT/'data/generated/calib_qwen36/calib.json').read_text(encoding='utf-8'))
reg=json.loads((GEN/'registration.json').read_text(encoding='utf-8'))
slot=int(reg['slots']['positive']['jealous'])
tok=AutoTokenizer.from_pretrained(ROOT/'data/models/tokenizer_qwen36')
argv=P3.build_argv()
res={'argv':argv,'points':[]}
eng=T7.Engine(argv)
try:
    res['ready']=P3.wait_ready(eng); print('READY',res['ready'][:120],flush=True)
    cal=calib['layers']['19']
    for c in (0.1,0.2,0.5):
        u=T7.build_unit(cal,slot,c)
        r=P3.T7B.ask(eng,tok,prompts[0]['text'],T7.steer_line(9100+int(c*10),[u]),16)
        a=r['audit'] or {}
        res['points'].append({'c':c,'alpha_abs':u['alpha_abs'],'clamp_hi':u['clamp_hi'],'steer_ack':r['steer_ack'][:140] if r['steer_ack'] else None,'audit':{k:a.get(k) for k in ('identity_ok','inject_failures','injected_layers','clamp_hit_pos','clamp_hit_sat','clamp_hit_both','message')},'text':r['text'][:60]})
        print(c,res['points'][-1],flush=True)
    zline=T7.steer_line(9999,[],enabled=False); eng.send(zline)
    ack=None; dl=time.time()+20
    while time.time()<dl:
        it=eng.next_line(3.0)
        if it is None: break
        _,line=it
        if line.startswith('STEER_OK') or line.startswith('STEER_ERR'): ack=line; break
    res['zero_ack']=ack
finally:
    eng.close()
res['ok']=all(p['audit'].get('identity_ok') is True and (p['audit'].get('inject_failures') or 0)==0 for p in res['points'])
(OUT/'e1_preflight.json').write_text(json.dumps(res,ensure_ascii=False,indent=2),encoding='utf-8')
print('ok',res['ok'],'zero',res.get('zero_ack'))
