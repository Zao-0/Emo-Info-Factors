import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from tools.info_factor_demo import policy_extract


@pytest.fixture
def packet():
    return {"issue":"稳市安排","source":{"id":"release","text":"决定由甲机构加力运用甲工具提供全市场流动性支持。",
            "published_at":"2026-11-27T12:24:37+08:00","authority_verified":True},
            "history":[{"id":"baseline","text":"甲机构可以运用甲工具。","published_at":"2026-11-06T18:00:00+08:00"}]}


@pytest.fixture
def response():
    return dict(scope="market",novelty="strengthened",action="decision",direction="positive",
                actor_quote="甲机构",tool_quote="甲工具",change_quote="加力运用甲工具",
                evidence_quote="提供全市场流动性支持",baseline_id="baseline",baseline_quote="甲机构可以运用甲工具")


def test_scope_grades_and_unknown(packet,response):
    assert policy_extract.assess(packet,response)["grade"]==2
    assert policy_extract.assess(packet,dict(response,action="guidance",tool_quote=None))["grade"]==1
    assert policy_extract.assess(packet,dict(response,novelty="repeat"))["grade"]==0
    assert policy_extract.assess(packet,dict(response,scope="unknown"))["grade"] is None
    assert policy_extract.assess(packet,dict(response,baseline_id=None,baseline_quote=None))["grade"] is None
    packet["source"]["authority_verified"]=False
    assert policy_extract.assess(packet,response)["status"]=="needs_review"


def test_only_verbatim_prior_evidence_is_allowed(packet,response):
    with pytest.raises(ValueError,match="quotation"):
        policy_extract.assess(packet,dict(response,change_quote="已注资100亿元"))
    packet["history"][0]["published_at"]=packet["source"]["published_at"]
    with pytest.raises(ValueError,match="predate"):
        policy_extract.model_input(packet)


def test_compatible_server_receives_only_source_and_asof_context(packet,response):
    requests=[]
    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append((self.path,json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"choices":[{"message":{"content":json.dumps(response)}}]}).encode())

        def log_message(self,*args):
            pass
    with HTTPServer(("127.0.0.1",0),Server) as server:
        worker=Thread(target=server.handle_request,daemon=True)
        worker.start()
        raw=policy_extract.extract(f"http://127.0.0.1:{server.server_port}/v1","test-model",packet)
        worker.join(timeout=5)
    url,body=requests.pop()
    assert url=="/v1/chat/completions" and body["model"]=="test-model"
    assert json.loads(body["messages"][1]["content"])==policy_extract.model_input(packet)
    assert policy_extract.assess(packet,raw)["grade"]==2
