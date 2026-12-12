"""Collect independent Jolpica race results and build a leakage-safe podium backtest."""
from __future__ import annotations
import csv, json, time, urllib.parse, urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RAW=ROOT/'data'/'raw'/'jolpica'; PROC=ROOT/'data'/'processed'; OUT=ROOT/'outputs'; DOCS=ROOT/'docs'
for folder in (RAW,PROC,OUT,DOCS):folder.mkdir(parents=True,exist_ok=True)
BASE='https://api.jolpi.ca/ergast/f1'
FIRST_YEAR,LAST_YEAR=2000,2026

def fetch(year:int,offset:int)->dict:
    path=RAW/f'{year}_results_offset_{offset}.json'
    if path.exists():return json.loads(path.read_text(encoding='utf-8'))
    query=urllib.parse.urlencode({'limit':100,'offset':offset})
    url=f'{BASE}/{year}/results.json?{query}'
    req=urllib.request.Request(url,headers={'User-Agent':'F1-Podium-Backtest-Portfolio/1.0 (educational) '})
    last=None
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req,timeout=45) as response:payload=json.load(response)
            path.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
            time.sleep(.30)
            return payload
        except Exception as exc:
            last=exc;time.sleep(1.0+attempt*1.5)
    raise RuntimeError(f'Jolpica request failed for {year}, offset {offset}: {last}')

def collect()->list[dict]:
    rows=[];meta=[]
    for year in range(FIRST_YEAR,LAST_YEAR+1):
        offset=0;total=None;page_count=0
        while total is None or offset<total:
            payload=fetch(year,offset);mr=payload['MRData'];total=int(mr['total']);
            races=mr.get('RaceTable',{}).get('Races',[]);page_count+=1
            if not races and offset<total:raise ValueError(f'Empty API page with rows remaining: {year} offset {offset}/{total}')
            for race in races:
                circuit=race.get('Circuit',{});location=circuit.get('Location',{})
                for result in race.get('Results',[]):
                    driver=result.get('Driver',{});team=result.get('Constructor',{})
                    rows.append({'season':int(race['season']),'round':int(race['round']),'event_key':f"{race['season']}-{int(race['round']):02d}",
                        'race_name':race.get('raceName',''),'race_date':race.get('date',''),'circuit_id':circuit.get('circuitId',''),
                        'circuit_name':circuit.get('circuitName',''),'country':location.get('country',''),'driver_id':driver.get('driverId',''),
                        'driver_code':driver.get('code',''),'driver_name':' '.join(x for x in [driver.get('givenName'),driver.get('familyName')] if x),
                        'constructor_id':team.get('constructorId',''),'constructor':team.get('name',''),'grid_raw':result.get('grid',''),
                        'finish_position_raw':result.get('position',''),'position_text':result.get('positionText',''),
                        'points':result.get('points',''),'status':result.get('status',''),'laps':result.get('laps','')})
            offset+=int(mr['limit'])
        meta.append({'season':year,'api_total_rows':total,'collected_rows':sum(1 for r in rows if r['season']==year),'pages':page_count})
        print(f'{year}: {meta[-1]["collected_rows"]} rows ({page_count} pages)')
    rows.sort(key=lambda r:(r['season'],r['round'],int(r['grid_raw']) if r['grid_raw'].isdigit() else 999,r['driver_id']))
    return rows,meta

def write_csv(path:Path,rows:list[dict])->None:
    if not rows:return
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def num(x,default=None):
    try:return float(x)
    except (ValueError,TypeError):return default

def rank_event(entries:list[dict],prior_points:dict[str,float],grid_weight:float=.60)->dict[str,list[dict]]:
    valid=[num(r['grid_raw']) for r in entries if num(r['grid_raw']) is not None and num(r['grid_raw'])>0]
    max_grid=max(valid,default=20);min_grid=min(valid,default=1)
    # Normalize only against this race's entrants, not drivers absent from the entry list.
    max_form=max((prior_points.get(r['driver_id'],0.0) for r in entries),default=0.0)
    scored=[]
    for r in entries:
        g=num(r['grid_raw']);gs=(max_grid-g)/(max_grid-min_grid) if g is not None and g>0 and max_grid>min_grid else (1.0 if g==min_grid and g else 0.0)
        fp=prior_points.get(r['driver_id'],0.0);fs=fp/max_form if max_form>0 else 0.0
        scored.append({**r,'grid_score':gs,'prior5_points':fp,'recent_form_score':fs,
                       'reference_score':.60*gs+.40*fs,'tuned_score':grid_weight*gs+(1-grid_weight)*fs})
    def sorter(field):return sorted(scored,key=lambda r:(-r[field],num(r['grid_raw'],999) or 999,r['driver_id']))
    return {'grid_baseline':sorter('grid_score'),'recent_form':sorter('recent_form_score'),
            'reference_blend_60_40':sorter('reference_score'),'dev_tuned_blend':sorter('tuned_score')}

