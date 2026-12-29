#!/usr/bin/env python3
"""Put back the 13 `mapEvent` calls the 2024 sunset build deleted from Main.feu.

    python3 tools/feu/restore_bootstrap.py Main.feu Main.restored.feu

Why this exists. The package Ubisoft serves at `Packages/1.0.1/` is a sunset
build: `UplayContext.startup()` registers 13 event-to-command mappings where its
own teardown, `ReturnToGameCommand._unmapEvents`, destroys 24. The bootstrap
chain therefore stops after `RetrieveIconListCommand` dispatches
`ICON_LIST_RETRIEVED` with nothing listening, and the overlay sits on
`old_gen_redirect.png` -- the Ubisoft Club screen with the QR code -- forever.
`ConfigureCarouselCommand`, four links further down that chain, is the only code
that ever hides the splash.

The 13 mappings below are not guesses. The teardown was left untouched when the
setup was cut, so it still names every mapping that used to exist, with its event
class. See docs/mainfeu-map.md 6.1.

The one thing the teardown cannot give back is each mapping's one-shot boolean,
because `unmapEvent` takes three arguments where `mapEvent` takes four. They are
inferred from the 13 that survive: a mapping that fires once gets true, one that
must survive repeated firing gets false. Getting one wrong does not break the
file -- the mapping still installs, it just expires when it should not, or fails
to. A feature that works exactly once is the symptom.

The package the game downloads was rebuilt with `gearbig pack` (`cmd/tools/gearbig` in the tag `go-final`), which
recomputes the BigFile's absolute-offset index. `Main.pkg` declares the .feu's
length as well, so that number has to move with it.
"""
import struct
import sys

# ---------------------------------------------------------------------------
# Offsets into the unmodified 710244-byte Main.feu. Every one is asserted before
# anything is written, so this refuses to run against a different build rather
# than corrupting it.
# ---------------------------------------------------------------------------
ORIG_SIZE = 710244

OFF_FILELENGTH = 0x00000004  # SWF FileLength, u32. The container is a SWF whose
#                              signature reads UEF rather than FWS.
OFF_DOINIT_TAG = 0x000131E3  # DoInitAction (tag 59) wrapping UplayContext
OFF_DOINIT_LEN = 0x000131E5  # its long-form u32 length
OFF_FN_TAG = 0x000147D8      # DefineFunction2 for startup()
OFF_FN_CODESIZE = 0x000147E1  # its u16 codesize
OFF_GUARD_IF = 0x00013B36    # If, the "class already registered" guard
OFF_GUARD_OPERAND = 0x00013B39  # its s16 jump displacement
SPLICE = 0x00014D65          # after the last surviving mapEvent's Pop, before
#                              dispatchEvent(ContextEvent.STARTUP)

# ---------------------------------------------------------------------------
# Block 23's ConstantPool indices. The pool is not modified: strings it already
# holds are referenced by index, and the 25 it lacks are pushed as inline
# literals. That keeps the edit to a single region of the file.
# ---------------------------------------------------------------------------
C_uplay = 0x01
C_controller = 0x12
C_navigation = 0x47
C_bootstrap = 0x7B
C_getCommandMap = 0x7E
C_mapEvent = 0x7F
C_events = 0x80
C_BootstrapEvent = 0x81
C_application = 0x8D

POOLED = {
    "uplay": C_uplay,
    "controller": C_controller,
    "navigation": C_navigation,
    "bootstrap": C_bootstrap,
    "events": C_events,
    "BootstrapEvent": C_BootstrapEvent,
    "application": C_application,
}

GETVAR, GETMEM, CALLMETH, POP = b"\x1c", b"\x4e", b"\x52", b"\x17"

# Push int 4 (mapEvent's argument count), double 0 (__get__commandMap's),
# register 1 (this), then the accessor's name. Copied verbatim from the
# surviving calls -- the argument count is pushed before the accessor runs and
# survives underneath its result.
INVOKE_HDR = bytes([0x96, 0x12, 0x00,
                    0x07, 0x04, 0x00, 0x00, 0x00,
                    0x06, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
                    0x04, 0x01,
                    0x08, C_getCommandMap])


def pc(idx):
    """Push a ConstantPool entry by index."""
    return bytes([0x96, 0x02, 0x00, 0x08, idx])


def ps(s):
    """Push an inline literal string, for names the pool does not carry."""
    b = s.encode("ascii") + b"\0"
    return bytes([0x96]) + struct.pack("<H", len(b) + 1) + b"\x00" + b


def name(s):
    return pc(POOLED[s]) if s in POOLED else ps(s)


def mapevent(evclass, evconst, pkg, cmdclass, oneshot):
    """One complete mapEvent statement, in the shape the surviving 13 use.

    Arguments go on the stack last-to-first, because CallMethod pops argument
    one off the top. Each statement is stack-neutral: it opens with a Push and
    closes with a Pop, so they concatenate.
    """
    b = bytearray()
    b += bytes([0x96, 0x04, 0x00, 0x05, 1 if oneshot else 0, 0x08, C_uplay])
    b += GETVAR
    b += name("events") + GETMEM
    b += name(evclass) + GETMEM                       # arg 3, the event class
    b += name("uplay") + GETVAR
    b += name("controller") + GETMEM
    b += name(pkg) + GETMEM
    b += name(cmdclass) + GETMEM                      # arg 2, the command class
    b += name("uplay") + GETVAR
    b += name("events") + GETMEM
    b += name(evclass) + GETMEM
    b += name(evconst) + GETMEM                       # arg 1, the event type
    b += INVOKE_HDR + CALLMETH
    b += pc(C_mapEvent) + CALLMETH
    b += POP
    return bytes(b)


