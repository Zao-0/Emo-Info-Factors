"""Point-in-time, evidence-bound expression measurements on a bounded social sample."""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
from statistics import fmean, pvariance

import pyarrow as pa
import pyarrow.parquet as pq


CN = timezone(timedelta(hours=8))
PLATFORM = {"posts": "eastmoney_guba", "replies": "eastmoney_guba", "xueqiu_posts": "xueqiu"}
ID = {"posts": "post_id", "replies": "reply_id", "xueqiu_posts": "id"}
AUTHOR = {"posts": "author_id", "replies": "reply_user_id", "xueqiu_posts": "user_id"}
STAMP = {"posts": "post_time", "replies": "reply_time", "xueqiu_posts": "create_time"}
STOCK = re.compile(r"\$[^$()（）\n]{1,28}[（(](SH|SZ|BJ)(\d{6})[）)]\$", re.I)
MARKET = re.compile(r"(?:中国|国内)?A股(?:大盘|市场|后市|行情)?", re.I)
SCORE = {"看好": 1, "看多": 1, "看涨": 1, "不看好": -1, "看空": -1, "看跌": -1,
         "保持中立": 0}
FEAR = {"我很恐慌": 1, "我很害怕": 1, "我慌了": 1, "我很开心": 0, "我很高兴": 0,
        "我很平静": 0, "我很兴奋": 0}
PRED = "|".join(sorted({*SCORE, *FEAR}, key=lambda s: (-len(s), s)))
PREFIX = r"(?:我(?:个人)?|本人|个人)?(?:非常|坚定|坚决|明确|强烈|依然|仍然|仍|继续|还是|长期|短期|比较)*"
BOUND = r"[。！!，,、～~\s：:…]"
AFTER = re.compile(r"^" + BOUND + "*" + PREFIX + "(" + PRED + r")(?=$|" + BOUND + ")")
BEFORE = re.compile(r"(?:^|" + BOUND + ")" + PREFIX + "(" + PRED + r")[\s：:]*$")
UNCLEAR = re.compile(r"[？?‘’“”\"「」]|如果|假如|假设|但是|不过|反而|未必|并非|不代表|"
                     r"转发|转载|回复@|听说|别人|有人|据说|机构|券商|分析师|别人|"
                     r"难道|难怪|呵呵|笑死|狗头|调侃|反话|以前|去年|当年|之前|原本|不再")


def stamp(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, CN)
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(CN)


def read_json(path):
    return json.loads(path.read_bytes())


def stable(value):
    return sha256(str(value).encode()).digest()


def select_pages(base, start, stop):
    """Freeze eligibility at the recorded completion of each sampled query run."""
    selected = []
    for manifest in sorted(base.glob("sentiment-*/result.json")):
        data = read_json(manifest)
        queries = data.get("queries")
        if not queries or not data.get("updated_at_utc"):
            continue
        closed = stamp(data["updated_at_utc"])
        if not start <= closed < stop:
            continue
        bands = {}
        for key, q in queries.items():
            ep = q["endpoint"]
            if ep not in PLATFORM or not q.get("rows") or not q.get("response"):
                continue
            t = stamp(q["start"])
            band = ep, t.date(), t.hour // 4
            rank = stable(key)
            if band not in bands or rank < bands[band][0]:
                bands[band] = (rank, key, Path(q["response"]).name)
        for ep, pubdate, band in sorted(bands):
            _, key, filename = bands[ep, pubdate, band]
            path = manifest.parent / "queries" / key / "responses" / filename
            selected.append((closed, ep, path, manifest.parent.name, data["status"]))
    return sorted(selected)


def clean_text(raw):
    raw = re.sub(r"<(?:br\b[^>]*|/p)>", " ", raw, flags=re.I)
    raw = re.sub(r"<img\b[^>]*?\b(?:alt|title)=[\"']([^\"']*)[\"'][^>]*>", r" \1 ", raw, flags=re.I)
    return " ".join(unescape(re.sub("<[^>]+>", "", raw)).split())


