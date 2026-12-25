"""Writes the ladder block of ladder/panel.rungs as an Add-On Instruction for Studio 5000 (L5X).

python rockwell/to_l5x.py            writes rockwell/FB_PanelLogic.L5X
Not imported into Studio 5000 yet: the file layout follows known exports, but only an import can prove it.
"""
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ladder"))
import ladder  # noqa: E402

OUT = HERE / "FB_PanelLogic.L5X"
REVISION = "33.00"      # older Studio 5000 versions refuse a newer file


def series(tree):
    """Neutral text of the contacts. A timer is handled by rung(), because it needs its own output leg."""
    if tree[0] == "contact":
        return f"{'XIO' if tree[2] else 'XIC'}({tree[1]})"
    if tree[0] == "and":
        return "".join(series(p) for p in tree[1])
    if tree[0] == "or":
        return "[" + ",".join(series(p) for p in tree[1]) + "]"
    raise SystemExit("a timer must be the last element of a rung")


def rung(tree, coil):
    if tree[0] == "and" and tree[1][-1][0] == "delay":
        timer = tree[1][-1][1]
        before = "".join(series(p) for p in tree[1][:-1])
        # The top leg runs first, so the done bit is up to date when the lower leg reads it
        return f"{before}[TON({timer},?,?),XIC({timer}.DN)OTE({coil})];"
    return f"{series(tree)}OTE({coil});"


def presets(rungs):
    return {leaf[1]: round(leaf[2] * 1000) for _, tree, _ in rungs for leaf in ladder.leaves(tree) if leaf[0] == "delay"}


def routines(names, rungs):
    """[(comment, text)] for the Logic routine and for EnableInFalse."""
    timers = presets(rungs)
    logic = [("Timer presets in ms. Written here because a changed default value does not reach existing instances",
              "".join(f"MOV({ms},{name}.PRE)" for name, ms in timers.items()) + ";")] if timers else []
    logic += [(title, rung(tree, coil)) for title, tree, coil in rungs]
    off = "".join(f"OTU({n})" for n, _ in names["out"] + names["var"]) + "".join(f"RES({n})" for n in timers)
    return logic, [("Not called: every permit and lamp goes off instead of keeping its last value", off + ";")]


def cdata(text):
    return f"<![CDATA[{text}]]>"


def to_l5x(block, names, rungs):
    timers = presets(rungs)
    logic, off = routines(names, rungs)

    def data(kind="DefaultData", value="0"):
        return (f'<{kind} Format="L5K">{cdata(value)}</{kind}>'
                f'<{kind} Format="Decorated"><DataValue DataType="BOOL" Radix="Decimal" Value="{value}"/></{kind}>')

    def parameter(name, note, usage):
        required, access = ("true", "Read/Write") if usage == "Input" else ("false", "Read Only")
        return (f'<Parameter Name="{name}" TagType="Base" DataType="BOOL" Usage="{usage}" Radix="Decimal" '
                f'Required="{required}" Visible="true" ExternalAccess="{access}">\n'
                f'<Description>{cdata(note)}</Description>\n{data()}\n</Parameter>')

    def system(name, usage):
        return (f'<Parameter Name="{name}" TagType="Base" DataType="BOOL" Usage="{usage}" Radix="Decimal" '
                f'Required="false" Visible="false" ExternalAccess="Read Only">\n<Description>'
                f'{cdata(f"Enable {usage} - System Defined Parameter")}</Description>\n</Parameter>')

    def local(name, note):
        return (f'<LocalTag Name="{name}" DataType="BOOL" Radix="Decimal" ExternalAccess="None">\n'
                f'<Description>{cdata(note)}</Description>\n{data()}\n</LocalTag>')

    def timer(name, note):
        members = "".join(f'<DataValueMember Name="{m}" DataType="{t}"{r} Value="{v}"/>' for m, t, r, v in (
            ("PRE", "DINT", ' Radix="Decimal"', timers[name]), ("ACC", "DINT", ' Radix="Decimal"', 0),
            ("EN", "BOOL", "", 0), ("TT", "BOOL", "", 0), ("DN", "BOOL", "", 0)))
        return (f'<LocalTag Name="{name}" DataType="TIMER" ExternalAccess="None">\n<Description>{cdata(note)}'
                f'</Description>\n<DefaultData Format="L5K">{cdata(f"[0,{timers[name]},0]")}</DefaultData>\n'
                f'<DefaultData Format="Decorated"><Structure DataType="TIMER">{members}</Structure></DefaultData>\n'
                '</LocalTag>')

    def routine(name, rows):
        body = "\n".join(f'<Rung Number="{i}" Type="N">\n<Comment>{cdata(c)}</Comment>\n<Text>{cdata(t)}</Text>\n</Rung>'
                         for i, (c, t) in enumerate(rows))
        return f'<Routine Name="{name}" Type="RLL">\n<RLLContent>\n{body}\n</RLLContent>\n</Routine>'

    parts = ([system("EnableIn", "Input"), system("EnableOut", "Output")]
             + [parameter(n, note, "Input") for n, note in names["in"]]
             + [parameter(n, note, "Output") for n, note in names["out"]])
    tags = [local(n, note) for n, note in names["var"]] + [timer(n, note) for n, note in names["delay"]]
    stamp = "2026-12-24T00:00:00.000Z"
    about = "Permits, reset lamp, horn and stack light. Call it on an unconditional rung. Generated from panel.rungs"
    return "\n".join([
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        f'<RSLogix5000Content SchemaRevision="1.0" SoftwareRevision="{REVISION}" TargetName={quoteattr(block)} '
        'TargetType="AddOnInstructionDefinition" TargetRevision="1.0" ContainsContext="true" '
        'ExportDate="Thu Dec 24 00:00:00 2026" ExportOptions="References NoRawData L5KData DecoratedData Context '
        'Dependencies ForceProtectedEncoding AllProjDocTrans">',
        '<Controller Use="Context" Name="faultcell">', '<AddOnInstructionDefinitions Use="Context">',
        f'<AddOnInstructionDefinition Use="Target" Name={quoteattr(block)} Revision="1.0" ExecutePrescan="false" '
        f'ExecutePostscan="false" ExecuteEnableInFalse="true" CreatedDate="{stamp}" CreatedBy="faultcell" '
        f'EditedDate="{stamp}" EditedBy="faultcell" SoftwareRevision="v{REVISION}">',
        f'<Description>{cdata(about)}</Description>',
        "<Parameters>", *parts, "</Parameters>", "<LocalTags>", *tags, "</LocalTags>", "<Routines>",
        routine("Logic", logic), routine("EnableInFalse", off), "</Routines>",
        "</AddOnInstructionDefinition>", "</AddOnInstructionDefinitions>", "</Controller>", "</RSLogix5000Content>", ""])


def build():
    return to_l5x(*ladder.parse(ladder.SOURCE.read_text(encoding="utf-8")))


if __name__ == "__main__":
    OUT.write_text(build(), encoding="utf-8", newline="\n")
    print(f"wrote {OUT.name}")
