"""Rank one observation per Bilibili reply and attach its conversation context."""
from collections import Counter
from datetime import datetime


def time_key(s):
    value=datetime.fromisoformat(s)
    if value.utcoffset() is None:
        raise ValueError("Comment timestamps require a time zone")
    return value


def latest(rows):
    result={}
    for row in rows:
        key=(row["bvid"],row["rpid"])
        if not str(key[1]).isdigit():
            raise ValueError(key)
        when=time_key(row["observed_at"])
        old=result.get(key)
        if old is None or when>=time_key(old["observed_at"]):
            result[key]=row
    return result


def ranking(rows, limit=10):
    """Likes descending, then publication time and numeric reply ID for cutoff ties."""
    pool=[r for r in rows if type(r.get("likes")) is int and r["likes"]>=0]
    pool.sort(key=lambda r:(-r["likes"],time_key(r["published_at"]),int(r["rpid"])))
    counts=Counter(r["likes"] for r in pool)
    first={}
    result=[]
    for i,row in enumerate(pool[:limit],1):
        n=row["likes"]
        rank=first.setdefault(n,i)
        result.append(dict(row,position=i,like_rank=rank,tied_count=counts[n],
                           same_likes_beyond_limit=max(0,rank+counts[n]-1-limit)))
    return result


def with_context(row, lookup):
    """Keep commenter speech separate from quoted or implied parent content."""
    extra={}
    missing=[]
    for label in ("root","parent"):
        ref=row[label+"_id"]
        if not ref or str(ref)=="0":
            extra[label]=None
            continue
        ancestor=lookup.get((row["bvid"],str(ref)))
        if ancestor is None:
            missing.append(label)
            extra[label]=None
        else:
            extra[label]={k:ancestor.get(k) for k in (
                "rpid","nickname","author_id","is_uploader","published_at","text","pictures","url")}
    return dict(row,**extra,missing_context=missing)
