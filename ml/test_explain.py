"""Small checks of explain.py with a fake model; no compiler or model needed."""
import explain
import explain_trace

TOY = """
FUNCTION_BLOCK v1
VAR_INPUT a, b, c : BOOL; END_VAR
VAR_OUTPUT q : BOOL; END_VAR
q := FALSE;
IF a AND NOT b THEN q := TRUE; END_IF
IF c THEN q := FALSE; END_IF
END_FUNCTION_BLOCK
"""


def test_trace():
    program = explain_trace.Program(TOY, "v1")
    for wrong in ({"a": False}, {"b": True}, {"c": True}):
        values = {"a": True, "b": False, "c": False, **wrong}
        assert explain_trace.trace(program, values, {"a", "b", "c"}, "q", True) == next(iter(wrong))


def test_obfuscate():
    (out,), n = explain.obfuscate(["VAR xA : BOOL; END_VAR (* xA *) XA := TRUE;"])
    assert "xa" not in out.lower() and out.count(n("xA")) == 2


def test_score_with_fake_model():
    n = lambda path: path
    code = TOY.replace("v1", "FB_Cell")
    values = {k: False for k in explain.INPUTS + explain.CMDS + explain.NUMBERS + explain.STORED}
    question = {"values": values, "target": "q", "wanted": True, "answer": "Di.xEStopOk"}
    ai, traced, _ = explain.score([question], code, n, lambda text: "reason\nANSWER: Di.xEStopOk\n")
    assert ai == [True] and len(traced) == 1
    assert explain.read_answer("no line") == ""
    assert explain.verdict([True] * 36 + [False] * 4, [True] * 30 + [False] * 10)[2]
    assert not explain.verdict([True] * 36 + [False] * 4, [True] * 31 + [False] * 9)[2]


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("ok")