def expression(text, span):
    if len(text) > 150 or UNCLEAR.search(text):
        return {}
    left, right = text[:span[0]], text[span[1]:]
    # Each short declarative clause must bind the judgment to the named target.
    hits = [m.group(1) for m in (BEFORE.search(left), AFTER.search(right)) if m]
    out = {}
    for name, vocab in (("RETAIL_STANCE", SCORE), ("RETAIL_FEAR_SHARE", FEAR)):
        values = {vocab[h] for h in hits if h in vocab}
        if len(values) == 1:
            out[name] = values.pop()
    return out


class EmotionDemo:
    def __init__(self, days):
        self.days = days
        self.cutoffs = [stamp(day + "T12:00:00+08:00") for day in days]
        self.evidence = []
        self.pages = []
        self.counts = defaultdict(Counter)
        self.scoped = []
        self.values = defaultdict(dict)
        self.start = stamp(days[0] + "T00:00:00+08:00")

    def day_at(self, available):
        if available < self.start:
            return None
        i = bisect_right(self.cutoffs, available)
        return self.days[i] if i < len(self.days) else None

    def stock_values(self, day, stock_id):
        return {**self.values.get((day, "MARKET", "CN_A"), {}),
                **self.values.get((day, "SELF", stock_id), {})}

    def add(self, day, level, target, platform, author, doc, quote, scores, pub, raw_clock,
            available, source_path, row_index, method, thesis_id=None):
        if not scores:
            return
        for metric, score in scores.items():
            self.evidence.append(dict(day=day, slot=level, target_id=target, metric=metric,
                                      score=float(score), platform=platform, author_id=author,
                                      document_id=doc, evidence=quote, published_at=pub.isoformat(),
                                      raw_available_at=raw_clock.isoformat(), input_available_at=available.isoformat(),
                                      source_path=source_path, row_index=row_index, method=method,
                                      thesis_id=thesis_id))

    def aggregate(self):
        values = defaultdict(lambda: defaultdict(list))
        doc_keys = defaultdict(set)
        sources = defaultdict(set)
        theses = defaultdict(set)
        for e in self.evidence:
            i = self.days.index(e["day"])
            window = 1 if e["metric"].startswith("RETAIL_") else 5
            for day in self.days[i:i + window]:
                key = day, e["slot"], e["target_id"], e["metric"]
                values[key][(e["platform"], e["author_id"])].append(e["score"])
                doc_keys[key].add(e["document_id"])
                sources[key].add(e["platform"])
                if e["thesis_id"]:
                    theses[key].add((e["platform"], e["author_id"], e["thesis_id"]))
        for key, author_values in sorted(values.items()):
            day, level, target, metric = key
            authors = [fmean(v) for v in author_values.values()]
            metrics = {metric: fmean(authors)}
            if metric in ("RETAIL_STANCE","PROFESSIONAL_STANCE") and len(authors) >= 2:
                metrics[metric.replace("_STANCE","_DISAGREEMENT")] = pvariance(authors)
            if metric == "PROFESSIONAL_THESIS_COUNT":
                metrics[metric] = float(len(theses[key]))
            for name, value in metrics.items():
                self.values[(day, level, target)][f"EMO_{level}_{name}"] = value
                self.scoped.append(dict(day=day, slot=level, target_id=target, metric=name,
                                        value=value, author_count=len(authors),
                                        document_count=len(doc_keys[key]), platforms=sorted(sources[key])))

    def write(self, out):
        out = Path(out)
        out.mkdir(exist_ok=True, parents=True)
        pq.write_table(pa.Table.from_pylist(self.evidence, schema=pa.schema([
            (k, pa.float64() if k == "score" else pa.int64() if k == "row_index" else pa.string())
            for k in ("day slot target_id metric score platform author_id document_id evidence published_at "
                      "raw_available_at input_available_at source_path row_index method thesis_id").split()])),
            out / "emotion_evidence.parquet", compression="zstd")
        pq.write_table(pa.Table.from_pylist(self.scoped, schema=pa.schema([
            ("day", pa.string()), ("slot", pa.string()), ("target_id", pa.string()), ("metric", pa.string()),
            ("value", pa.float64()), ("author_count", pa.int64()), ("document_count", pa.int64()),
            ("platforms", pa.list_(pa.string()))])), out / "emotion_scope_daily.parquet", compression="zstd")
        with (out / "emotion_sample_manifest.json").open("w", encoding="utf-8") as f:
            json.dump(dict(version="explicit_expression_v1", cutoff="Asia/Shanghai 12:00 exclusive",
                           window="First noon after all input evidence becomes available. Retail one session; KOL and research five sessions including current.",
                           historical_view="Retrospectively applied extraction; this version did not run historically.",
                           sampling="Per completed or partial archived run, endpoint, publication-slice date and four-hour band, "
                                    "one nonempty page with minimum SHA256(query key). Up to 400 minimum-hash document IDs per page. "
                                    "Only Guba uses automatic anchors. Additional Guba, Xueqiu and Bilibili examples are purposively selected, excerpt-bound cases. "
                                    "Xueqiu requires an independently argued original research post. Author occupation is unverified.",
                           aggregation="Per target and window, mean per platform+author then equal-author mean. Population variance "
                                       "requires two authors. Stance -1/0/+1, fear binary among explicitly classified emotions; "
                                       "KOL management uses binary presence evidence only; unknown is missing. Research thesis count is distinct author-target-thesis keys.",
                           missing="No exhaustive platform or professional-source coverage. Attention requires 20 prior comparable "
                                   "complete sessions; change requires sufficient same-author history. Unobserved scores are null.",
                           source_revision="Sample retains earliest encountered eligible version of each platform/endpoint document. "
                                           "An identical normalized utterance by the same platform author is counted once per window.",
                           sessions=[dict(day=day, **dict(self.counts[day])) for day in self.days],
                           sources=self.pages), f, ensure_ascii=False, indent=1)


