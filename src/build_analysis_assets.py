"""Create project documentation registers and a reviewer-friendly Excel workbook."""
from __future__ import annotations
import csv, hashlib, json
from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import DataBarRule
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data'; DOCS=ROOT/'docs'; OUT=ROOT/'outputs'
MANIFEST=DATA/'documentation'/'source_file_manifest.csv'
TRANSFORM=DATA/'documentation'/'transformation_log.csv'
XLSX=OUT/'F1_Podium_Prediction_Backtest.xlsx'
BLUE='17365D'; RED='E10600'; PALE='EFF4F8'; INK='232B34'; TEAL='00A19B'

def read_csv(path:Path)->list[dict]:
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def write_csv(path:Path,rows:list[dict])->None:
    if not rows:return
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def csv_count(path:Path)->int:
    with path.open(encoding='utf-8-sig',newline='') as f:return max(0,sum(1 for _ in csv.reader(f))-1)

def source_manifest()->list[dict]:
    selected=[]
    for folder in ('data/raw','data/processed','src','docs','outputs'):
        p=ROOT/folder
        if p.exists():selected.extend(x for x in p.rglob('*') if x.is_file())
    selected.extend(p for p in (ROOT/'README.md',ROOT/'requirements.txt') if p.exists())
    rows=[]
    for path in sorted(set(selected)):
        if path==XLSX or path.name=='source_file_manifest.csv' or path.suffix.lower() in ('.pyc',):continue
        rel=path.relative_to(ROOT).as_posix();h=hashlib.sha256()
        with path.open('rb') as f:
            for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
        typ=path.suffix.lower().lstrip('.') or 'file';count=csv_count(path) if typ=='csv' else ''
        rows.append({'relative_path':rel,'file_type':typ,'record_count':count,'size_bytes':path.stat().st_size,'sha256':h.hexdigest(),
                     'preservation_note':'Cached source response' if rel.startswith('data/raw/') else 'Generated or maintained project asset'})
    return rows

def transformation_rows():
    return [
      {'step':'01','phase':'Collect','input':'Jolpica-F1 Ergast-compatible season results endpoints, 2000–2026','method':'src/build_backtest.py; 100-row offset pagination; cached each JSON response under data/raw/jolpica/','cleaning_and_transformation':'Retained API response pages; followed API total and limit for each season; stored a per-season collection manifest.','output':'data/raw/jolpica/*.json; data/processed/collection_manifest.csv','quality_check':'All 27 season API totals match collected rows; 11,034 rows in total.','limitation':'Community source; API can revise results; CC BY-NC-SA 4.0 terms apply.'},
      {'step':'02','phase':'Normalize','input':'Cached season result JSON pages','method':'src/build_backtest.py','cleaning_and_transformation':'Flattened race, circuit, driver, constructor and result fields to one row per driver-event; retained raw grid, finishing position and position text.','output':'data/processed/race_results_normalized.csv','quality_check':'Unique (season, round, driver_id) key; events sorted by season and round.','limitation':'No separate manual audit of every historic grid penalty bulletin.'},
      {'step':'03','phase':'Sort and type','input':'Normalized result rows','method':'src/build_backtest.py','cleaning_and_transformation':'Sorted by season/round and grid; parsed numeric features only for calculations while keeping source markers and raw text.','output':'data/processed/race_results_normalized.csv','quality_check':'11,034/11,034 keys unique; 525 Grand Prix events.','limitation':'Source classification changes can require a dated refresh.'},
      {'step':'04','phase':'Build features','input':'Race grid and prior Grand Prix points','method':'src/build_backtest.py','cleaning_and_transformation':'For each event, summed each entrant’s points from the five preceding completed Grands Prix. Scaled grid and recent points among the current entrants.','output':'data/processed/race_driver_predictions.csv','quality_check':'Features use no target-event points; 2000 is warm-up only.','limitation':'Points rules differ across eras; normalization reduces scale shifts but does not remove era effects.'},
      {'step':'05','phase':'Select ranking weight','input':'Development events 2001–2018','method':'src/build_backtest.py','cleaning_and_transformation':'Tested grid weights 0.0–1.0 in 0.1 increments; maximized podium-driver hits; ties favor higher grid weight.','output':'Model feature on every dev-tuned score row; selected grid weight recorded in model metrics.','quality_check':'Selection uses development period only; selected 90% grid / 10% recent form before validation/holdout periods.','limitation':'Weight selection metric is in-sample in development years; later periods are used for evaluation.'},
      {'step':'06','phase':'Walk-forward evaluation','input':'2019–2021 validation; 2022–2025 holdout; partial 2026 through Qatar','method':'src/build_backtest.py','cleaning_and_transformation':'Compared grid, recent-form-only, fixed 60:40, and development-selected ranking; selected each method’s top three per event.','output':'data/processed/event_model_scores.csv; model_metrics_by_period.csv','quality_check':'Podium, exact-set, winner-in-top-three, and exact-winner metrics reported separately.','limitation':'Historical replay, not calibrated live probabilities; 2026 replay was assembled after Qatar.'},
      {'step':'07','phase':'Quality review and visuals','input':'Processed score ledgers and API collection manifest','method':'src/build_backtest.py; src/build_analysis_assets.py','cleaning_and_transformation':'Reconciled source totals, checked keys and podium counts; rendered period comparison chart and created Excel analysis workbook.','output':'data/processed/data_quality_checks.csv; outputs/holdout_podium_precision.svg; outputs/F1_Podium_Prediction_Backtest.xlsx','quality_check':'All four critical checks pass; workbook includes underlying detail and summary pages.','limitation':'No confidence probability calibration; repeated drivers/seasons violate independence assumptions.'},
    ]

