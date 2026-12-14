import hashlib, json
from datetime import datetime, timezone
from tools.cls_detail_scanner import classify_page, extract_next_data, is_deleted_page, normalize_telegraph

def page(article=None, extra=None):
    props={"articleDetail":article} if article is not None else {"articleDetail":None, **(extra or {})}
    return '<script id="__NEXT_DATA__" type="application/json">'+json.dumps({"props":{"pageProps":props}},ensure_ascii=False)+'</script>'

def article(column="电报"):
    return {"id":123,"column":{"columnName":column},"title":"标题","brief":"简报","content":"<p>正文</p>","ctime":1704067200}

def test_extract_and_classify():
    assert extract_next_data(page(article()))["props"]
    assert classify_page(200,page(article()))[0] == "TELEGRAPH"
    assert classify_page(200,page(article("文章")))[0] == "ARTICLE"
    assert classify_page(200,page(article("其他")))[0] == "UNKNOWN"

def test_deleted_requires_signal_and_errors_are_distinct():
    assert classify_page(404," ")[0] == "DELETED"
    assert classify_page(200,page(None,{"error":{"message":"不存在"}}))[0] == "DELETED"
    assert classify_page(200,page(None))[0] == "UNKNOWN"
    assert classify_page(200,"<html></html>")[0] == "PARSE_ERROR"
    assert classify_page(429," ")[0] == "BLOCKED"
    assert classify_page(200,page({}, {"error":{"errno":404}}))[0] == "UNKNOWN"
    for error in ({"errno":404,"errorMessage":"文章不存在"},{"errno":410},{"errorMessage":"文章已删除"}):
        payload={"props":{"pageProps":{"articleDetail":{},"error":error}}}
        assert classify_page(200,'<script id="__NEXT_DATA__">'+json.dumps(payload)+'</script>')[0] == "DELETED"
    assert classify_page(200,page({}))[0] == "UNKNOWN"

def test_normalization_contract_fields_and_hash():
    record=normalize_telegraph(article(),123,datetime(2026,9,15,0,0,tzinfo=timezone.utc))
    assert record["published_at_bjt"].endswith("+08:00")
    assert record["content_hash"]["value"] == hashlib.sha256("正文".encode()).hexdigest()

def test_real_exchange_holidays():
    from tools.cls_detail_scanner import market_day_label
    from schema_validation.validate import SchemaSuite
    for day,kind in [("2020-01-01","public_holiday"),("2020-01-02","trading_day"),("2020-02-01","weekend"),("2020-01-31","public_holiday")]:
        assert market_day_label(datetime.fromisoformat(day).replace(tzinfo=timezone.utc))["day_type"] == kind
    r=normalize_telegraph(article(),123,datetime(2026,9,15,tzinfo=timezone.utc))
    s=SchemaSuite(); s.validate("raw_news",r); s.semantic("raw_news",r)

def test_resume_fixed_idx_end_and_batch_pause():
    import tempfile
    from pathlib import Path
    from unittest.mock import patch
    from tools import cls_detail_scanner as scanner
    for before_start in (False,True):
        with tempfile.TemporaryDirectory() as root:
            out=Path(root)/"data/cls_detail_scanner"
            scanner.atomic_json(out/"checkpoint.json",{"next_idx":421359,"scan_end_idx":2483332,"status":"bounded_probe_complete"})
            a=article(); a["ctime"]=1577145600
            response=(200,page(a),None) if before_start else (404,"",None)
            with patch.object(scanner,"fetch",return_value=response) as fetch, patch.object(scanner.random,"randint",return_value=990), patch.object(scanner.random,"uniform",return_value=4.0), patch.object(scanner.time,"sleep") as sleep:
                cp=scanner.run(421359,60000,422353,root=root,min_interval=0)
                assert fetch.call_count == 995
                assert cp["next_idx"] == 422354 and cp["scan_end_idx"] == 422353
                assert cp["status"] == "bounded_probe_complete"
                sleep.assert_called_once_with(4.0)
                scanner.random.randint.assert_any_call(990,1010)
                scanner.random.uniform.assert_called_once_with(3,5)
                assert list((out/"source").glob("*.json")) == []