def add_retail(demo, root, reference, config, pages):
    by_symbol = reference.by_symbol
    seen = set()
    said = set()
    for closed, ep, path, run, status in pages:
        data = read_json(path)
        raw_clock = stamp(data["available_at"])
        body = data["payload"]["data"]
        path_ref = path.relative_to(root).as_posix()
        platform = PLATFORM[ep]
        order = sorted(range(len(body)), key=lambda i: stable(body[i].get(ID[ep])))
        chosen = order[:config["max_rows_per_page"]]
        demo.pages.append(dict(path=path_ref, payload_sha256=data["payload_sha256"], status=status,
                               rows=len(body), sampled=len(chosen), run=run, batch_closed_at=closed.isoformat()))
        for i in chosen:
            row = body[i]
            pub_value = row.get(STAMP[ep])
            if not pub_value:
                continue
            pub = stamp(pub_value)
            if pub.date().isoformat() < config["first_day"]:
                continue
            available = max(pub, raw_clock, closed)
            day = demo.day_at(available)
            if not day:
                continue
            counts = demo.counts[day]
            counts["sampled_" + ep] += 1
            doc = f"{platform}:{ep}:{row[ID[ep]]}"
            if doc in seen or doc in config["review_exclusions"]:
                continue
            seen.add(doc)
            author = row.get(AUTHOR[ep])
            if not author or row.get("retweet_from"):
                continue
            title, content = (clean_text(str(row.get(k) or "")) for k in ("title", "content"))
            text = content if not title or title in content else (title + "。" + content).strip("。")
            if not text or len(text) > 150 or "模拟组合" in text:
                continue
            stocks = list(STOCK.finditer(text))
            markets = list(MARKET.finditer(text))
            if len(stocks) == 1 and not markets:
                match = stocks[0]
                target = by_symbol.get(f"{match[2]}.{match[1].upper()}")
                level = "SELF"
            elif len(markets) == 1 and not stocks:
                match = markets[0]
                level, target = "MARKET", "CN_A"
            else:
                continue
            if not target:
                continue
            scores = expression(text, match.span())
            if not scores or ep == "xueqiu_posts":
                continue
            identity = day, platform, str(author), text, target
            if identity in said:
                continue
            said.add(identity)
            counts["admitted_" + ep] += 1
            demo.add(day, level, target, platform, str(author), doc, text, scores, pub, raw_clock,
                     available, path_ref, i, "explicit_expression_v1")


