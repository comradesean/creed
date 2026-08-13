# `.feu` decompiler

`as2.py` turns a Ubisoft "Fire" `.feu` container into readable ActionScript.

`.feu` is not a SWF wrapper -- there is no `FWS`/`CWS`/`ZWS` signature anywhere in one.
It is Fire's own tag container, but the AVM1 (AS2) action streams are stored verbatim, each
beginning with a `ConstantPool` (0x88) action. This scans for those streams and disassembles
them, simulating the stack so the output reads as expressions rather than opcodes.

    python3 tools/feu/as2.py path/to/Main.feu > Main.feu.as

Extract the `.feu` first with `cmd/gearbig`, which handles the zlib-wrapped GEAR BigFile the
overlay's packages come in.

## What to distrust in the output

Control flow is **not** reconstructed. The output is linear with `goto +N // -> ADDR`
annotations, so a conditional reads as a jump and it is easy to take a branch the wrong way
round. Two claims in this project turned out to read the opposite of the naive text. Check
anything behavioural against the raw opcodes before believing it.

One opcode is Fire-specific: **`0x2D`**, a `CallFunction` where the pushed count is `nargs+1`
and the callee name sits *below* the count. It was worked out from five call sites whose
parameter lists are declared in the same function header, and it is the only non-standard
opcode in the files seen so far.

`getTime` (0x34) is zero-operand and the stack model mishandles it, so functions that
timestamp their output render imperfectly.

## History

The first version silently dropped the operand of `GoToLabel` (0x8C), rendering every frame
jump as an empty comment. `UplayLinkApp.feu` expresses its entire page structure as
`gotoAndPlay(<label>)`, so its page graph was invisible and hours went into searching a
decompilation that could not answer the question. 0x8C, 0x8B, 0x81, 0x9F, 0x07 and 0x06 are
handled now. When a file's structure seems absent rather than merely unclear, suspect the
disassembler before the file.
