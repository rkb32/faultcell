"""Turns a .rungs file into a ladder block (PLCopen XML, for TwinCAT) and the same logic as structured text.

python ladder/ladder.py xml > panel.xml     ladder block FB_PanelLogic
python ladder/ladder.py xml ladder/interlock.rungs > locks.xml     ladder block FB_Interlocks
python ladder/ladder.py st  > panel.st      same block in structured text (PC build)
python ladder/ladder.py twin > twin.st      FB_PanelLogicST plus FB_LadderTest, which compares both on the PLC
"""
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

SOURCE = Path(__file__).with_name("panel.rungs")
LOCKS = Path(__file__).with_name("interlock.rungs")
TESTS = {"FB_PanelLogic": "FB_LadderTest", "FB_Interlocks": "FB_InterlockTest"}   # the block that compares on the PLC


def parse(text):
    block, names, rungs, title = None, {"in": [], "out": [], "var": [], "delay": []}, [], None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        word, _, rest = line.partition(" ")
        if word == "block":
            block = rest.strip()
        elif word in names and title is None:
            name, _, note = rest.strip().partition(" ")
            names[word].append((name, note.strip()))
        elif word == "rung":
            title = rest.strip()
        else:
            logic, coil = (p.strip() for p in line.split("->"))
            rungs.append((title, expression(logic), coil))
    known = {n for group in names.values() for n, _ in group}
    used = {leaf[1] for _, tree, _ in rungs for leaf in leaves(tree)} | {c for _, _, c in rungs}
    if used - known:
        raise SystemExit(f"not declared: {sorted(used - known)}")
    coils = [c for _, _, c in rungs]
    if len(set(coils)) != len(coils):
        raise SystemExit("a coil is written by more than one rung")
    inputs = {n for n, _ in names["in"]}
    if inputs & set(coils):
        raise SystemExit("a rung writes an input")
    unused = known - used
    if unused:
        raise SystemExit(f"declared but not used: {sorted(unused)}")
    return block, names, rungs


def expression(text):
    tokens = re.findall(r"\w+\(\d+\.?\d*\)|\w+|[&|!()]", text)

    def either():
        parts = [series()]
        while tokens and tokens[0] == "|":
            tokens.pop(0)
            parts.append(series())
        return ("or", parts) if len(parts) > 1 else parts[0]

    def series():
        parts = [single()]
        while tokens and tokens[0] == "&":
            tokens.pop(0)
            parts.append(single())
        return ("and", parts) if len(parts) > 1 else parts[0]

    def single():
        token = tokens.pop(0)
        if token == "(":
            tree = either()
            if tokens.pop(0) != ")":
                raise SystemExit(f"missing ) in {text}")
            return tree
        if token == "!":
            return ("contact", tokens.pop(0), True)
        timer = re.fullmatch(r"(\w+)\((.+)\)", token)
        return ("delay", timer.group(1), float(timer.group(2))) if timer else ("contact", token, False)

    tree = either()
    if tokens:
        raise SystemExit(f"cannot read {text}")
    return tree


def leaves(tree):
    return [x for part in tree[1] for x in leaves(part)] if tree[0] in ("and", "or") else [tree]


def declaration(block, names):
    def section(kind, group, type_="BOOL"):
        lines = "".join(f"    {n} : {type_};   (* {note} *)\n" for n, note in names[group])
        return f"{kind}\n{lines}END_VAR\n" if lines else ""
    return (f"FUNCTION_BLOCK {block}\n" + section("VAR_INPUT", "in") + section("VAR_OUTPUT", "out")
            + section("VAR", "var") + section("VAR", "delay", "FB_Delay"))


