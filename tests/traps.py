"""Counts the checks for overflow, bounds and null in the fastest loops. The compiler leaves hardly any there. If a change brings
them back, no pixel is different, but one missing `@overflow(wrap)` can cost a filter more than half of its speed, and one
missing `solid` a third.

Usage: traps.py PLUGIN
The plugin has to be built for ARM Macs with `--symbols`. Where there are too many checks, their lines in the source follow.
"""
import collections, re, subprocess, sys

# Where a function jumps to a failed check, by the name of the function and the line of the check, and how often that may be:
# a third to a half more than when this was written. The checks for null are in `ptr.blood`.
MOST = [
    (r".*", r"src/px\.blood", 42),
    (r".*", r"src/block\.blood", 250),
    (r"search\.Search\.(judge|look)\w*", r"src/search\.blood", 50),
    (r"block\.kernel", r"std/ffi/ptr\.blood", 270),
    (r"block\.quarter_kernel", r"std/ffi/ptr\.blood", 5),
    (r"mosaic\.(add|put)\w+", r"std/ffi/ptr\.blood", 1100),
    (r"supers\.(half|quarters)", r"std/ffi/ptr\.blood", 780),
    (r"blur\.smear", r"std/ffi/ptr\.blood", 25),
    (r"flow\.pick", r"std/ffi/ptr\.blood", 5),
    (r"flow\.fetch", r"src/", 5),
    (r"flow\.pick", r"src/", 36),
    (r"blur\.(smear|trace)", r"src/", 62),
    (r"mosaic\.finish", r"src/", 12),
    (r"mosaic\.(add|put)\w+", r"src/", 2900),
    (r"between\.(plain|median|blend)", r"src/", 10),
]


def place(code, record):
    """The line of the source that a check's record names."""
    at = record + int.from_bytes(code[record + 8:record + 12], "little", signed=True)
    return code[at:code.index(b"\0", at)].decode()


def jumps(path):
    """How often each function jumps to a failed check, by the function and the line of the check, and the names of all functions."""
    with open(path, "rb") as f: code = f.read()
    listing = subprocess.run(["objdump", "-d", "--no-show-raw-insn", path], capture_output=True, text=True, check=True).stdout
    found, names = collections.Counter(), set()
    for function in re.split(r"\n(?=[0-9a-f]+ <)", listing):
        name = re.search(r"_mvu\.([\w.]+?)(_[0-9a-f]{16,})?[$>]", function.split("\n", 1)[0])
        if not name: continue
        names.add(name[1])
        targets, checks, run, record = [], {}, [], 0
        for at, op, rest in re.findall(r"^ *([0-9a-f]+): +\t(\S+)\t?(.*)$", function, re.M):
            run.append(int(at, 16))
            if m := re.match(r"x0, (x0, #)?0x([0-9a-f]+)", rest):
                if op == "adrp": record = int(m[2], 16)
                if op == "add": record += int(m[2], 16)
            # A failed check is a call that does not return, and what prepares it.
            if "_blood_trap_" in rest: checks.update(dict.fromkeys(run, place(code, record)))
            elif not re.fullmatch(r"b|b\.\w+|br|brk|cbn?z|tbn?z|ret", op): continue
            elif m := re.search(r"0x([0-9a-f]+) <", rest): targets.append(int(m[1], 16))
            run = []
        for t in targets:
            if t in checks: found[name[1], checks[t]] += 1
    return found, names


if __name__ == "__main__":
    found, names = jumps(sys.argv[1])
    if not names: sys.exit("no functions found: was it built with --symbols?")
    bad = False
    for function, file, most in MOST:
        lines = collections.Counter()
        for (name, line), n in found.items():
            if re.fullmatch(function, name) and re.match(file, line): lines[line] += n
        gone = not any(re.fullmatch(function, name) for name in names)
        print(f"{function:40}{file:24}" + ("there is no such function any more" if gone else f"{lines.total():6} of {most}"))
        if lines.total() <= most and not gone: continue
        bad = True
        for line, n in lines.most_common(5): print(f"{n:14} at {line}")
    sys.exit(bad)
