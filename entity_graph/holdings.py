"""Dated fund holdings are universe seeds, never evidence of operational ties.

Rows retain the exact report page and quoted security name. The issuer identity
is provisional until a legal-identity authority is resolved; it is NOT admitted
as a canonical legal entity merely because a ticker or a short name matches.
"""
import json
import re
from pathlib import Path

BASE = Path(__file__).resolve().parents[1] / 'data/entity_graph_history/2024q1_2026q2'


def norm(name):
    return re.sub(r'[^a-z0-9\u4e00-\u9fff]', '', name.lower())


def issuer_key(name):
    name = re.sub(r"\s*'(?:[A-Z])'|\s*Class\s+[ABC]|\s*RegS|\s*\(REIT\)|\s*\(Non Voting\)", '', name, flags=re.I)
    key = norm(name)
    for a,b in [('incorporated','inc'),('corporation','corp'),('company','co'),('limited','ltd')]:
        if key.endswith(a):key=key[:-len(a)]+b
    return key


def world_rows():
    pages=json.loads((BASE/'source_cache/ishares_2023.plain.json').read_text(encoding='utf8'))
    rows=[];country=None;sector=None
    for p in range(789,810):
        lines=pages[p].splitlines();i=0
        while i<len(lines):
            line=lines[i].strip();i+=1
            m=re.match(r'^([A-Za-z ]+) \(30 June 2022:',line)
            if m and m[1] not in ('Equities','Bonds'):country=m[1];continue
            if re.match(r'^[A-Z]{3} [\d,]+ ',line):
                while not re.search(r' [\d,]+ \d+\.\d+$',line) and i<len(lines) and not re.match(r'^[A-Z]{3} [\d,]+ ',lines[i]):
                    line+=' '+lines[i].strip();i+=1
                m=re.match(r'^([A-Z]{3}) ([\d,]+) (.+?)\s+([\d,]+) (\d+\.\d+)$',line)
                if m:
                    name=m[3].replace('^','').strip()
                    rows.append(dict(source_key='ishares_2023',page=p+1,name=name,name_key=issuer_key(name),currency=m[1],country=country,industry=sector,value_usd_thousands=int(m[4].replace(',','')),quoted_row=line,market='US' if country=='United States' else 'OTHER'))
            elif re.fullmatch(r'[A-Za-z &,\-/]+(?: \(cont\))?',line) and line not in ('Ccy Holding Investment','Fair Value','asset','value','As at','SCHEDULE OF INVESTMENTS','USD','Investment') and not line.startswith(('Total ','iSHARES','Equities','Money Market','Cash ','Exchange','Unrealised','Futures','Forward')):
                sector=line.replace(' (cont)','')
    return rows


def cn_rows(key, start, end, limit):
    pages = json.loads((BASE / 'source_cache' / (key + '.pages.json')).read_text(encoding='utf8'))
    out = []
    for p in range(start, end + 1):
        for line in pages[p].splitlines():
            m = re.match(r'^\s*(\d+)\s+(\d{6})\s+(.+?)\s+([\d,]+)\s+([\d,.]+)\s+([\d.]+)\s*$', line)
            if m and int(m[1]) <= limit:
                out.append(dict(source_key=key, page=p+1, rank=int(m[1]), symbol=m[2], name=m[3].strip(), shares=int(m[4].replace(',','')), value=float(m[5].replace(',','')), weight_percent=float(m[6]), quoted_row=line.strip(), market='CN'))
    assert [x['rank'] for x in out] == list(range(1, limit+1)), (key, len(out))
    return out


def spy_rows():
    pages = json.loads((BASE / 'source_cache/spy_2023.pages.json').read_text(encoding='utf8'))
    out, pending = [], ''
    for p in range(4, 12):
        for line in pages[p].splitlines():
            if line.startswith(('Common Stocks', 'SPDR', 'Schedule', 'September', 'Total ', 'T otal', '(a)', '(b)', '(c)', 'PLC ', 'REIT ', 'The following')):
                pending = ''; continue
            # Dot leaders unambiguously separate the security name and figures.
            m = re.match(r'^(.*?)\s*(?:\.\s*)+\s*([$]?\s*\d[\d,\s.$]+)$', line)
            if m:
                name = (pending + ' ' + m[1]).strip(); pending = ''
                name = re.sub(r'\(\s*a\s*\)|\bREIT\b', '', name).strip(' .')
                # Some PDF glyphs insert spaces inside words; matching normalization
                # removes these but the source spelling is retained for audit.
                out.append(dict(source_key='spy_2023', page=p+1, name=name, name_key=norm(name), market='US', quoted_row=line))
            elif re.search('[A-Za-z]', line) and not re.search(r'\d{3}', line):
                pending = (pending+' '+line.strip()).strip()
    return out


if __name__ == '__main__':
    rows = cn_rows('csi300_2023h1',396,405,300) + cn_rows('csi500_2023h1',3253,3264,500) + spy_rows()+world_rows()
    (BASE / 'holdings_seeds.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2)+'\n',encoding='utf8')
    print({k:sum(r['source_key']==k for r in rows) for k in {r['source_key'] for r in rows}})