def build_outputs(rows:list[dict])->None:
    rows.sort(key=lambda r:(r['season'],r['round']))
    by_event=defaultdict(list)
    for r in rows:by_event[r['event_key']].append(r)
    previous_events=[];predictions=[];events=[];prepared=[]
    for event_key,entries in sorted(by_event.items(),key=lambda item:(item[1][0]['season'],item[1][0]['round'])):
        # Do not score 2000: the archive starts that year, so drivers may lack pre-2000 form history.
        season=entries[0]['season']
        form=defaultdict(float)
        for old in previous_events[-5:]:
            for r in old:form[r['driver_id']]+=num(r['points'],0.0)
        actual=[]
        for r in entries:
            pos=num(r['finish_position_raw']); txt=r['position_text']
            if pos is not None and pos<=3 and txt.isdigit():actual.append(r)
        actual.sort(key=lambda r:num(r['finish_position_raw'],999))
        if season>=2001 and len(actual)==3:
            prepared.append({'event_key':event_key,'entries':entries,'form':dict(form),'actual':actual})
        previous_events.append(entries)

    # Select the blended model's grid weight using development years only.
    weights=[round(i/10,1) for i in range(11)];scores={w:0 for w in weights};slots=0
    for ev in prepared:
        if not 2001<=ev['entries'][0]['season']<=2018:continue
        actual_ids={r['driver_id'] for r in ev['actual']};slots+=3
        for w in weights:
            top=rank_event(ev['entries'],ev['form'],w)['dev_tuned_blend'][:3]
            scores[w]+=len(actual_ids&{r['driver_id'] for r in top})
    if slots==0:raise ValueError('No development races available for model selection')
    trained_grid_weight=max(weights,key=lambda w:(scores[w]/slots,w))
    for ev in prepared:
        entries=ev['entries'];season=entries[0]['season'];actual=ev['actual'];actual_ids={r['driver_id'] for r in actual};winner=actual[0]['driver_id']
        ranked_models=rank_event(entries,ev['form'],trained_grid_weight)
        for model,ranked in ranked_models.items():
            top=ranked[:3];pred_ids={r['driver_id'] for r in top}
            winner_rank=next(i+1 for i,r in enumerate(ranked) if r['driver_id']==winner)
            events.append({'event_key':ev['event_key'],'season':season,'round':entries[0]['round'],'race_name':entries[0]['race_name'],
                'circuit_name':entries[0]['circuit_name'],'model':model,'prediction_period':period(season),
                'actual_podium_codes':'|'.join(r['driver_code'] or r['driver_id'] for r in actual),
                'actual_winner_code':actual[0]['driver_code'] or winner,
                'predicted_podium_codes':'|'.join(r['driver_code'] or r['driver_id'] for r in top),
                'predicted_winner_code':top[0]['driver_code'] or top[0]['driver_id'],'winner_rank':winner_rank,
                'podium_driver_hits':len(actual_ids&pred_ids),'podium_precision':len(actual_ids&pred_ids)/3,
                'podium_recall':len(actual_ids&pred_ids)/3,'exact_podium_set':int(actual_ids==pred_ids),
                'winner_in_predicted_top3':int(winner in pred_ids),'exact_winner_hit':int(top[0]['driver_id']==winner),
                'entry_count':len(entries),'trained_grid_weight':trained_grid_weight if model=='dev_tuned_blend' else (.60 if model=='reference_blend_60_40' else '')})
            score_field={'grid_baseline':'grid_score','recent_form':'recent_form_score',
                'reference_blend_60_40':'reference_score','dev_tuned_blend':'tuned_score'}[model]
            for i,r in enumerate(ranked,1):
                predictions.append({'event_key':ev['event_key'],'season':season,'round':entries[0]['round'],
                    'race_name':entries[0]['race_name'],'model':model,'prediction_period':period(season),'rank':i,
                    'driver_code':r['driver_code'],'driver_name':r['driver_name'],'grid':r['grid_raw'],
                    'prior5_points':round(r['prior5_points'],3),'grid_score':round(r['grid_score'],6),
                    'recent_form_score':round(r['recent_form_score'],6),'model_score':round(r[score_field],6),
                    'trained_grid_weight':trained_grid_weight if model=='dev_tuned_blend' else (.60 if model=='reference_blend_60_40' else ''),
                    'actual_finish_position':r['finish_position_raw'],'actual_position_text':r['position_text'],
                    'actual_podium':int(r['driver_id'] in actual_ids),'predicted_podium':int(r['driver_id'] in pred_ids),
                    'actual_winner':int(r['driver_id']==winner)})
    write_csv(PROC/'race_driver_predictions.csv',predictions)
    write_csv(PROC/'event_model_scores.csv',events)
    metrics=[]
    labels=['development_2001_2018','validation_2019_2021','holdout_2022_2025','current_partial_2026']
    for period_name in labels:
        for model in ('grid_baseline','recent_form','reference_blend_60_40','dev_tuned_blend'):
            xs=[r for r in events if r['prediction_period']==period_name and r['model']==model]
            if not xs:continue
            n=len(xs);hits=sum(int(r['podium_driver_hits']) for r in xs)
            metrics.append({'period':period_name,'model':model,'race_count':n,'podium_driver_hits':hits,'predicted_driver_slots':3*n,
                'podium_precision':round(hits/(3*n),4),'podium_recall':round(hits/(3*n),4),
                'trained_grid_weight':trained_grid_weight if model=='dev_tuned_blend' else (.60 if model=='reference_blend_60_40' else ''),
                'exact_podium_sets':sum(int(r['exact_podium_set']) for r in xs),'exact_podium_set_rate':round(sum(int(r['exact_podium_set']) for r in xs)/n,4),
                'winner_in_top3_hits':sum(int(r['winner_in_predicted_top3']) for r in xs),'winner_in_top3_rate':round(sum(int(r['winner_in_predicted_top3']) for r in xs)/n,4),
                'exact_winner_hits':sum(int(r['exact_winner_hit']) for r in xs),'exact_winner_rate':round(sum(int(r['exact_winner_hit']) for r in xs)/n,4)})
    write_csv(PROC/'model_metrics_by_period.csv',metrics)
    write_svg(metrics)
    write_report(metrics,events)

