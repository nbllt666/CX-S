import sys
sys.path.insert(0, r"C:\CX-S")
from tests.test_steering import make_orchestrator, PAIRS
from cx_steer.ids import load_pairs
from cx_steer.profiles import get_profile
from pathlib import Path
import tempfile
p=get_profile("qwen4-35b-a3b")
print("injectable", list(p.injectable_layers)[:5], "...", list(p.injectable_layers)[-5:])
print("groups", [(l,p.group_of(l)) for l in [1,2,10,20,30,31,32,39]])
print("pairs", PAIRS["valence_pair"])
o=make_orchestrator(p, Path(tempfile.mkdtemp()))
for layers in ([{"layer":30,"dirs":[{"id":"valence_pos"}]},{"layer":31,"dirs":[{"id":"valence_neg"}]}],
               [{"layer":30,"dirs":[{"id":"valence_pos"}]},{"layer":32,"dirs":[{"id":"valence_neg"}]}]):
    try:
        plan=o.prepare({"enabled":True,"layers":layers},request_id=1)
        print("layers",[x["layer"] for x in layers],"-> plan units",len(plan.units),"degraded",plan.degraded,plan.degraded_reason)
    except Exception as e:
        print("layers",[x["layer"] for x in layers],"-> RAISE",type(e).__name__,getattr(e,"code",None),e)
