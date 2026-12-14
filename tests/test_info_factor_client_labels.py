import json

from tools.info_factor_demo.client_rosters import PublicArchive, _resolve
from workspace_paths import PROJECT_ROOT


def test_low_pb_padded_label_still_requires_the_same_identity_and_entire_prior_roster():
    folder = PROJECT_ROOT / "data/reference_sources/ths_client/20261125_launch"
    archives = []
    for side in ("before", "after"):
        receipt = json.loads((folder / f"{side}.json").read_bytes())
        manifest = {r["file"].lower(): r for r in receipt["files"]}
        archives.append(PublicArchive(folder, side, manifest))
    before, after = archives
    file, key = "block_c0c5.ini", "C05B"
    source = before.manifest[file]
    observed = before.roster(file, key)
    project = dict(source_file=file, scope_type="index", scope_name="低市净率",
                   source_version=source["version"] + "#" + source["sha256"],
                   client_member_files=[file], symbols=observed)
    assert before.files[file]["BLOCK_NAME_MAP_TABLE"][key] == "低市净率 "
    result, error = _resolve(project, before, after)
    assert error is None and result[:2] == (file, key)
    updated = result[-1]
    assert len(updated) == len(observed) == 200
    assert len(updated-observed) == len(observed-updated) == 15
    assert _resolve(dict(project, symbols=set()),before,after)[0] is None
    assert _resolve(dict(project, client_internal_key="BADD"),before,after)[0] is None
    after.files[file]["BLOCK_NAME_MAP_TABLE"][key] = "低市盈率"
    assert _resolve(project,before,after)[0] is None