# Recovered verbatim from _unmapEvents. The first four are the bootstrap chain:
# ICON_LIST_RETRIEVED is the link that is missing, and ConfigureCarouselCommand
# at the end of it is what draws the carousel and hides the splash. BUY_REWARD
# is what lets a purchase happen at all.
MAPPINGS = [
    ("BootstrapEvent", "ICON_LIST_RETRIEVED", "bootstrap", "CallGlobalServiceCommand", True),
    ("BootstrapEvent", "GLOBAL_SERVICE_RETRIEVED", "bootstrap", "RetrieveHelpRootCommand", True),
    ("BootstrapEvent", "HELP_SERVICE_RETRIEVED", "bootstrap", "ConfigureViewsCommand", True),
    ("BootstrapEvent", "VIEWS_CONFIGURED", "bootstrap", "ConfigureCarouselCommand", True),
    ("UpdateEvent", "CHANGE_QUOTE", "navigation", "EditUserProfileCommand", False),
    ("UpdateEvent", "CHANGE_AVATAR", "navigation", "EditUserProfileCommand", False),
    ("UpdateEvent", "CHANGE_EMAIL_PASS", "navigation", "EditUserInfoCommand", False),
    ("UpdateEvent", "CHANGE_USER_INFO", "navigation", "EditUserInfoCommand", False),
    ("UpdateEvent", "CHANGE_OPTIN", "navigation", "EditUserInfoCommand", False),
    ("UpdateEvent", "UPDATE_PS3_REWARD_STATUS", "navigation", "UpdatePS3RewardCommand", False),
    ("UpdateEvent", "BUY_REWARD", "navigation", "BuyRewardCommand", False),
    ("UpdateEvent", "DOWNLOAD_REWARD", "navigation", "DownloadRewardCommand", False),
    ("TrackingEvent", "TRACKING_ACTION", "application", "TrackingCommand", False),
]


def restore(d):
    """Return the patched file, or raise if the input is not the build we read."""
    if len(d) != ORIG_SIZE:
        raise SystemExit(f"expected the {ORIG_SIZE}-byte sunset Main.feu, got {len(d)}")
    if d[:4] != b"UEF\x08":
        raise SystemExit("not a .feu container")

    u16 = lambda i: struct.unpack_from("<H", d, i)[0]
    u32 = lambda i: struct.unpack_from("<I", d, i)[0]
    s16 = lambda i: struct.unpack_from("<h", d, i)[0]

    # Refuse to touch anything unless every landmark is where it was read.
    if u32(OFF_FILELENGTH) != ORIG_SIZE:
        raise SystemExit("FileLength does not match the file size")
    if u16(OFF_DOINIT_TAG) >> 6 != 59:
        raise SystemExit("no DoInitAction tag at the expected offset")
    if d[OFF_FN_TAG] != 0x8E:
        raise SystemExit("no DefineFunction2 for startup() at the expected offset")
    if d[OFF_GUARD_IF] != 0x9D:
        raise SystemExit("no If guard at the expected offset")
    if d[SPLICE - 1] != 0x17:
        raise SystemExit("the byte before the splice point is not a Pop")
    if d[SPLICE:SPLICE + 5] != pc(C_uplay):
        raise SystemExit("the splice point is not the start of dispatchEvent")

    blob = b"".join(mapevent(*m) for m in MAPPINGS)
    n = len(blob)

    out = bytearray(d)
    # Widen the fields that measure a region containing the splice, before the
    # insert, while the offsets they sit at are still the ones read above.
    struct.pack_into("<H", out, OFF_FN_CODESIZE, u16(OFF_FN_CODESIZE) + n)
    struct.pack_into("<h", out, OFF_GUARD_OPERAND, s16(OFF_GUARD_OPERAND) + n)
    struct.pack_into("<I", out, OFF_DOINIT_LEN, u32(OFF_DOINIT_LEN) + n)
    struct.pack_into("<I", out, OFF_FILELENGTH, ORIG_SIZE + n)
    out[SPLICE:SPLICE] = blob

    # The ConstantPool is deliberately untouched; if it moved, the encoding
    # assumption above is wrong and every index in the new bytes is garbage.
    if out[0x131EB:0x131EF] != d[0x131EB:0x131EF]:
        raise SystemExit("the ConstantPool header changed; it must not")

    print(f"restored {len(MAPPINGS)} mappings, +{n} bytes  ({ORIG_SIZE} -> {len(out)})")
    print(f"  startup codesize   {u16(OFF_FN_CODESIZE)} -> {u16(OFF_FN_CODESIZE) + n}")
    print(f"  guard If operand   {s16(OFF_GUARD_OPERAND)} -> {s16(OFF_GUARD_OPERAND) + n}")
    print(f"  DoInitAction len   {u32(OFF_DOINIT_LEN)} -> {u32(OFF_DOINIT_LEN) + n}")
    print(f"  SWF FileLength     {ORIG_SIZE} -> {ORIG_SIZE + n}")
    return bytes(out)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__.strip().splitlines()[2].strip())
    with open(sys.argv[1], "rb") as f:
        src = f.read()
    with open(sys.argv[2], "wb") as f:
        f.write(restore(src))
