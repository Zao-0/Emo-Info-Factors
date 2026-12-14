from types import SimpleNamespace

import pandas as pd

from tools.info_factor_demo.monthly_publication import FINAL
from tools.info_factor_demo.review_news_scopes import concept_choice


def test_same_name_main_and_child_resolve_by_report_context():
    day = "2026-11-06"
    main = "概念/886053"
    child = "概念/ths-local:AD4B"
    targets = SimpleNamespace(daily=pd.read_parquet(FINAL/"noon_roster_daily.parquet",
        filters=[("trade_date","=",day),("scope_id","in",[main,child])]).set_index(["trade_date","scope_id"]))
    for phrase in ("A股BC电池概念持续走强", "BC电池概念上涨"):
        assert concept_choice(day,"BC电池",{main,child},phrase,targets)==(main,"review_R02_main_concept")
    for phrase in ("光伏中游及辅材里的BC电池走强", "光伏概念下的BC电池概念走强", "BC电池细分板块走强"):
        assert concept_choice(day,"BC电池",{main,child},phrase,targets)==(child,"review_R02_explicit_subdivision")
    targets.daily.loc[(day,main),"eligible"] = False
    assert concept_choice(day,"BC电池",{main,child},"BC电池概念走强",targets)==(None,None)
