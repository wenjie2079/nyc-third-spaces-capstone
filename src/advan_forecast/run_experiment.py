"""Run the NYC 13-week visitation-pattern experiment using only Advan."""
import argparse
import html
import json
import warnings
from pathlib import Path

from prepare import BOROUGHS, CATEGORIES, DEFAULT_CACHE, WORKSPACE
import duckdb
import numpy as np
import pandas as pd
from catboost import CatBoostClassifier
from sklearn.metrics import average_precision_score
import plotly.graph_objects as go

H = 13
K = 100
CODES = list(CATEGORIES)
COUNTIES = list(BOROUGHS)
FEATURES = ['current_score','recent_gain','recent_high_share','valid_weeks',
            'calendar_sin','calendar_cos','category','borough']
FEATURES += [f'{k}_{suffix}' for k in ('dwell','freq','visits','visitors','weekend')
             for suffix in ('4w','13w','26w','change','same_season')]
CAT_COLS = ['category','borough']
BASES = {'recent_behavior':'current_score','recent_growth':'recent_gain','foot_traffic':'visits_13w'}
SPECS = {
    'catboost_full_depth4': ('2021-01-04',4),
    'catboost_full_depth6': ('2021-01-04',6),
    'catboost_late_depth4': ('2023-07-03',4),
    'catboost_late_depth6': ('2023-07-03',6),
}
VALIDATION = ['2025-01-06','2025-04-07','2025-07-07','2025-09-29']
TEST = ['2026-01-05','2026-04-06','2026-07-06','2026-07-27']
LAST_FIT_OUTCOME = pd.Timestamp('2024-12-29')

def median(arr):
    with warnings.catch_warnings():
        warnings.simplefilter('ignore',RuntimeWarning)
        return np.nanmedian(arr,axis=1)

def percentile(reference, values):
    valid = np.isfinite(reference)
    if valid.sum()<30:
        return np.full(values.shape,np.nan,dtype=np.float32)
    ref=np.sort(reference[valid])
    ranks=np.full(values.shape,np.nan,dtype=np.float32)
    mask=np.isfinite(values)
    x=values[mask]
    ranks[mask]=50*(np.searchsorted(ref,x,'left')+np.searchsorted(ref,x,'right'))/len(ref)
    return ranks

