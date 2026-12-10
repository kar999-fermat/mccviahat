import pandas as pd, numpy as np, itertools
P=pd.read_csv('prompt_level.csv')
meas=[m for m in ['pp_thr_share','pp_thr_var','pp_ipc','pp_energy_per_s','og_thr_share','pp_s'] if m in P]
T=P.groupby(['node','round','cond'])[meas].mean().reset_index()
rng=np.random.default_rng(0)
def test(a,b):
    W=T.pivot_table(index=['node','round'],columns='cond',values=meas)
    out=[]
    for m in meas:
        d=(W[m][a]/W[m][b]-1).dropna()*100
        if len(d)==0: continue
        obs=d.mean(); signs=rng.choice([-1,1],size=(20000,len(d)))
        p=(np.abs((signs*d.values).mean(1))>=abs(obs)-1e-12).mean()
        out.append((f'{a} vs {b}',m,len(d),round(obs,3),f'{(d>0).sum()}/{len(d)}',round(p,3)))
    return out
res=[]
for a,b in [('ap','an'),('ap','u'),('an','u'),('c','u'),('ap','c')]:
    res+=test(a,b)
R=pd.DataFrame(res,columns=['comparison','measure','rounds','mean_diff_%','higher_in','p'])
pd.set_option('display.width',200); print(R.to_string(index=False))
R.to_csv('early_compare.csv',index=False)
