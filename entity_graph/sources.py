"""Restartable public-source cache. Capture responses; do not backdate retrieval."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import time
import re
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode

from .store import utc_now, encoded


class SourceCache:
    def __init__(self, directory):
        self.root = Path(directory)
        self.root.mkdir(parents=True, exist_ok=True)

    def post_form(self,url,form,*,key,timeout=40):
        """Retain a public search response and its exact non-secret parameters."""
        receipt=self.root/(key+'.receipt.json');body_path=self.root/(key+'.body')
        data=urlencode(form).encode('utf8');request_hash=hashlib.sha256(data).hexdigest()
        if receipt.exists():
            r=json.loads(receipt.read_text(encoding='utf8'));body=body_path.read_bytes()
            if r['url']!=url or r.get('request_sha256')!=request_hash or hashlib.sha256(body).hexdigest()!=r['sha256']:
                raise ValueError('Cached search response identity/hash mismatch')
            return r,body
        started=utc_now()
        try:
            with urlopen(Request(url,data=data,headers={'User-Agent':'FinLM public historical disclosure research','Content-Type':'application/x-www-form-urlencoded; charset=UTF-8','Accept-Encoding':'identity'}),timeout=timeout) as response:
                body=response.read()
                r={'url':url,'resolved_url':response.geturl(),'status':response.status,'request_method':'POST','request_form':form,'request_sha256':request_hash,'content_type':response.headers.get('Content-Type'),'first_received_at':started,'retrieved_at':utc_now(),'bytes':len(body),'file':key+'.body','sha256':hashlib.sha256(body).hexdigest()}
            json.loads(body)
        except Exception as e:
            with (self.root/'failures.jsonl').open('a',encoding='utf8') as f:f.write(encoded({'url':url,'request_sha256':request_hash,'at':utc_now(),'error':type(e).__name__,'detail':str(e)})+'\n')
            raise
        body_path.write_bytes(body);receipt.write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        return r,body

    def fetch(self, url, *, key=None, timeout=40, headers=None):
        key = key or hashlib.sha256(url.encode()).hexdigest()
        receipt = self.root / (key + ".receipt.json")
        if receipt.exists():
            r = json.loads(receipt.read_text(encoding="utf-8"))
            if r['url'] != url:
                raise ValueError('Cached source URL mismatch: ' + key)
            body = (self.root / r["file"]).read_bytes()
            if hashlib.sha256(body).hexdigest() != r["sha256"]:
                raise ValueError("Corrupt source cache: " + key)
            return r, body
        started = utc_now()
        request = Request(url, headers=headers or {"User-Agent": "FinLM public historical disclosure research"})
        partial=self.root/(key+'.partial')
        meta_path=self.root/(key+'.partial.json')
        try:
            offset=partial.stat().st_size if partial.exists() else 0
            oldmeta=json.loads(meta_path.read_text()) if meta_path.exists() else {}
            if oldmeta and oldmeta['url']!=url:raise ValueError('Partial URL mismatch')
            started=oldmeta.get('first_received_at',started)
            segmented='goldencopy.gleif.org' in url and '/lei2/' in url
            while True:
                h=dict(headers or {'User-Agent':'FinLM public historical disclosure research'})
                h['Accept-Encoding']='identity'
                if segmented or offset:
                    h['Range']=f'bytes={offset}-{offset+64*1024*1024-1}'
                    if offset and oldmeta.get('etag'):h['If-Range']=oldmeta['etag']
                with urlopen(Request(url,headers=h),timeout=timeout) as response:
                    cr=response.headers.get('Content-Range')
                    if response.status==206:
                        match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',cr or '')
                        if not match or int(match[1])!=offset:raise ValueError('Invalid range response')
                        total=int(match[3]);end=int(match[2])+1
                    else:
                        offset=0
                        total=int(response.headers['Content-Length']) if response.headers.get('Content-Length') else None
                        end=total
                    metadata={'url':url,'first_received_at':started,'etag':response.headers.get('ETag'),'total_bytes':total,'resolved_url':response.geturl()}
                    if offset and oldmeta.get('etag') and metadata['etag']!=oldmeta['etag']:raise ValueError('Archive ETag changed during resume')
                    meta_path.write_text(json.dumps(metadata),encoding='utf8');oldmeta=metadata
                    with partial.open('ab' if offset else 'wb') as f:
                        while True:
                            chunk=response.read(1024*1024)
                            if not chunk:break
                            f.write(chunk);offset+=len(chunk)
                    if end is not None and offset!=end:raise ValueError(f'Incomplete range: {offset} != {end}')
                    r={'url':url,'resolved_url':response.geturl(),'status':response.status,
                       'content_type':response.headers.get('Content-Type'),'last_modified_header':response.headers.get('Last-Modified'),
                       'gleif_publish_date_header':response.headers.get('x-gleif-publish-date'),'first_received_at':started,
                       'retrieved_at':utc_now(),'bytes':offset,'file':key+'.body'}
                    if total is None or offset==total:break
            body=partial.read_bytes();r['sha256']=hashlib.sha256(body).hexdigest()
        except Exception as exc:
            with (self.root / "failures.jsonl").open("a", encoding="utf-8") as f:
                f.write(encoded({"url": url, "at": utc_now(), "error": type(exc).__name__, "detail": str(exc)}) + "\n")
            raise
        # Another worker may have finished the same immutable archive meanwhile.
        # Preserve the first receipt instead of silently changing retrieval history.
        if receipt.exists():
            previous = json.loads(receipt.read_text(encoding="utf-8"))
            if previous["sha256"] != r["sha256"]:
                raise ValueError("Source changed during concurrent retrieval: " + key)
            return previous, body
        (self.root / r["file"]).write_bytes(body)
        receipt.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        partial.unlink(missing_ok=True);meta_path.unlink(missing_ok=True)
        return r, body