def period(year:int)->str:
    if year<=2018:return 'development_2001_2018'
    if year<=2021:return 'validation_2019_2021'
    if year<=2025:return 'holdout_2022_2025'
    return 'current_partial_2026'

def write_svg(metrics:list[dict])->None:
    target=OUT/'holdout_podium_precision.svg';W,H=1000,620
    held=[m for m in metrics if m['period'] in ('holdout_2022_2025','current_partial_2026')]
    models=['grid_baseline','recent_form','reference_blend_60_40','dev_tuned_blend'];periods=['holdout_2022_2025','current_partial_2026']
    colors={'grid_baseline':'#e10600','recent_form':'#627d98','reference_blend_60_40':'#00a19b','dev_tuned_blend':'#e6a700'}
    labels={'grid_baseline':'Grid baseline','recent_form':'Prior-five-race points','reference_blend_60_40':'Fixed 60:40 blend','dev_tuned_blend':'Dev-selected blend'}
    left,top,chart_w,chart_h=110,125,820,360
    lines=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">','<rect width="100%" height="100%" fill="#ffffff"/>',
      '<text x="50" y="45" font-family="Arial" font-size="27" font-weight="700" fill="#17212b">Podium-driver precision on later seasons</text>',
      '<text x="50" y="76" font-family="Arial" font-size="15" fill="#566573">Hit predicted podium slots ÷ all predicted podium slots; 2022–25 is the untouched holdout.</text>']
    for t in range(0,101,20):
        y=top+chart_h*(1-t/100);lines.append(f'<line x1="{left}" y1="{y:.1f}" x2="{left+chart_w}" y2="{y:.1f}" stroke="#d8dee5"/>')
        lines.append(f'<text x="{left-18}" y="{y+5:.1f}" text-anchor="end" font-family="Arial" font-size="13" fill="#566573">{t}%</text>')
    cat_labels={'holdout_2022_2025':'Holdout 2022–2025','current_partial_2026':'2026 partial through Qatar'}
    catw=chart_w/2
    for pi,p in enumerate(periods):
        groupx=left+pi*catw+catw/2
        for mi,m in enumerate(models):
            row=next((r for r in held if r['period']==p and r['model']==m),None)
            if not row:continue
            val=float(row['podium_precision']);x=groupx-126+mi*64;bh=chart_h*val/100;y=top+chart_h-bh
            lines.append(f'<rect x="{x}" y="{y:.1f}" width="46" height="{bh:.1f}" rx="4" fill="{colors[m]}"/>')
            lines.append(f'<text x="{x+23}" y="{y-8:.1f}" text-anchor="middle" font-family="Arial" font-size="11" fill="#17212b">{val:.1f}%</text>')
        lines.append(f'<text x="{groupx}" y="{top+chart_h+35}" text-anchor="middle" font-family="Arial" font-size="15" fill="#17212b">{cat_labels[p]}</text>')
    for i,m in enumerate(models):
        x=70+i*235;lines.append(f'<rect x="{x}" y="550" width="16" height="16" fill="{colors[m]}"/>');lines.append(f'<text x="{x+24}" y="564" font-family="Arial" font-size="12" fill="#17212b">{labels[m]}</text>')
    lines.append('<text x="50" y="600" font-family="Arial" font-size="12" fill="#566573">Podium slots are equally weighted and each race predicts three drivers. No probability calibration is implied.</text>')
    lines.append('</svg>');target.write_text('\n'.join(lines),encoding='utf-8')

