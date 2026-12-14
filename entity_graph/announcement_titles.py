"""Recognize historical annual-summary title variants without guessing dates."""
import re

def report_year_from_title(title):
    text=re.sub('<[^>]+>','',title)
    text=re.sub(r'[\s_()（）]','',text)
    for year,last in [(2022,'二'),(2023,'三'),(2024,'四'),(2025,'五')]:
        for zero in ('零','〇','○'):text=text.replace('二'+zero+'二'+last,str(year))
    if '年度报告摘要' not in text or '更正公告' in text or '提示性公告' in text:return None
    years=set(re.findall(r'202[2-5]',text))
    return int(next(iter(years))) if len(years)==1 else None