def add_table_sheet(wb:Workbook,title:str,rows:list[dict],table_name:str):
    ws=wb.create_sheet(title);ws.sheet_view.showGridLines=False
    if not rows:ws.append(['No rows']);return ws
    headers=list(rows[0]);ws.append(headers)
    for row in rows:ws.append([row.get(h,'') for h in headers])
    # The Excel table supplies its own filter. A second worksheet-level
    # AutoFilter over the same range makes Excel repair and strip each table.
    ws.freeze_panes='A2'
    ref=f'A1:{get_column_letter(len(headers))}{ws.max_row}'
    tab=Table(displayName=table_name,ref=ref);tab.tableStyleInfo=TableStyleInfo(name='TableStyleMedium2',showRowStripes=True,showColumnStripes=False,showFirstColumn=False,showLastColumn=False);ws.add_table(tab)
    for c in ws[1]:c.font=Font(name='Aptos',bold=True,color='FFFFFF');c.fill=PatternFill('solid',fgColor=BLUE);c.alignment=Alignment(wrap_text=True,vertical='center')
    for col in range(1,len(headers)+1):
        letter=get_column_letter(col);maxlen=min(42,max(len(str(ws.cell(r,col).value or '')) for r in range(1,min(ws.max_row,120)+1)))
        ws.column_dimensions[letter].width=max(12,maxlen+2)
    ws.row_dimensions[1].height=30
    return ws