def add_bound_posts(demo, root, reference, config):
    indexed = {(e["document_id"], e["metric"]) for e in demo.evidence}
    for a in config["reviewed_posts"]:
        source = a["source"]
        env = read_json(root / source)
        ep = env["endpoint"]
        row = env["payload"]["data"][a["row_index"]]
        if str(row[ID[ep]]) != a["id"] or row.get("retweet_from"):
            raise ValueError(f"Post identity or authorship changed: {a['id']}")
        parts = [clean_text(row.get(k) or "") for k in ("title", "content")]
        text = " ".join(parts)
        if a["target_quote"] not in text:
            raise ValueError(f"Target evidence changed: {a['id']}")
        pub, clock = stamp(row[STAMP[ep]]), stamp(env["available_at"])
        day = demo.day_at(max(pub, clock))
        if not day or pub < demo.start:
            continue
        level = a["slot"]
        target = "CN_A" if level == "MARKET" else reference.by_symbol[a["symbol"]]
        platform = PLATFORM[ep]
        doc = f"{platform}:{ep}:{a['id']}"
        for l in a["labels"]:
            metric, quote = l["metric"], l["quote"]
            if quote not in text or (metric.startswith("PROFESSIONAL_") != (ep == "xueqiu_posts")):
                raise ValueError(f"Unverified attribution or quote: {doc} {quote}")
            if (doc, metric) in indexed:
                continue
            demo.add(day, level, target, platform, str(row[AUTHOR[ep]]), doc, quote,
                     {metric: l["value"]}, pub, clock, max(pub, clock), source, a["row_index"],
                     "reviewed_guba" if ep != "xueqiu_posts" else "reviewed_original_research",
                     l.get("thesis_id"))
        demo.counts[day]["reviewed_" + ep] += 1


def build_emotions(days, root, *, reference):
    root = Path(root)
    config = read_json(root / "config/info_factor_demo_emo.json")
    demo = EmotionDemo(list(days))
    start = demo.start
    pages = select_pages(root / "data/raw_retail/cnopendata", start, demo.cutoffs[-1])
    add_retail(demo, root, reference, config, pages)
    add_bound_posts(demo, root, reference, config)
    kol_registry = read_json(root / "config/bilibili_kol_registry.json")
    approved_uids = {str(a["uid"]) for a in kol_registry["accounts"]}
    for a in config["kol_annotations"]:
        path = root / a["source"]
        record = read_json(path)
        if str(record["metadata"]["author_uid"]) not in approved_uids:
            raise ValueError(f"KOL is outside the registered authors: {path}")
        text = (path.parent / "original.txt").read_text(encoding="utf-8")
        pub = stamp(record["metadata"]["published_at"])
        raw_clock = stamp(record["available_at"])
        day = demo.day_at(max(raw_clock, pub))
        if day is None or pub < start:
            continue
        if a["scope_evidence"] not in text:
            raise ValueError(f"Missing KOL target evidence: {path}")
        for label in a["labels"]:
            if label["quote"] not in text:
                raise ValueError(f"Missing KOL expression evidence: {path}")
            demo.add(day, "MARKET", a["scope_id"], "bilibili", record["metadata"]["author_uid"],
                     "bilibili:" + record["content_id"], label["quote"], {label["metric"]: label["value"]},
                     pub, raw_clock, max(raw_clock, pub), a["source"], None, "bound_excerpt_v1")
        demo.counts[day]["admitted_kol_documents"] += 1
    demo.aggregate()
    return demo
