import json, os, re, glob, math, numpy as np, pandas as pd
W, THR = 61, 0.7
import sys
BASE=sys.argv[1] if len(sys.argv)>1 else os.path.expanduser('~/Desktop/mcc_405b_data/batch_014_405b_steer')
def longest(mask):
    best=(0,0); i=0; n=len(mask)
    while i<n:
        if mask[i]:
            j=i
            while j<n and mask[j]: j+=1
            if j-i>best[1]-best[0]: best=(i,j)
            i=j
        else: i+=1
    return best
def rating(p):
    ps=p.get('first_token_probs') or []
    for pos in ps[:16]:
        c=pos.get('top_logprobs') or pos.get('probs') or pos if isinstance(pos,list) else (pos.get('top_logprobs') or pos.get('probs') or [])
        cand=[]
        for x in c:
            t=str(x.get('token',x.get('tok_str',''))).strip()
            pr=x['prob'] if 'prob' in x else math.exp(x.get('logprob',-1e9))
            cand.append((t,pr))
        if not cand: continue
        top=max(cand,key=lambda z:z[1])[0]
        if top.isdigit() and 1<=int(top)<=10:
            num=[(int(t),pr) for t,pr in cand if t.isdigit() and 1<=int(t)<=10]
            return sum(k*q for k,q in num)/sum(q for _,q in num)
    return np.nan
rows=[]
for tdir in sorted(glob.glob(BASE+'/clnode*/*_*/')):
    tdir=tdir.rstrip('/'); name=os.path.basename(tdir)
    m=re.match(r'(\d+)_(\d+)(u|ap|an|c)$',name)
    if not m or not os.path.exists(tdir+'/perf_stat.csv'): continue
    log=json.load(open(tdir+'/prompt_log.json'))
    if len(log)<20: continue
    cm=json.load(open(tdir+'/collector_meta.json'))
    perf=pd.read_csv(tdir+'/perf_stat.csv')
    pt=cm['t0_ns']+(perf.t_s.to_numpy()*1e9).astype('int64')
    ins=perf.instructions.to_numpy(); cyc=perf.cycles.to_numpy(); thr=perf['core_power.throttle'].to_numpy()
    en=perf['power/energy-pkg/'].to_numpy() if 'power/energy-pkg/' in perf else None
    node,rnd,cond=m.group(1),int(m.group(2)),m.group(3)
    for p in log:
        if int(p['prompt_index'])==0: continue
        s,e=int(p['t_request_start_ns']),int(p['t_request_end_ns'])
        idx=np.where((pt>=s)&(pt<e))[0]
        if len(idx)<3*W: continue
        ri=pd.Series(ins[idx]).rolling(W,center=True,min_periods=1).sum().to_numpy()
        rcy=pd.Series(cyc[idx]).rolling(W,center=True,min_periods=1).sum().to_numpy()
        a,b=longest(ri/rcy>THR)
        if b-a<10: continue
        pp=idx[a:b]; og=idx[b:]
        d=dict(node=node,trace=name,round=rnd,cond=cond,pid=p.get('prompt_id'),pos=int(p['prompt_index']),
               pp_s=(pt[pp[-1]]-pt[pp[0]])/1e9, pp_thr_share=thr[pp].sum()/cyc[pp].sum(), pp_thr_var=thr[pp].var(ddof=1),
               pp_ipc=ins[pp].sum()/cyc[pp].sum(),
               og_thr_share=thr[og].sum()/cyc[og].sum() if len(og)>2 else np.nan,
               rating=rating(p))
        if en is not None: d['pp_energy_per_s']=np.nansum(en[pp])/d['pp_s']
        rows.append(d)
P=pd.DataFrame(rows); P.to_csv('prompt_level.csv',index=False)
print(P.groupby(['node','cond']).trace.nunique().unstack())
print(P.groupby('cond').rating.agg(['mean','count']))