def to_st(block, names, rungs):
    def text(tree, outer=False):
        if tree[0] == "contact":
            return ("NOT " if tree[2] else "") + tree[1]
        joined = (" AND " if tree[0] == "and" else " OR ").join(text(p) for p in tree[1])
        return joined if outer else f"({joined})"
    out = [declaration(block, names)]
    for title, tree, coil in rungs:
        timers = [leaf for leaf in leaves(tree) if leaf[0] == "delay"]
        out.append(f"(* {title} *)")
        if timers:   # a timer is the last element of a series rung
            if len(timers) > 1 or tree[0] != "and" or tree[1][-1][0] != "delay":
                raise SystemExit(f"timer must end the rung: {title}")
            before = tree[1][:-1]
            before = before[0] if len(before) == 1 else ("and", before)
            out.append(f"{timers[0][1]}(xIn := {text(before, True)}, rTime := {timers[0][2]});")
            out.append(f"{coil} := {timers[0][1]}.xQ;")
        else:
            out.append(f"{coil} := {text(tree, True)};")
    return "\n".join(out) + "\nEND_FUNCTION_BLOCK\n"


def to_xml(block, names, rungs):
    pos = '<position x="0" y="0" />'
    x = 'xmlns="http://www.w3.org/1999/xhtml"'
    data = "http://www.3s-software.com/plcopenxml/"
    body = [f'<leftPowerRail localId="0">{pos}<connectionPointOut formalParameter="none" /></leftPowerRail>']
    for number, (title, tree, coil) in enumerate(rungs, 1):
        ids = iter(range(number * 10_000_000_000, (number + 1) * 10_000_000_000))

        def join(sources):
            return "".join(f'<connection refLocalId="{i}"{p} />' for i, p in sources)

        def draw(part, sources):
            """Draws one part fed by sources and returns what the next part connects to."""
            if part[0] == "and":
                for p in part[1]:
                    sources = draw(p, sources)
                return sources
            if part[0] == "or":
                return [s for p in part[1] for s in draw(p, sources)]
            me = next(ids)
            if part[0] == "contact":
                body.append(f'<contact localId="{me}" negated="{str(part[2]).lower()}" storage="none" edge="none">{pos}'
                            f'<connectionPointIn>{join(sources)}</connectionPointIn><connectionPointOut />'
                            f'<variable>{part[1]}</variable></contact>')
                return [(me, "")]
            time = me
            me = next(ids)
            body.append(f'<inVariable localId="{time}">{pos}<connectionPointOut /><expression>{part[2]}</expression>'
                        '</inVariable>')
            body.append(f'<block localId="{me}" typeName="FB_Delay" instanceName="{part[1]}">{pos}<inputVariables>'
                        f'<variable formalParameter="xIn"><connectionPointIn>{join(sources)}</connectionPointIn></variable>'
                        f'<variable formalParameter="rTime"><connectionPointIn><connection refLocalId="{time}" />'
                        '</connectionPointIn></variable></inputVariables><inOutVariables /><outputVariables>'
                        '<variable formalParameter="xQ"><connectionPointOut /></variable></outputVariables>'
                        f'<addData><data name="{data}fbdcalltype" handleUnknown="implementation">'
                        '<CallType xmlns="">functionblock</CallType></data></addData></block>')
            return [(me, ' formalParameter="xQ"')]

        body.append(f'<comment localId="{next(ids)}" height="0" width="0">{pos}<content><xhtml {x}>{escape(title)}'
                    '</xhtml></content></comment>')
        body.append(f'<vendorElement localId="{next(ids)}">{pos}<alternativeText><xhtml {x} /></alternativeText>'
                    f'<addData><data name="{data}fbdelementtype" handleUnknown="implementation">'
                    '<ElementType xmlns="">networktitle</ElementType></data></addData></vendorElement>')
        ends = draw(tree, [(0, "")])
        body.append(f'<coil localId="{next(ids)}" negated="false" storage="none">{pos}<connectionPointIn>{join(ends)}'
                    f'</connectionPointIn><connectionPointOut /><variable>{coil}</variable></coil>')
    body.append(f'<rightPowerRail localId="2147483646">{pos}<connectionPointIn /></rightPowerRail>')

    def variables(tag, group, type_="<BOOL />"):
        rows = "".join(f'<variable name="{n}"><type>{type_}</type><documentation><xhtml {x}>{escape(note)}</xhtml>'
                       '</documentation></variable>' for n, note in names[group])
        return f"<{tag}>{rows}</{tag}>" if rows else ""
    local = (variables("localVars", "var") + variables("localVars", "delay", '<derived name="FB_Delay" />'))
    return ('<?xml version="1.0" encoding="utf-8"?>\n<project xmlns="http://www.plcopen.org/xml/tc6_0200">'
            '<fileHeader companyName="faultcell" productName="ladder.py" productVersion="1" '
            'creationDateTime="2026-12-24T00:00:00" /><contentHeader name="faultcell"><coordinateInfo>'
            '<fbd><scaling x="1" y="1" /></fbd><ld><scaling x="1" y="1" /></ld><sfc><scaling x="1" y="1" /></sfc>'
            '</coordinateInfo></contentHeader><types><dataTypes /><pous>'
            f'<pou name="{block}" pouType="functionBlock"><interface>{variables("inputVars", "in")}'
            f'{variables("outputVars", "out")}{local}</interface><body><LD>\n' + "\n".join(body) +
            '\n</LD></body></pou></pous></types><instances><configurations /></instances></project>\n')