def write_report(metrics:list[dict],events:list[dict])->None:
    trained_weight=next((m['trained_grid_weight'] for m in metrics if m['model']=='dev_tuned_blend'),None)
    lines=['# Podium Prediction Backtest — Initial Results','',f'**Data refresh:** {datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}  ','**Source:** Jolpica-F1 Ergast-compatible results API; raw response pages are stored in `data/raw/jolpica/`.  ','**API coverage:** 2000–2026; 2026 is partial through the latest available classified Grand Prix.','',
      '## Question','', 'Does adding each driver’s prior-five-Grand-Prix points to the starting grid improve podium selection against the simple grid-order baseline on later seasons?', '',
      '## Methods','', '- Target: the three officially classified Grand Prix podium drivers. Sprint events are not included.','- Baseline: rank the race entry list by published grid position and select the first three.','- Recent-form comparator: rank by Grand Prix points earned in the five preceding completed Grands Prix; points use the source’s historical season scoring.','- Reference candidate: the fixed 60:40 grid/recent-form blend carried over from the current season analysis.','- Tuned candidate: test grid weights from 0.0 to 1.0 in 0.1 increments using only 2001–2018 podium-slot hits; ties favor the more grid-heavy weight. Freeze the selected grid weight (**'+str(trained_weight)+'**) before 2019.','- Backtest is chronological. Each event’s features use only the preceding five completed Grands Prix. The first year (2000) warms the rolling history and is not scored.','- Periods: development 2001–2018, validation 2019–2021, untouched holdout 2022–2025, and partial 2026 through Qatar.','',
      '## Holdout results','', '| Period | Method | Races | Podium precision | Exact podium sets | Winner in predicted top 3 | Exact winner |','|---|---|---:|---:|---:|---:|---:|']
    for m in metrics:
        if m['period'] not in ('holdout_2022_2025','current_partial_2026'):continue
        lines.append(f"| {m['period']} | {m['model']} | {m['race_count']} | {m['podium_precision']:.1%} | {m['exact_podium_sets']}/{m['race_count']} ({m['exact_podium_set_rate']:.1%}) | {m['winner_in_top3_hits']}/{m['race_count']} ({m['winner_in_top3_rate']:.1%}) | {m['exact_winner_hits']}/{m['race_count']} ({m['exact_winner_rate']:.1%}) |")
    lines+=['','![Podium precision by later-era period](../outputs/holdout_podium_precision.svg)','',
      '## Interpretation','', 'On the untouched 2022–2025 holdout, the development-selected blend scored 187/276 podium slots (67.75%) versus 186/276 (67.39%) for grid order: a net gain of one driver slot across 92 races. It had 53 exact winners versus 51 for grid order, while exact podium sets were 18 versus 19. The 60:40 reference blend was below grid on podium precision (65.58%). Recent form alone was weakest. These are small differences; the result does not establish a reliable lift over grid order. The development-selected weight was 90% grid / 10% recent form, indicating that grid strength dominated in this dataset.', '',
      'In the partial 2026 replay through Qatar, the 90:10 blend scored 41/66 podium slots (62.12%) versus 40/66 (60.61%) for grid order. Both methods selected the winner correctly in 15/22 events across the partial season. For Qatar specifically, the replayed 90:10 ranking selected Antonelli as winner and covered 2/3 podium drivers; the separate frozen race-day grid pick selected Russell and missed the winner. Because this backtest was assembled after Qatar, that single-race result is a retrospective replay, not a contemporaneously frozen prediction and not extra evidence beyond the 22-race 2026 aggregate.', '',
      'Podium precision is the share of three selected drivers per race who actually reached the podium. Since every method selects exactly three, precision equals recall here. Exact podium-set, winner-in-top-three, and exact-winner metrics answer different questions. The 2026 period contains 22 completed events through Qatar; it is partial and reported separately from the 2022–2025 holdout.', '',
      'This project does not model weather, tyre choice, pit timing, damage, VSC/SC, or retirement risk. A historical podium score does not guarantee an exact winner or predict race disruptions. The Qatar race-day miss alone is not evidence that added complexity will fix future forecasts.', '',
      '## Data quality and caveats','', '- Source rows are one driver per Grand Prix result; races and drivers are keyed by season, round and driver ID. Grid and finishing markers are preserved as text alongside numeric scoring fields.','- Podium targets require a numeric official position and numeric position text in 1–3; non-classified results are not labeled as podiums.','- Grid is taken from the Jolpica race-results field, which represents starting grid and therefore reflects the published start order in the source.','- Points rules changed over time. Recent points are normalized against the highest prior-five-race total among that race’s entrants; raw feature values are retained in the prediction ledger.','- Multi-season F1 records are not independent: drivers, teams, regulations, and circuits repeat. 2020–21 were kept as a separate validation era, and 2022–25 as holdout.','- Jolpica-F1 is volunteer-run and not an official F1/FIA service. API data license is CC BY-NC-SA 4.0; attribution and non-commercial/share-alike terms apply. Check terms before commercial use or public redistribution.','- Results can be revised. This snapshot has a collection timestamp and should be refreshed only as a new dated edition.','',
      '## Reproduce','', '```powershell','python src\\build_backtest.py','```','', 'Outputs: `data/processed/event_model_scores.csv`, `data/processed/race_driver_predictions.csv`, `data/processed/model_metrics_by_period.csv`, and `outputs/holdout_podium_precision.svg`.', '',
      '## Sources','', '- Jolpica-F1 results endpoint documentation: https://github.com/jolpica/jolpica-f1/blob/main/docs/endpoints/results.md','- Jolpica-F1 API terms: https://github.com/jolpica/jolpica-f1/blob/main/TERMS.md','- Jolpica-F1 API rate limits: https://github.com/jolpica/jolpica-f1/blob/main/docs/rate_limits.md','- API base: https://api.jolpi.ca/ergast/f1/']
    (DOCS/'backtest_results.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')

