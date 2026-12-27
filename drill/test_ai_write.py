"""Run in Linux/WSL: python3 -m pytest -q test_ai_write.py. No model is called."""
import shlex
import sys
import tempfile

import ai_write
import drill


def test_cases_and_prompt():
    assert len(ai_write.CASES) == 20
    assert {cause or alarm for alarm, cause in ai_write.CASES} == set(ai_write.WRONG) == set(ai_write.REPAIR)
    assert set(drill.CAUSES) <= set(ai_write.WRONG)
    code = ai_write.plc_code()
    assert "(*" not in code and "FB_Cell" in code


def test_fake_model(tmp_path):
    script = tmp_path / "fake.py"
    script.write_text('import sys\nsys.stdin.read()\n'
                      'print(\'Sure: {"candidates": [["HMI_CLEAR"], ["NOPE"], [], ["X"]]}\')\n')
    command, cwd = ai_write.model_command(shlex.join([sys.executable, str(script)]))
    lists, raw = ai_write.ask(command, cwd, "p")
    assert lists == [["HMI_CLEAR"], ["NOPE"], []] and len(raw) == 1
    assert [ai_write.usable(s, ["HMI_CLEAR"]) for s in lists] == [True, False, False]
    script.write_text('print("no idea")\n')
    lists, raw = ai_write.ask(command, tempfile.mkdtemp(), "p")
    assert lists == [] and len(raw) == 2


def test_pass_bar():
    rows = [{"ai": True, "a": i < 17, "b": i < 17} for i in range(20)]
    assert ai_write.verdict(rows)[1] == "PASS"
    rows = [{"ai": True, "a": i < 18, "b": i < 17} for i in range(20)]
    assert ai_write.verdict(rows)[1] == "FAIL"
