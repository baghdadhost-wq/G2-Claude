"""Inventory how g2flash's 2.3.0.24 dependencies and patch sites map onto 2.5.0.14.

    python3 tools/port_g2flash.py G2FLASH_DIR MAIN_2_3_0_24 MAIN_2_5_0_14 [--json out.json]

Read-only analysis: it writes nothing into any firmware image. A "located" result
is a candidate for manual review, never an address to patch blindly.
"""
import argparse
import sys,json,struct,collections
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import port_addresses as p
BASE=0x438000
ap=argparse.ArgumentParser(description=__doc__); ap.add_argument('g2flash'); ap.add_argument('old'); ap.add_argument('new'); ap.add_argument('--json')
args=ap.parse_args()
a=open(args.old,'rb').read(); b=open(args.new,'rb').read()
abi=json.load(open(args.g2flash+'/patches/stock_abi_230.json'))
def try_code(addr, pre_list=(0,8,16,24)):
    for pre in pre_list:
        off=(addr&~1)-BASE-pre
        if off<0: continue
        for size in (32,48,64,96):
            hits=[m.start() for m in p.pattern(a,off,size).finditer(b) if m.start()%2==0]
            if len(hits)==1: return hits[0]+pre+BASE+(addr&1),f'code{pre}/{size}'
    return None,None
res=collections.Counter(); rows=[]
for d in abi['dependencies']:
    addr=int(d['new'],16)
    if not (BASE<=addr<BASE+len(a)):
        rows.append((d['new'],'non-main',None)); res['non-main (RAM/peripheral)']+=1; continue
    hit,how=try_code(addr)
    if hit is None:
        try:
            c=p.by_callers(a,b,addr&~1)
            if c: hit,how=c|(addr&1),'callers'
        except Exception: pass
    rows.append((d['new'],how,hit)); res['ported' if hit else 'unresolved']+=1
sites=collections.Counter(); srows=[]
for s in abi['patch_sites']:
    addr=int(s['address'],16); hit,how=try_code(addr)
    ok = hit is not None and b[hit-BASE:hit-BASE+s['write_size']].hex()==s['old'] 
    srows.append((s['address'],hit and hex(hit),ok)); sites['site ported, bytes identical' if ok else ('site ported, bytes differ' if hit else 'site unresolved')]+=1
print('dependencies',len(abi['dependencies']),dict(res))
print('patch sites',len(abi['patch_sites']),dict(sites))
if args.json: json.dump({'deps':rows,'sites':srows},open(args.json,'w'),indent=0)
