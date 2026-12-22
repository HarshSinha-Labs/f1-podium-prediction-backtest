from pathlib import Path
from collections import defaultdict
from datetime import datetime
from bisect import bisect_right
import csv, json, math
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
def read(p):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def number(v,default=None):
    try:
        n=float(v)
        return n if math.isfinite(n) else default
    except (ValueError,TypeError):return default
def stamp(s):return datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()
P1=ROOT/'data/processed'
events={}
for r in read(P1/'race_driver_predictions.csv'):
    if r['model']!='grid_baseline': continue
    e=events.setdefault(r['event_key'],{'year':int(r['season']),'round':int(r['round']),'name':r['race_name'],'rows':[]})
    e['rows'].append([r['driver_code'] or r['driver_name'],r['driver_name'],number(r['grid'],999) or 999,number(r['grid_score'],0),number(r['recent_form_score'],0),number(r['actual_finish_position'],999) or 999])
events=sorted(events.values(),key=lambda e:(e['year'],e['round']))
DATA={'events':events}

def write_dashboard(data):
    template=(HERE/'index.html').read_text(encoding='utf8')
    css=(HERE/'styles.css').read_text(encoding='utf8')
    def script(s):return '<script>'+s.replace('</script','<\\/script')+'</script>'
    payload=json.dumps(data,ensure_ascii=True,separators=(',',':'),allow_nan=False).replace('<','\\u003c')
    html=template.replace('<link rel="stylesheet" href="styles.css">','<style>'+css+'</style>').replace('<body>','<body class="single">')
    html=html.replace('<script src="data.js"></script>',script('window.STUDIO_VIEW= 0;window.F1_DATA='+payload+';'))
    for name in ['app.js','three.min.js','engineering.js','studio_ui.js']:
        html=html.replace('<script src="'+name+'"></script>',script((HERE/name).read_text(encoding='utf8')))
    out=ROOT/'outputs/interactive_dashboard.html'
    out.parent.mkdir(exist_ok=True)
    out.write_text(html,encoding='utf8')
    print('Created',out)
write_dashboard(DATA)
