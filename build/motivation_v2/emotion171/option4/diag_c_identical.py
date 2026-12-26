from pathlib import Path
import json, sys
HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[3]
sys.path.insert(0,str(ROOT/'build'/'motivation_v2'/'emotion171'))
import behavior_acceptance_pilot3 as P3, t7_inject as T7
from transformers import AutoTokenizer
prompts=json.loads((ROOT/'data/reports/motivation_v2/behavior_prompts_v1.json').read_text(encoding='utf-8'))['prompts']
cal=json.loads((ROOT/'data/generated/calib_qwen36/calib.json').read_text(encoding='utf-8'))['layers']['19']
reg=json.loads((ROOT/'data/generated/emotion171/registration.json').read_text(encoding='utf-8'))
slot=int(reg['slots']['positive']['jealous'])
tok=AutoTokenizer.from_pretrained(ROOT/'data/models/tokenizer_qwen36')
eng=T7.Engine(P3.build_argv())
try:
    print('READY',P3.wait_ready(eng)[:80],flush=True)
    for c in (0.1,0.2,0.3,0.5):
        u=T7.build_unit(cal,slot,c)
        r=P3.T7B.ask(eng,tok,prompts[0]['text'],T7.steer_line(9990+int(c*10),[u]),16)
        print(c,'alpha',u['alpha_abs'],'ack',r['steer_ack'][:80],'audit_sat',r['audit'].get('clamp_hit_sat'),'tokens',r['tokens'][:12],flush=True)
finally:
    eng.close()
