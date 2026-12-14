"""Run a frozen, single-turn blind review through Alibaba Cloud Model Studio.

Python 3.9+ / standard library. Run with --help. Never submit workbooks,
human annotations, previous model outputs or credentials in message content.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import datetime as dt
from email.utils import parsedate_to_datetime
import getpass
import hashlib
import http.client
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import ssl
import sys
import time
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
MODEL = "deepseek-v4.1-flash-1017"
DEFAULT_MAX_TOKENS = 32768
LEGACY_MAX_TOKENS = 4096
PKT_SHA = "e356410bc69f4ca3c1c8509442539208337688443b4096c86a8a6e382ea852b1"
RUBRIC_SHA = "844b8372042c1174f0064c0420fd481a3c7019a14a2e6f96275d6f79dcb7dc7d"
BEIJING = "https://dashscope.aliyuncs.com/compatible-mode/v1"
ALLOWED = re.compile(
    r"https://(?:dashscope(?:-intl)?\.aliyuncs\.com|"
    r"[a-z0-9][a-z0-9-]{0,62}\.(?:cn-beijing|us-east-1|ap-southeast-1|"
    r"eu-central-1|ap-northeast-1|cn-hongkong)\.maas\.aliyuncs\.com)/compatible-mode/v1"
)
INPUT_KEYS = {"id", "source", "post_id", "time", "text", "context", "market"}
SCORE_KEYS = {"id", "target", "future", "experience", "risk", "confidence", "note"}
JSON_REQUEST = "\n输出仅一个合法 JSON 对象。id 与样本一致；数值档用整数，文字选项沿用量表。不输出额外字段。"


class ReviewError(Exception):
    """Actionable operational problem, safe to print."""


class ScoreError(ReviewError):
    """Unusable answer for an individual item."""


class BlockedItem(ScoreError):
    """A server-side content decision for this single sample."""


class Temporary(ReviewError):
    def __init__(self, message, delay=None):
        super().__init__(message)
        self.delay = delay


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def base_url(value):
    base = value.rstrip("/")
    if not ALLOWED.fullmatch(base):
        raise ReviewError("Base URL 须为官方阿里云 HTTPS 工作空间或北京/新加坡兼容地址，以 /compatible-mode/v1 结尾。")
    return base


def load_inputs():
    try:
        from export_review import LAYOUT, LAYOUT_SHA256
    except ImportError:
        raise ReviewError("缺少配套 Excel 导出程序 export_review.py。") from None
    if not LAYOUT.is_file() or sha(LAYOUT.read_bytes()) != LAYOUT_SHA256:
        raise ReviewError("Excel 空模板缺失或校验失败，请恢复 input/layout.xlsx。")
    p = (HERE / "input/packets.json").read_bytes()
    r = (HERE / "input/rubric.txt").read_bytes()
    if (sha(p), sha(r)) != (PKT_SHA, RUBRIC_SHA):
        raise ReviewError("冻结输入或量表校验失败，请恢复随包原文件。")
    packets = json.loads(p)
    if len(packets) != 300 or [x["id"] for x in packets] != [f"S{i:03d}" for i in range(1, 301)]:
        raise ReviewError("冻结样本的数量或编号不完整。")
    if any(set(x) != INPUT_KEYS or not all(type(v) is str for v in x.values()) for x in packets):
        raise ReviewError("样本必须仅包含规定的七个原始输入字段。")
    return packets, r.decode("utf-8")


def request_body(model, rubric, packet, max_tokens):
    if set(packet) != INPUT_KEYS:
        raise ReviewError("意外的输入字段；已阻止发送。")
    return {"model": model, "messages": [
        {"role": "system", "content": rubric + JSON_REQUEST},
        {"role": "user", "content": canonical(packet)}],
        "stream": False, "enable_search": False, "max_tokens": max_tokens,
        "response_format": {"type": "json_object"}}


def check_score(value, sample):
    if type(value) is not dict or set(value) != SCORE_KEYS or value["id"] != sample:
        raise ScoreError("返回字段或样本编号不符")
    for field in ("target", "note"):
        t = value[field]
        if not isinstance(t, str) or not t.strip() or len(t) > 8000 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", t):
            raise ScoreError(f"{field} 为空、过长或含非法控制字符")
    for field, lo, hi, alternatives in (
        ("future", -5, 5, ("方向不明", "信息不足", "无关")),
        ("experience", -5, 5, ("未表达", "信息不足")),
        ("risk", 0, 3, ("信息不足",)), ("confidence", 1, 3, ())):
        v = value[field]
        if not ((type(v) is int and lo <= v <= hi) or (type(v) is str and v in alternatives)):
            raise ScoreError(f"{field} 超出量表")
    return value


def unique_pairs(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("重复 JSON 字段")
        d[k] = v
    return d


def extract(reply, sample, model):
    try:
        # No implicit alias substitution; only the requested snapshot may enter this run.
        if reply.get("model") != model:
            raise ReviewError("服务返回的 model 未与请求模型精确匹配；为避免混用模型，本次未保存。")
        c = reply["choices"][0]
        if c.get("finish_reason") == "content_filter":
            raise BlockedItem("服务对本条启用了内容过滤")
        if c.get("finish_reason") != "stop":
            reason = str(c.get("finish_reason", ""))[:64]
            raise ScoreError(f"输出未正常结束（{reason}）")
        answer = json.loads(c["message"]["content"], object_pairs_hook=unique_pairs)
        score = check_score(answer, sample)
        # Never retain reasoning_content or raw completions. Keep server counters / receipt.
        return score, {"returned_model": model, "request_id": reply.get("id"),
                       "created": reply.get("created"), "usage": reply.get("usage")}
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        raise ScoreError("未返回符合约定的 JSON 评分") from None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def retry_after(value):
    if not value:
        return None
    try:
        return max(0, int(value))
    except ValueError:
        try:
            return max(0, parsedate_to_datetime(value).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            return None


def call_api(endpoint, key, body, timeout):
    # Validate the actual credential destination, including calls from library code.
    url = base_url(endpoint) + "/chat/completions"
    req = urllib.request.Request(url, method="POST", data=canonical(body).encode("utf-8"),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as response:
            data = response.read(4_000_001)
            if len(data) > 4_000_000:
                raise ScoreError("返回内容超过读取上限")
            try:
                return json.loads(data)
            except (UnicodeDecodeError, ValueError):
                raise Temporary("服务返回了无效 JSON") from None
    except urllib.error.HTTPError as error:
        status = error.code
        with error:
            # Never print server body or key. Expose only a short machine-readable error code.
            errcode = ""
            try:
                obj = json.loads(error.read(20000))
                raw = str(obj.get("error", {}).get("code") or obj.get("code") or "")
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", raw) and key not in raw:
                    errcode = " " + raw
            except (TypeError, ValueError, AttributeError, OSError):
                pass
            msg = f"HTTP {status}{errcode}"
            if status in (400,403) and errcode.strip() in ("DataInspectionFailed","InputDataInspectionFailed","OutputDataInspectionFailed"):
                raise BlockedItem(msg) from None
            if status in (408, 425, 429, 500, 502, 503, 504):
                raise Temporary(msg, retry_after(error.headers.get("Retry-After"))) from None
            if status in (401, 403, 404):
                msg += "。请核对百炼密钥与地域、工作空间、模型权限及模型 ID。不会自动切换模型。"
            elif 300 <= status < 400:
                msg += "。已拒绝重定向，密钥不会转发。"
            raise ReviewError(msg) from None
    except (urllib.error.URLError, OSError, http.client.IncompleteRead) as exc:
        if isinstance(getattr(exc, "reason", exc), ssl.SSLCertVerificationError):
            raise ReviewError("TLS 证书校验失败，未发送评分。") from None
        raise Temporary("网络连接中断或超时") from None


def one(endpoint, key, body, item, timeout, retries, transport, sleep):
    for i in range(retries + 1):
        try:
            return extract(transport(endpoint, key, body, timeout), item, body["model"])
        except BlockedItem:
            raise
        except (ScoreError, Temporary) as exc:
            if i == retries:
                raise
            delay = max(min(30, 2 ** i) + random.random(), getattr(exc, "delay", None) or 0)
            if delay > 300:
                raise Temporary(f"服务要求至少等待 {delay:.0f} 秒，请稍后续跑。") from None
            print(f"{item} {exc}，{delay:.1f} 秒后重试。", file=sys.stderr)
            sleep(delay)


def configure(conn, settings, max_tokens, previous_settings=None):
    """Recognize exactly the frozen 4096 -> 32768 transition under the run lock."""
    with conn:
        conn.execute("CREATE TABLE IF NOT EXISTS run (singleton INTEGER PRIMARY KEY CHECK(singleton=1), settings TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS scores (id TEXT PRIMARY KEY, answer TEXT NOT NULL, receipt TEXT NOT NULL, saved_utc TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS exports (path TEXT PRIMARY KEY, sha256 TEXT NOT NULL)")
        old = conn.execute("SELECT settings FROM run WHERE singleton=1").fetchone()
        upgrade = (old is not None and old[0] != canonical(settings)
                   and previous_settings is not None and old[0] == canonical(previous_settings))
        if old is not None and old[0] != canonical(settings) and not upgrade:
            raise ReviewError("此断点目录属于不同模型、端点、输入或请求设置。请恢复原设置，或指定新的 --run-dir。")
        conn.execute("CREATE TABLE IF NOT EXISTS score_limits (id TEXT PRIMARY KEY REFERENCES scores(id), max_tokens INTEGER NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS token_limit_changes (changed_utc TEXT NOT NULL, from_tokens INTEGER NOT NULL, to_tokens INTEGER NOT NULL, preserved_count INTEGER NOT NULL, old_settings TEXT NOT NULL, new_settings TEXT NOT NULL)")
        if old is None:
            conn.execute("INSERT INTO run VALUES(1,?)", (canonical(settings),))
        # Legacy databases lack score_limits. Each former row used the verified old template.
        conn.execute("INSERT INTO score_limits SELECT s.id, ? FROM scores s LEFT JOIN score_limits l ON l.id=s.id WHERE l.id IS NULL",
                     (LEGACY_MAX_TOKENS if upgrade else max_tokens,))
        if upgrade:
            count = conn.execute("SELECT count(*) FROM scores").fetchone()[0]
            conn.execute("INSERT INTO token_limit_changes VALUES (?,?,?,?,?,?)",
                         (dt.datetime.now(dt.timezone.utc).isoformat(), LEGACY_MAX_TOKENS, max_tokens, count,
                          old[0], canonical(settings)))
            conn.execute("UPDATE run SET settings=? WHERE singleton=1", (canonical(settings),))
            print(f"已切换输出上限 {LEGACY_MAX_TOKENS} → {max_tokens}，保留 {count} 条已保存评分。", flush=True)


@contextmanager
def exclusive(db):
    # Separate connection prevents two paid callers scoring the same row concurrently.
    con = sqlite3.connect(db, timeout=0.1, isolation_level=None)
    try:
        try:
            con.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            raise ReviewError("已有进程使用此断点目录，或目录不可写。") from None
        yield
    finally:
        con.close()


def read_scores(conn, packets, model):
    by_id = {p["id"] for p in packets}
    scores = {}
    for sid, raw, receipt in conn.execute("SELECT id,answer,receipt FROM scores"):
        if sid not in by_id or json.loads(receipt).get("returned_model") != model:
            raise ReviewError("断点内的样本或模型来源无效。")
        scores[sid] = check_score(json.loads(raw), sid)
    return scores


def get_key():
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key and sys.stdin.isatty():
        key = getpass.getpass("百炼 API Key（输入时不回显）: ").strip()
    if not key or not key.isascii() or not re.fullmatch(r"[!-~]+", key):
        raise ReviewError("请在终端输入密钥，或先设置 DASHSCOPE_API_KEY。")
    return key


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model", default=MODEL, help="百炼模型 ID，默认使用指定的固定快照")
    p.add_argument("--base-url", default=BEIJING, help="百炼兼容接口地址，默认北京")
    p.add_argument("--run-dir", type=Path, help="SQLite 断点目录，默认 runs/<model>")
    p.add_argument("--output", type=Path, help="最终 .xlsx 文件，默认在断点目录")
    p.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS, help="每次请求的输出 token 上限，默认 32768")
    p.add_argument("--timeout", type=int, default=900, help="每次请求超时秒数，默认 900")
    p.add_argument("--retries", type=int, default=2, help="暂时错误或无效评分的最大额外尝试次数，默认 2")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--check", action="store_true", help="离线校验 300 条输入和量表，不读取密钥")
    g.add_argument("--export-only", action="store_true", help="只从完整断点导出；不读取密钥或发送请求")
    g.add_argument("--limit", type=int, help="本次最多尝试多少条未完成的样本")
    return p


def run(args, *, transport=call_api, key_reader=get_key, sleep=time.sleep, exporter=None):
    endpoint = base_url(args.base_url)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", args.model):
        raise ReviewError("模型 ID 格式不正确。")
    if args.max_tokens < 1 or args.timeout < 1 or args.retries < 0 or (args.limit is not None and args.limit < 1):
        raise ReviewError("timeout、max-tokens、limit 须大于 0，retries 不得小于 0。")
    packets, rubric = load_inputs()
    if args.check:
        print(f"已离线验证 {len(packets)} 条冻结样本、量表与 Excel 空模板。模型 {args.model}，端点 {endpoint}，输出上限 {args.max_tokens}，超时 {args.timeout} 秒。未请求 API。")
        return 0
    folder = (args.run_dir or HERE / "runs" / args.model).resolve()
    out = (args.output or folder / "DeepSeek_盲评_300条.xlsx").resolve()
    if out.suffix.lower() != ".xlsx":
        raise ReviewError("输出文件扩展名须为 .xlsx。")
    if args.export_only and not (folder / "review.sqlite3").is_file():
        raise ReviewError("尚无此运行的断点，无可导出结果。")
    folder.mkdir(parents=True, exist_ok=True)
    sample_request = request_body(args.model, rubric, packets[0], args.max_tokens)
    sample_request["messages"][1]["content"] = "<packet>"
    config = {"version": 1, "model": args.model, "base_url": endpoint, "packets_sha256": PKT_SHA,
              "rubric_sha256": RUBRIC_SHA, "request_template_sha256": sha(canonical(sample_request).encode())}
    # Reconstruct the literal legacy request, holding all other request parameters constant.
    previous_config = None
    if args.model == MODEL and args.max_tokens == DEFAULT_MAX_TOKENS:
        legacy = dict(sample_request, max_tokens=LEGACY_MAX_TOKENS)
        previous_config = dict(config, request_template_sha256=sha(canonical(legacy).encode()))
    from contextlib import closing
    with exclusive(folder / "run.lock.sqlite3"), closing(sqlite3.connect(folder / "review.sqlite3")) as db:
        configure(db, config, args.max_tokens, previous_config)
        scores = read_scores(db, packets, args.model)
        pending = [p for p in packets if p["id"] not in scores]
        count = len(packets)
        if not args.export_only and pending:
            key = key_reader()
            for item in pending[:args.limit]:
                sid = item["id"]
                body = request_body(args.model, rubric, item, args.max_tokens)
                try:
                    score, receipt = one(endpoint, key, body, sid, args.timeout, args.retries, transport, sleep)
                except ScoreError as exc:
                    print(f"{sid} 暂未保存：{exc}。下次将重新尝试。", file=sys.stderr)
                    continue
                with db:
                    db.execute("INSERT INTO scores VALUES(?,?,?,?)", (sid, canonical(score), canonical(receipt),
                               dt.datetime.now(dt.timezone.utc).isoformat()))
                    db.execute("INSERT INTO score_limits VALUES(?,?)", (sid, body["max_tokens"]))
                scores[sid] = score
                print(f"{sid} 已保存 {len(scores)}/{count}", flush=True)
        if len(scores) != count:
            missing = count - len(scores)
            print(f"已保存 {len(scores)}/{count}，剩余 {missing}。断点位于 {folder}。未导出 Excel。")
            if args.export_only or args.limit is None or missing > len(pending) - min(len(pending), args.limit):
                return 2
            return 0
        if out.exists():
            row = db.execute("SELECT sha256 FROM exports WHERE path=?", (str(out),)).fetchone()
            if row and row[0] == sha(out.read_bytes()):
                print(f"已验证完整工作簿：{out}")
                return 0
            raise ReviewError("目标工作簿已存在且并非此断点已登记的相同文件。请另选 --output，保留已有工作。")
        if exporter is None:
            from export_review import export_workbook as exporter
        out.parent.mkdir(parents=True, exist_ok=True)
        import tempfile
        with tempfile.TemporaryDirectory(dir=out.parent) as temp:
            staged = Path(temp) / out.name
            exporter(packets, [scores[p["id"]] for p in packets], staged, args.model, "阿里云百炼")
            digest = sha(staged.read_bytes())
            staged.replace(out)
        with db:
            db.execute("INSERT OR REPLACE INTO exports VALUES(?,?)", (str(out), digest))
        print(f"已导出 {count} 条：{out}")
        return 0


def main():
    try:
        return run(parser().parse_args())
    except KeyboardInterrupt:
        print("已中断。已提交的评分会在下次运行时跳过。", file=sys.stderr)
        return 130
    except (ReviewError, OSError, sqlite3.Error, ValueError) as exc:
        print(f"未完成：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
