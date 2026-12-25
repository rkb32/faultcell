"""The recorder against the real PLC code (PC test build), not a stand-in."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SO = Path.home() / "faultcell-tools" / "cell.so"
sys.path[:0] = [str(ROOT / "mes"), str(ROOT / "drill")]


@pytest.mark.skipif(not SO.exists(), reason="needs the RuSTy build (build.sh)")
def test_records_match_the_plc_counters(tmp_path):
    import tc_record
    from plc import LocalPlc
    result = tc_record.session(LocalPlc(str(SO), ROOT / "plc/types.st"), str(tmp_path / "run.db"), str(tmp_path))
    assert result["match"], result
    assert result["database"]["nNoRead"] >= 2 and result["database"]["nGood"] > 3
    assert [f["fault"] for f in result["faults"]] != [] and all(f["steps"] > 0 for f in result["faults"])