def to_twin(block, names, rungs):
    """The text version under another name, and a block that feeds both the same inputs and counts differences."""
    ins, outs = [n for n, _ in names["in"]], [n for n, _ in names["out"]]
    call = ", ".join(f"{n} := aIn[{i}]" for i, n in enumerate(ins))
    differ = "\n   OR ".join(f"(fbLad.{n} <> {f'(fbTxt.{n} XOR xPlant)' if n == outs[-1] else f'fbTxt.{n}'})" for n in outs)
    seen = "\n".join(f"    IF fbLad.{n} THEN nOn{n} := nOn{n} + 1; END_IF" for n, _ in names["out"])
    counts = "\n".join(f"    nOn{n} : DINT;" for n, _ in names["out"])
    return to_st(block + "ST", names, rungs) + f"""
(* Feeds the ladder block and its text twin the same inputs, {2 ** len(ins)} combinations first, then random ones,
   and counts any difference. xPlant spoils one text output, to prove a difference is seen. *)
FUNCTION_BLOCK {TESTS[block]}
VAR_INPUT xRun, xPlant : BOOL; END_VAR
VAR_OUTPUT nSteps, nBad : DINT; END_VAR
VAR
    fbLad : {block};
    fbTxt : {block}ST;
    aIn : ARRAY[0..{len(ins) - 1}] OF BOOL;
    i, k : DINT;
    nBits : DWORD;
    nSeed : UDINT := 12345;
{counts}
END_VAR
IF NOT xRun THEN RETURN; END_IF
FOR k := 1 TO 200 DO
    IF nSteps < {2 ** len(ins)} THEN
        nBits := DINT_TO_DWORD(nSteps);
    ELSIF nSteps MOD 7 = 0 THEN   (* hold inputs for a while so the timer can finish *)
        nSeed := nSeed * UDINT#1103515245 + UDINT#12345;
        nBits := UDINT_TO_DWORD(nSeed / UDINT#65536);
        IF nSteps MOD 4096 < 2048 THEN nBits := nBits OR 16#10; END_IF   (* reset button held *)
    END_IF
    FOR i := 0 TO {len(ins) - 1} DO
        aIn[i] := (nBits AND SHL(DWORD#1, DINT_TO_INT(i))) <> 0;
    END_FOR
    fbLad({call});
    fbTxt({call});
    IF {differ} THEN
        nBad := nBad + 1;
    END_IF
{seen}
    nSteps := nSteps + 1;
END_FOR
END_FUNCTION_BLOCK
"""


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    source = Path(sys.argv[2]) if len(sys.argv) > 2 else SOURCE
    print({"xml": to_xml, "st": to_st, "twin": to_twin}[sys.argv[1]](*parse(source.read_text(encoding="utf-8"))), end="")
