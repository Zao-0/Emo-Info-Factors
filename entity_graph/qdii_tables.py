"""Extract original table cells with the bundled PDF runtime; no admission."""
import json
from pathlib import Path
import pdfplumber

BASE=Path('data/entity_graph_history/2024q1_2026q2')

def main():
    key='cninfo_pdf_1217730923'
    rows=[]
    with pdfplumber.open(BASE/'source_cache'/(key+'.body')) as pdf:
        for index in range(40,82):
            for table in pdf.pages[index].extract_tables():
                if table and len(table[0])==9:
                    rows.extend({'page':index+1,'cells':row} for row in table)
        currency=pdf.pages[36].extract_tables()
    out=BASE/'mapping_v7/qdii_tables.json'
    out.write_text(json.dumps({'source_key':key,'rows':rows,'currency_tables':currency},ensure_ascii=False,indent=2),encoding='utf8')
    print({'rows':len(rows)},flush=True)

if __name__=='__main__':main()
