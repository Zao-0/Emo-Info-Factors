from tools.info_factor_demo.policy_candidates import attribution, matched_passages


def test_candidates_require_local_actor_and_topic_with_traceable_spans():
    body = "国务院召开例会。会议指出要完善资本市场交易制度。"
    hits = matched_passages("", body)
    assert len(hits) == 1
    assert hits[0]["quote"] == body[hits[0]["start"]:hits[0]["end"]]
    assert hits[0]["authority_terms"] == ["国务院"]
    assert hits[0]["market_or_tool_terms"] == ["资本市场"]
    for unrelated in ("美国国务院：关注股市。", "国务院召开例会。\n会议指出要完善资本市场交易制度。",
                      "国务院召开研讨会，研究卫生政策。", "市场人士分析了资本市场交易制度。"):
        assert matched_passages("", unrelated) == []


def test_official_statement_and_commentary_can_coexist():
    headline = "券商首席解读交易制度"
    hits = matched_passages(headline, "证监会：完善资本市场交易制度。")
    assert attribution(headline, hits, None) == "commentary_with_official_cues"
    assert attribution("", hits, None) == "reported_official_action_cues"