class WeeklyPanel:
    def __init__(self, file):
        db=duckdb.connect()
        db.execute("SET threads = 5")
        db.read_parquet(str(file)).create_view('weekly')
        df=db.sql('select id_store,week,naics,county,dwell,alt_dwell,frequency,visits,visitors,weekend from weekly').df()
        self.latest=db.execute("select id_store, name, address, lat, lon from weekly where week=(select max(week) from weekly)").df()
        db.close()
        self.ids=pd.Index(df.id_store.unique()).sort_values()
        self.weeks=pd.DatetimeIndex(df.week.unique()).sort_values()
        expected=pd.date_range('2021-01-04','2026-10-19',freq='W-MON')
        if not self.weeks.equals(expected):
            raise ValueError('Prepared file does not contain all 303 required weeks')
        ip=self.ids.get_indexer(df.id_store)
        it=self.weeks.get_indexer(df.week)
        shape=(len(self.ids),len(self.weeks))
        self.cat=np.full(shape,-1,dtype=np.int8)
        self.county=np.full(shape,-1,dtype=np.int8)
        self.cat[ip,it]=pd.Categorical(df.naics,categories=CODES).codes
        self.county[ip,it]=pd.Categorical(df.county,categories=COUNTIES).codes
        self.data={}
        for src,dst in [('dwell','dwell'),('alt_dwell','alt_dwell'),('frequency','freq'),
                        ('visits','visits'),('visitors','visitors'),('weekend','weekend')]:
            a=np.full(shape,np.nan,dtype=np.float32)
            vals=df[src].to_numpy(dtype=np.float32)
            a[ip,it]=np.log1p(vals) if dst in ('visits','visitors') else vals
            self.data[dst]=a
        print(f'Panel: {len(df):,} rows, {len(self.ids):,} distinct place IDs',flush=True)

    def snapshot(self, start, alternate=False, label=True):
        start=pd.Timestamp(start)
        cut=int(self.weeks.searchsorted(start))
        if cut<52 or self.weeks[cut-1]+pd.Timedelta(days=7)!=start:
            raise ValueError(f'Invalid forecast origin: {start}')
        if label and cut+H>len(self.weeks):
            raise ValueError('Requested target lacks 13 calendar weeks')
        end=cut+H if label else cut
        left=cut-52
        cat=self.cat[:,cut-1]
        idx=np.flatnonzero(cat>=0)
        group=cat[idx]
        const_cat=self.cat[idx,left:end]==group[:,None]
        d=np.where(const_cat,self.data['alt_dwell' if alternate else 'dwell'][idx,left:end],np.nan)
        f=np.where(const_cat,self.data['freq'][idx,left:end],np.nan)
        both=np.isfinite(d)&np.isfinite(f)
        d[~both]=np.nan
        f[~both]=np.nan
        window=np.full((len(idx),end-cut+H),np.nan,dtype=np.float32)
        high=np.zeros(window.shape,dtype=bool)
        for c in np.unique(group):
            rows=group==c
            dp=percentile(d[rows,:52],d[rows,52-H:])
            fp=percentile(f[rows,:52],f[rows,52-H:])
            score=(dp+fp)/2
            window[rows]=score
            high[rows]=(score>=75)&(dp>=50)&(fp>=50)
        past=window[:,:H]
        valid=np.isfinite(past).sum(axis=1)
        past_high=high[:,:H].sum(axis=1)
        keep=(valid>=10)&(3*past_high<valid)
        idx=idx[keep]
        const_cat=const_cat[keep,:52]
        group=group[keep]
        past=past[keep]
        theme={
            'id_store':self.ids[idx],
            'forecast_start':start,
            'forecast_end':start+pd.Timedelta(days=7*H-1),
            'category':pd.Categorical.from_codes(group,list(CATEGORIES.values())),
            'borough':pd.Categorical.from_codes(self.county[idx,cut-1],list(BOROUGHS.values())),
            'current_score':median(past),
            'recent_gain':median(past[:,-4:])-median(past[:,:-4]),
            'valid_weeks':valid[keep],
            'recent_high_share':past_high[keep]/valid[keep],
            'calendar_sin':np.sin(2*np.pi*(start.dayofyear-1)/365.2425),
            'calendar_cos':np.cos(2*np.pi*(start.dayofyear-1)/365.2425),
        }
        for key,values in [('dwell',d[keep,:52]),('freq',f[keep,:52])]+[
                (k,np.where(const_cat,self.data[k][idx,left:cut],np.nan))
                for k in ('visits','visitors','weekend')]:
            for n in (4,13,26):
                theme[f'{key}_{n}w']=median(values[:,-n:])
            theme[f'{key}_change']=theme[f'{key}_4w']-median(values[:,-13:-4])
            # Prior year's same season ending on the week before the forecast.
            if left>=13:
                season_slice=self.data['alt_dwell' if alternate and key=='dwell' else key][idx,left-13:left]
                comparable=self.cat[idx,left-13:left]==group[:,None]
                theme[f'{key}_same_season']=median(np.where(comparable,season_slice,np.nan))
            else:
                theme[f'{key}_same_season']=np.nan
        if label:
            future=window[keep,H:]
            fut_n=np.isfinite(future).sum(axis=1)
            fut_high=high[keep,H:].sum(axis=1)
            theme['future_valid_weeks']=fut_n
            theme['future_high_weeks']=fut_high
            theme['target']=np.where(fut_n>=10,(3*fut_high>=2*fut_n).astype(np.float32),np.nan)
        return pd.DataFrame(theme)

def model_inputs(frame):
    return frame[FEATURES]

def fit_models(dev):
    trained={}
    for name,(start,depth) in SPECS.items():
        train=dev.loc[dev.forecast_start.ge(start) & dev.target.notna()]
        if train.empty or train.target.nunique()!=2 or train.forecast_end.max()>LAST_FIT_OUTCOME:
            raise ValueError('Training data is invalid or exceeds the development boundary')
        model=CatBoostClassifier(iterations=275,learning_rate=.08,depth=depth,thread_count=6,
                                 random_seed=42,verbose=False,allow_writing_files=False)
        model.fit(model_inputs(train),train.target.astype('int8'),cat_features=CAT_COLS)
        trained[name]=model
        print(f'{name}: {len(train):,} development rows, {int(train.target.sum()):,} positives',flush=True)
    return trained