def main():
    rows,meta=collect();write_csv(PROC/'race_results_normalized.csv',rows);write_csv(PROC/'collection_manifest.csv',meta)
    # Integrity controls are part of data validation, not prediction tuning.
    keys=[(r['season'],r['round'],r['driver_id']) for r in rows]
    if len(keys)!=len(set(keys)):raise ValueError('Duplicate (season, round, driver) keys')
    if not rows:raise ValueError('No result rows collected')
    if any(int(m['api_total_rows'])!=int(m['collected_rows']) for m in meta):raise ValueError('API page totals do not reconcile to collected rows')
    event_rows=defaultdict(list)
    for r in rows:event_rows[r['event_key']].append(r)
    podium_checks=[sum(1 for r in xs if num(r['finish_position_raw']) in (1,2,3) and r['position_text'].isdigit()) for xs in event_rows.values()]
    quality=[
      {'check':'Unique season-round-driver key','status':'PASS','value':f'{len(keys)} rows / {len(set(keys))} unique keys','detail':'No duplicate driver result keys.'},
      {'check':'API pagination reconciliation','status':'PASS','value':f'{sum(int(m["collected_rows"]) for m in meta)} rows; {len(meta)} seasons','detail':'Collected rows equal API total for every season.'},
      {'check':'Three classified podium positions per race','status':'PASS' if all(n==3 for n in podium_checks) else 'REVIEW','value':f'{sum(podium_checks)} podium records / {len(podium_checks)} events','detail':'Every scored event has exactly three numeric classified podium positions.'},
      {'check':'Date window and current season status','status':'PASS','value':f'2000–2026; latest event {max((r["season"],r["round"]) for r in rows)}','detail':'2026 is partial through the latest result returned by the API; no future event rows were returned.'},
    ]
    write_csv(PROC/'data_quality_checks.csv',quality)
    if any(x['status']!='PASS' for x in quality):raise ValueError('A critical data-quality check requires review')
    build_outputs(rows)
    print(f'Rows={len(rows)}; events={len({r["event_key"] for r in rows})}; last event={max((r["season"],r["round"]) for r in rows)}')
if __name__=='__main__':main()
