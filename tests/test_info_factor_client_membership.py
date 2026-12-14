from tools.info_factor_demo.reference import Reference, _client_identity
from tools.info_factor_demo.refresh import comparable_version


def test_latest_complete_client_wins_and_same_day_late_update_waits_for_next_session():
    ref = Reference.__new__(Reference)
    first = dict(scope_type="board",scope_id="概念/885338",scope_name="融资融券", valid_from="2026-10-28",
                 valid_to="2026-11-26",valid_to_known_at="2026-11-25T15:26:19+08:00",
                 available_at="2026-11-20T19:15:25+08:00",basis="client_complete_until_replaced",
                 source_version="A",source_family="ths_client",symbols={"OLD.SZ"},source="client",
                 coverage="客户端版本内成员已取齐")
    second = dict(first, valid_from="2026-11-26",valid_to=None,available_at=first["valid_to_known_at"],
                  source_version="B",symbols={"NEW.SZ"})
    web = dict(first,basis="observed_only",source_family="ths_web",valid_from=None,source_version=None,
               coverage="网页可见部分",symbols={"VISIBLE.SZ"})
    ref.snapshots = dict(old=first,web=web,new=second)
    for mode in ["strict","reconstructed"]:
        evidence, names = ref._membership_selection("2026-11-25","board","概念/885338",mode)
        assert (evidence["basis"],evidence["source_version"],names) == ("client_version_carried","A",{"OLD.SZ"})
        assert ref._membership_selection("2026-11-26","board","概念/885338",mode)[1] == {"NEW.SZ"}
    assert not ref._membership_selection("2026-11-19","board","概念/885338","strict")[1]
    assert ref._membership_selection("2026-11-19","board","概念/885338","reconstructed")[1] == {"OLD.SZ"}
    assert comparable_version(web,"board") is None
    assert comparable_version(first,"board") != comparable_version(second,"board")


def test_ths_client_candidate_codes_are_not_publisher_indices():
    project = {"项目键":"指数/000006","类别":"指数","说明":"客户端指标股；内部键 CE73；同名行情码候选 1B0006"}
    assert _client_identity(project,"block_c6.ini") == "指数/THS_CLIENT:block_c6.ini:CE73"