def score_all(frame, trained):
    scores=frame.copy()
    for name,col in BASES.items():
        scores[name]=scores[col]
    for name,model in trained.items():
        scores[name]=model.predict_proba(model_inputs(frame))[:,1]
    return scores

def ranked(df, method):
    return df.sort_values([method,'id_store'],ascending=[False,True],na_position='last')

def metrics(df,method,phase):
    all_ranked=ranked(df,method)
    observed=all_ranked.loc[all_ranked.target.notna()]
    top=all_ranked.head(K)
    hits=int(top.target.eq(1).sum())
    observed_n=int(top.target.notna().sum())
    columns=dict(phase=phase,forecast_start=df.forecast_start.iloc[0].date(),
                 forecast_end=df.forecast_end.iloc[0].date(),method=method,
                 eligible=len(df),observed=len(observed),all_positives=int(observed.target.sum()),
                 top_n=len(top),hits=hits,below_threshold=observed_n-hits,unknown=len(top)-observed_n,
                 known_hit_rate=hits/len(top),hit_rate_observed=hits/observed_n if observed_n else np.nan)
    non_missing=observed.dropna(subset=[method])
    columns['average_precision']=average_precision_score(non_missing.target,non_missing[method])
    return columns

def candidate_map(df,method,path):
    fig=go.Figure()
    for b in BOROUGHS.values():
        group=df.loc[df.borough.eq(b)].head(100)
        if group.empty:
            continue
        labels=[f'#{r.rank} {html.escape(str(r.name))}<br>{html.escape(str(r.address))}<br>{html.escape(str(r.category))}'
                for r in group.itertuples()]
        fig.add_trace(go.Scattermap(lat=group.lat,lon=group.lon,name=b,mode='markers',
                                    marker={'size':11},text=labels,
                                    hovertemplate='%{text}<extra></extra>'))
    fig.update_layout(map={'style':'carto-positron','center':{'lat':40.705,'lon':-73.97},'zoom':9.3},
                     height=660,margin={'l':0,'r':0,'t':5,'b':0},legend={'orientation':'h'})
    intro=f'<h1>NYC third-space candidates</h1><p>Top 100 forecast from October 26, 2026 to January 24, 2027.</p><p>Ranking method: {html.escape(method)}. Scores describe future visitation patterns. Map tiles require internet access.</p>'
    path.write_text('<!doctype html><html lang="en"><meta charset="utf-8"><title>NYC third-space candidates</title><body style="font:16px system-ui;max-width:1200px;margin:30px auto;padding:0 15px">'+intro+
                    fig.to_html(full_html=False,include_plotlyjs=True)+'</body></html>',encoding='utf-8')

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--cache',type=Path,default=DEFAULT_CACHE)
    parser.add_argument('--out',type=Path,default=WORKSPACE/'outputs'/'advan_forecast')
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    panel=WeeklyPanel(args.cache)
    anchors=pd.date_range('2022-01-03','2024-12-29',freq='4W-MON')
    anchors=[d for d in anchors if d+pd.Timedelta(days=7*H-1)<=LAST_FIT_OUTCOME]
    frames=[]
    for d in anchors:
        frames.append(panel.snapshot(d))
        if len(frames)%6==0:
            print(f'Prepared {len(frames)}/{len(anchors)} development origins',flush=True)
    dev=pd.concat(frames,ignore_index=True)
    del frames
    trained=fit_models(dev)
    del dev
    methods=list(BASES)+list(trained)
    validation=[]
    for start in VALIDATION:
        s=score_all(panel.snapshot(start),trained)
        validation.extend(metrics(s,m,'2025 selection') for m in methods)
    val=pd.DataFrame(validation)
    selection=val.groupby('method').agg(mean_known_hit_rate=('known_hit_rate','mean'),
                mean_average_precision=('average_precision','mean')).sort_values(
                ['mean_known_hit_rate','mean_average_precision'],ascending=False)
    winner=selection.index[0]
    val.to_csv(args.out/'2025_model_selection.csv',index=False,encoding='utf-8-sig')
    config={'forecast_weeks':H,'top_k':K,'purpose':'forecast Advan visitation-pattern proxy',
            'development_data_start':'2021-01-04','development_outcome_end':str(LAST_FIT_OUTCOME.date()),
            'validation_starts':VALIDATION,'test_starts':TEST,'frozen_method':winner,
            'selection_rule':'Mean known hits per top 100. Mean AP breaks ties.',
            'high_week_rule':'Dwell and frequency percentile both >= 50 and their mean >= 75',
            'minimum_valid_weeks':10,'eligible_rule':'Past high week share < 1/3',
            'outcome_rule':'Future high week share >= 2/3 with at least 10 valid weeks',
            'dwell_bin':'21-60 minutes','historical_reference_weeks':52,
            'no_test_retraining':True,'catboost_specs':SPECS}
    config_path=args.out/'frozen_protocol.json'
    config_path.write_text(json.dumps(config,indent=2),encoding='utf-8')
    print('2025 selected:',winner,flush=True)
    print(selection.round(4).to_string(),flush=True)
    if winner in trained:
        trained[winner].save_model(str(args.out/'selected_catboost.cbm'))
    tests=[]
    top_results=[]
    groups=[]
    for start in TEST:
        s=score_all(panel.snapshot(start),trained)
        tests.extend(metrics(s,m,'2026 holdout') for m in methods)
        top=ranked(s,winner).head(K).copy()
        top['rank']=np.arange(1,len(top)+1)
        top['outcome']=np.select([top.target.eq(1),top.target.eq(0)],['hit','below_threshold'],
                                 default='insufficient_data')
        top['ranking_score']=top[winner]
        top_results.append(top[['forecast_start','forecast_end','rank','id_store','category','borough',
                                 'ranking_score','future_valid_weeks','future_high_weeks','outcome']])
        for dim in ['category','borough']:
            for group, subset in top.groupby(dim,observed=True):
                groups.append(dict(forecast_start=start,dimension=dim,group=group,ranked=len(subset),
                                   hits=int(subset.target.eq(1).sum()),unknown=int(subset.target.isna().sum())))
        print(f'2026 {start}: {int(top.target.eq(1).sum())}/{len(top)} known hits',flush=True)
    test=pd.DataFrame(tests)
    test.to_csv(args.out/'2026_holdout_metrics.csv',index=False,encoding='utf-8-sig')
    pd.concat(top_results,ignore_index=True).to_csv(args.out/'2026_holdout_top100.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(groups).to_csv(args.out/'2026_holdout_subgroups.csv',index=False,encoding='utf-8-sig')
    as_of=panel.weeks[-1]+pd.Timedelta(days=7)
    end=score_all(panel.snapshot(as_of,label=False),trained)
    alt=panel.snapshot(as_of,alternate=True,label=False)
    # Sensitivity of eligibility; the outcome/model still uses the primary dwell bin.
    final=ranked(end,winner).merge(panel.latest,on='id_store',how='left',validate='one_to_one')
    final['rank']=np.arange(1,len(final)+1)
    final['ranking_score']=final[winner]
    final['rank_in_category']=final.groupby('category',observed=True).cumcount()+1
    final['eligible_with_21_240_dwell_bin']=final.id_store.isin(alt.id_store)
    fields=['rank','rank_in_category','id_store','name','address','lat','lon','borough','category',
            'forecast_start','forecast_end','ranking_score','current_score','recent_gain','valid_weeks',
            'recent_high_share','dwell_13w','freq_13w','eligible_with_21_240_dwell_bin']
    final[fields].to_csv(args.out/'latest_candidate_ranking.csv',index=False,encoding='utf-8-sig')
    candidate_map(final.head(K),winner,args.out/'latest_candidate_map.html')
    print(f'Latest: {len(final):,} candidates, {int(final.head(K).eligible_with_21_240_dwell_bin.sum())} top 100 also eligible under alternative dwell bin',flush=True)
    print(test.groupby('method')[['known_hit_rate','average_precision']].mean().round(4).to_string(),flush=True)

if __name__=='__main__':
    main()
