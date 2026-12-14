"""Layout-aware extraction of supplier names and Apple-production locations.

Run as a file with the bundled PDF runtime. Admission is a separate step.
"""
import json
from pathlib import Path
import pdfplumber
BASE=Path('data/entity_graph_history/2024q1_2026q2')
def main():
    rows=[]
    with pdfplumber.open(BASE/'source_cache/apple_supplier_2023.body') as pdf:
        for number,page in enumerate(pdf.pages[1:-1],2):
            words=page.extract_words();names=[w for w in words if 164<w['x0']<540 and 120<w['top']<740]
            lines=[]
            for w in sorted(names,key=lambda w:(round(w['top']),w['x0'])):
                if not lines or abs(lines[-1]['top']-w['top'])>3:lines.append({'top':w['top'],'words':[]})
                lines[-1]['words'].append(w)
            groups=[]
            for line in lines:
                if not groups or line['top']-groups[-1]['last_top']>20:groups.append({'top':line['top'],'parts':[]})
                groups[-1]['parts'].append(' '.join(w['text'] for w in line['words']));groups[-1]['last_top']=line['top']
            for i,g in enumerate(groups):
                end=groups[i+1]['top']-2 if i+1<len(groups) else 740
                countries=[w for w in words if w['x0']>=938 and g['top']-2<=w['top']<end]
                country_lines=[]
                for w in countries:
                    if not country_lines or abs(country_lines[-1]['top']-w['top'])>3:country_lines.append({'top':w['top'],'words':[]})
                    country_lines[-1]['words'].append(w['text'])
                rows.append({'name':' '.join(g['parts']),'page':number,'manufacturing_geographies':sorted({' '.join(x['words']) for x in country_lines}),'source_key':'apple_supplier_2023','report_fiscal_year':2023})
    out=BASE/'expansion_20260923/apple_suppliers_parsed.json';out.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf8')
    print('rows',len(rows),'unique',len({x['name'] for x in rows}));print([x['name'] for x in rows[:12]]);print([x['name'] for x in rows[-12:]])
if __name__=='__main__':main()