def test_script_json_preserves_entities():
    a=article(); a["title"]="&quot;原文&quot;"
    assert extract_next_data(page(a))["props"]["pageProps"]["articleDetail"]["title"] == a["title"]

def test_transient_retry_and_no_retry_denial():
    from unittest.mock import patch
    from tools import cls_detail_scanner as scanner
    with patch.object(scanner,"fetch",side_effect=[(0,"","timeout"),(200,"ok",None)]), patch.object(scanner.time,"sleep") as sleep:
        assert scanner.fetch_with_retry(1)[0] == 200
        sleep.assert_called_once_with(5)
    with patch.object(scanner,"fetch",return_value=(429,"","denied")) as fetch, patch.object(scanner.time,"sleep") as sleep:
        assert scanner.fetch_with_retry(1)[0] == 429
        assert fetch.call_count == 1
        sleep.assert_not_called()
    with patch.object(scanner,"fetch",return_value=(0,"","timeout")) as fetch, patch.object(scanner.time,"sleep") as sleep:
        assert scanner.fetch_with_retry(1)[0] == 0
        assert fetch.call_count == 3

def test_new_round_saves_boundary_before_2026():
    import tempfile
    from pathlib import Path
    from unittest.mock import patch
    from tools import cls_detail_scanner as scanner
    with tempfile.TemporaryDirectory() as root:
        a=article(); a['ctime']=1767171849
        with patch.object(scanner,'fetch',return_value=(200,page(a),None)):
            cp=scanner.run(2245570,1,2245570,root=root,min_interval=0,work_directory='data/cls_detail_scanner_2026',publication_start='2026-01-01T00:00:00+08:00',include_start_idx=True)
        assert cp['next_idx'] == 2245571
        assert (Path(root)/'data/raw_news/cls/tele_20251231.json').exists()

def test_random_request_interval_each_request():
    import tempfile
    from unittest.mock import patch, call
    from tools import cls_detail_scanner as scanner
    with tempfile.TemporaryDirectory() as root:
        with patch.object(scanner,'fetch',return_value=(404,'',None)), patch.object(scanner.random,'uniform',return_value=0.2) as uniform, patch.object(scanner.time,'monotonic',return_value=100), patch.object(scanner.time,'sleep') as sleep:
            cp=scanner.run(1,2,2,root=root,min_interval=0.1,max_interval=0.3)
            assert uniform.call_args_list == [call(0.1,0.3),call(0.1,0.3)]
            sleep.assert_called_once_with(0.2)
            assert cp['next_idx'] == 3
            assert cp['request_interval_seconds'] == {'min':0.1,'max':0.3}

def test_article_backfill_then_both_channels():
    import tempfile
    from pathlib import Path
    from unittest.mock import patch
    from tools import cls_detail_scanner as scanner
    from schema_validation.validate import SchemaSuite
    with tempfile.TemporaryDirectory() as root:
        old_path=Path(root)/'data/raw_news/cls/tele_20240101.json'
        scanner.atomic_json(old_path,[])
        old_bytes=old_path.read_bytes()
        responses=[(200,page(article('文章')),None),(200,page(article()),None)]
        with patch.object(scanner,'fetch',side_effect=responses):
            scanner.run(1,2,2,root=root,min_interval=0,article_backfill_before=3)
        assert old_path.read_bytes() == old_bytes
        p=Path(root)/'data/raw_news/cls/article_20240101.json'
        rows=json.loads(p.read_text(encoding='utf-8'))
        assert len(rows)==1 and rows[0]['collection_metadata']['scope_topics']==['article']
        suite=SchemaSuite(); suite.validate('raw_news',rows[0]); suite.semantic('raw_news',rows[0])
        with patch.object(scanner,'fetch',return_value=(200,page(article()),None)):
            scanner.run(3,1,3,root=root,min_interval=0,article_backfill_before=3)
        assert len(json.loads(old_path.read_text(encoding='utf-8'))) == 1
        # Replaying an article preserves its original retrieval metadata.
        original=p.read_bytes()
        with patch.object(scanner,'fetch',return_value=(200,page(article('文章')),None)):
            scanner.run(1,1,1,root=root,min_interval=0,work_directory='data/replay')
        assert p.read_bytes()==original