def build_workbook():
    metrics=read_csv(DATA/'processed'/'model_metrics_by_period.csv')
    results=read_csv(DATA/'processed'/'race_results_normalized.csv')
    event_scores=read_csv(DATA/'processed'/'event_model_scores.csv')
    predictions=read_csv(DATA/'processed'/'race_driver_predictions.csv')
    collection=read_csv(DATA/'processed'/'collection_manifest.csv')
    quality=read_csv(DATA/'processed'/'data_quality_checks.csv')
    manifest=read_csv(MANIFEST);transforms=read_csv(TRANSFORM)
    wb=Workbook();wb.calculation=CalcProperties(calcMode='autoNoTable',iterate=True,iterateCount=100,iterateDelta=0.001);ov=wb.active;ov.title='Overview';ov.sheet_view.showGridLines=False
    ov.merge_cells('A1:H1');ov['A1']='F1 PODIUM PREDICTION BACKTEST';ov['A1'].font=Font(name='Aptos Display',size=19,bold=True,color='FFFFFF');ov['A1'].fill=PatternFill('solid',fgColor=BLUE);ov['A1'].alignment=Alignment(vertical='center');ov.row_dimensions[1].height=36
    ov.merge_cells('A2:H2');ov['A2']='Independent walk-forward study, 2000–2026 API data; 2026 is partial through Qatar. Prepared 1 December 2026.';ov['A2'].font=Font(name='Aptos',size=10,color=INK);ov['A2'].fill=PatternFill('solid',fgColor=PALE);ov['A2'].alignment=Alignment(wrap_text=True)
    dev=next(m for m in metrics if m['period']=='holdout_2022_2025' and m['model']=='dev_tuned_blend')
    grid=next(m for m in metrics if m['period']=='holdout_2022_2025' and m['model']=='grid_baseline')
    q2026=next(m for m in metrics if m['period']=='current_partial_2026' and m['model']=='dev_tuned_blend')
    cells=[('Data coverage',f"{len(results):,} driver-event rows / {len(event_scores)//4} scored events"),('Holdout',f"2022–2025, {dev['race_count']} races"),('Selected blend',f"{float(dev['trained_grid_weight']):.0%} grid / {1-float(dev['trained_grid_weight']):.0%} recent form"),('Holdout podium precision',f"{float(dev['podium_precision']):.2%} vs grid {float(grid['podium_precision']):.2%}"),('Holdout exact winners',f"{dev['exact_winner_hits']}/{dev['race_count']} vs grid {grid['exact_winner_hits']}/{grid['race_count']}"),('2026 partial',f"{q2026['race_count']} races; {q2026['podium_driver_hits']}/{q2026['predicted_driver_slots']} podium slots")]
    row=4
    for title,value in cells:
        ov.cell(row,1,title).font=Font(bold=True,color=BLUE);ov.merge_cells(start_row=row,start_column=2,end_row=row,end_column=5);ov.cell(row,2,value).font=Font(bold=True,color=INK);row+=1
    ov.merge_cells('A12:H14');ov['A12']='Finding: the dev-selected blend adds one podium-driver hit across 92 holdout races versus grid order. It records two more exact winners, but one fewer exact podium set. These small differences do not establish a reliable forecast lift. See Model Metrics and Event Scorecard for full detail.';ov['A12'].alignment=Alignment(wrap_text=True,vertical='center');ov['A12'].fill=PatternFill('solid',fgColor='FFF2CC');ov['A12'].font=Font(color=INK,size=11)
    ov.merge_cells('A16:H18');ov['A16']='Source: Jolpica-F1, a volunteer-run, unofficial API. Data license: CC BY-NC-SA 4.0. Attribute the provider; non-commercial/share-alike terms apply. Review terms before redistribution or commercial use. This is a student portfolio analysis, not an FIA/F1 forecast.';ov['A16'].alignment=Alignment(wrap_text=True,vertical='center');ov['A16'].fill=PatternFill('solid',fgColor=PALE)
    for col in range(1,9):ov.column_dimensions[get_column_letter(col)].width=18
    ov.freeze_panes='A4'

    # Visible chart input matrix.
    chartws=wb.create_sheet('Charts');chartws.sheet_view.showGridLines=False
    chartws.append(['Podium-slot precision by evaluation period','Grid','Recent form','Fixed 60:40','Dev-tuned'])
    chartws['A1'].font=Font(bold=True,color='FFFFFF');chartws['A1'].fill=PatternFill('solid',fgColor=BLUE)
    model_map={'grid_baseline':2,'recent_form':3,'reference_blend_60_40':4,'dev_tuned_blend':5}
    periods=['development_2001_2018','validation_2019_2021','holdout_2022_2025','current_partial_2026']
    pretty={'development_2001_2018':'Development 2001–18','validation_2019_2021':'Validation 2019–21','holdout_2022_2025':'Holdout 2022–25','current_partial_2026':'2026 partial through Qatar'}
    for ri,p in enumerate(periods,2):
        chartws.cell(ri,1,pretty[p])
        for m in metrics:
            if m['period']==p:chartws.cell(ri,model_map[m['model']],float(m['podium_precision']))
    for row in range(2,6):
        for col in range(2,6):chartws.cell(row,col).number_format='0.0%'
    c=BarChart();c.type='col';c.style=10;c.title='Podium-driver precision by period';c.y_axis.title='Correct predictions / podium slots';c.x_axis.title='Chronological evaluation period';c.y_axis.scaling.min=0;c.y_axis.scaling.max=1;c.y_axis.numFmt='0%';c.height=9;c.width=18
    c.add_data(Reference(chartws,min_col=2,max_col=5,min_row=1,max_row=5),titles_from_data=True);c.set_categories(Reference(chartws,min_col=1,min_row=2,max_row=5));chartws.add_chart(c,'A7')
    chartws.column_dimensions['A'].width=32
    for col in 'BCDE':chartws.column_dimensions[col].width=18
    # Detail sheets.
    add_table_sheet(wb,'Model Metrics',metrics,'ModelMetrics')
    add_table_sheet(wb,'Event Scorecard',event_scores,'EventScorecard')
    add_table_sheet(wb,'Driver Predictions',predictions,'DriverPredictions')
    add_table_sheet(wb,'Race Results',results,'RaceResults')
    add_table_sheet(wb,'Collection Manifest',collection,'CollectionManifest')
    add_table_sheet(wb,'Data Quality',quality,'DataQuality')
    add_table_sheet(wb,'Source Manifest',manifest,'SourceManifest')
    add_table_sheet(wb,'Transformation Log',transforms,'TransformationLog')
    # A lightweight data dictionary sheet generated from README definitions.
    dd=[{'field':'season / round / event_key','definition':'Season, within-season GP round, and stable season-round event key.'},
        {'field':'driver_id / driver_code / driver_name','definition':'Source driver identifier, short code, display label.'},
        {'field':'grid_raw','definition':'Starting grid as provided by source; raw marker preserved.'},
        {'field':'finish_position_raw / position_text','definition':'Source numeric finish position and source classification marker.'},
        {'field':'prior5_points','definition':'Total GP points over the five preceding completed Grands Prix.'},
        {'field':'grid_score','definition':'Grid strength normalized among current event entrants.'},
        {'field':'recent_form_score','definition':'Prior-five points divided by the highest prior-five total among current entrants.'},
        {'field':'model_score','definition':'Method-specific ranking score; not a calibrated probability.'},
        {'field':'predicted_podium / actual_podium','definition':'Top-three model selection flag / classified actual podium flag.'},
        {'field':'podium_driver_hits','definition':'Number of actual podium drivers found in model top three.'},
        {'field':'exact_podium_set','definition':'All three predicted drivers match actual podium, order ignored.'},
        {'field':'winner_in_predicted_top3','definition':'Actual winner appears in predicted candidate podium.'},
        {'field':'exact_winner_hit','definition':'Top-ranked driver matches actual classified winner.'}]
    add_table_sheet(wb,'Data Dictionary',dd,'DataDictionary')
    for ws in wb.worksheets:
        ws.sheet_properties.pageSetUpPr.fitToPage=True
        ws.sheet_view.zoomScale=90
    wb.active=0;wb.save(XLSX)
    # Re-open to verify tabular workbook structure and persisted chart.
    check=load_workbook(XLSX,read_only=False,data_only=False)
    needed={'Overview','Charts','Model Metrics','Event Scorecard','Driver Predictions','Race Results','Collection Manifest','Data Quality','Source Manifest','Transformation Log','Data Dictionary'}
    if not needed.issubset(set(check.sheetnames)):raise RuntimeError('Workbook is missing a required sheet')
    if check['Race Results'].max_row!=len(results)+1:raise RuntimeError('Race Results sheet row count mismatch')
    if not check['Charts']._charts:raise RuntimeError('Workbook summary chart missing')
    print(f'Workbook: {XLSX}; sheets={len(check.sheetnames)}; results={len(results)}; prediction rows={len(predictions)}')

def main():
    DOCS.mkdir(exist_ok=True);(DATA/'documentation').mkdir(exist_ok=True);OUT.mkdir(exist_ok=True)
    transforms=transformation_rows();write_csv(TRANSFORM,transforms)
    manifest=source_manifest();write_csv(MANIFEST,manifest)
    build_workbook()
if __name__=='__main__':main()
