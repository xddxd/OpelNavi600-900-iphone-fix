# How it works

## Background

The radio talks to iPhones with Apple's old accessory protocol (iAP1) over USB. Before the iPhone hands over control, the radio has to log in:

1. The radio identifies itself.
2. The iPhone asks for the radio's certificate. The radio reads it from its Apple chip and sends it in five parts.
3. The iPhone sends a challenge, the chip signs it, and the radio returns the signature.
4. The iPhone confirms, and the radio can use it.

Newer iPhones still support this. The login failed because of a race in the radio's own driver.

## The bug

The driver, part of `ProcHMI`, has two tasks:

- The **reader** receives packets. When the iPhone asks for something, it stores *what* in a variable and sets a wake-up signal.
- The **worker** waits for that signal, looks at the variable and runs the matching step.

After finishing a step, the worker also checks the variable directly, in case the next request has already arrived. That saves a round trip,
but neither the variable nor the signal is cleared:

```
reader                              worker
                                    busy identifying the radio
stores "wants certificate"
sets the wake-up signal
                                    step finished, checks the variable
                                    -> sends the certificate         (correct)
                                    waits for a signal: still set
                                    variable: still "wants certificate"
                                    -> sends the certificate AGAIN   (wrong)
```

The iPhone doesn't expect a second certificate, so it restarts the login and asks for the certificate once more. The worker doesn't notice. It is
blocked for up to 60 seconds, waiting for an acknowledgement of the unwanted copy. The iPhone gives up after about 30 seconds.

It only happens if the next request arrives before the worker has finished the current step. Newer iPhones answer within a few milliseconds,
so it happened every time. Slower devices presumably never triggered it.

## The fix

| # | Change | Purpose |
|---|---|---|
| 1 | The identify, sign and finish steps clear the request when they start | A leftover signal can't repeat them |
| 2 | The certificate step clears the request just before it sends the first part | **This is what makes the iPhone connect** |
| 3 | The 60-second wait is split into 250 ms slices. If the iPhone asks for something new, the worker stops waiting and serves it | Recovery if a login restarts for another reason |
| 4 | Once the first part is acknowledged, the radio counts as identified | A late "who are you?" gets a normal answer instead of restarting the login |
| 5 | After a restart, replies to the abandoned attempt are ignored | A late reply can't be mistaken for a new one |

In the logged connections, only change 2 was needed. The others are safety nets.

The new code sits in unused zero bytes after the program's code section, at `0x9A87A0`. Five places jump to it:

| Address | Step |
|---|---|
| `0x98CE0C` | identify |
| `0x98CE64` | sign the challenge |
| `0x98CCE4` | login finished |
| `0x98CF5C` | about to send the certificate |
| `0x98D200` | wait for the acknowledgement of one part |

The program header is extended so that the loader also loads the gap.

## Evidence

**In the car**, logged by a test build with the same fix (times from plugging in, shortened):

```
0.45 s  iPhone -> who are you?
0.48 s  radio  -> identification
0.52 s  iPhone -> send your certificate
1.15 s  radio  -> certificate, part 1 of 5
1.38 s  iPhone -> certificate accepted
1.43 s            worker wakes up: nothing new     <- the leftover signal; the original sent the certificate again here
1.49 s  iPhone -> challenge
1.94 s  radio  -> signature
1.96 s  iPhone -> login accepted
1.99 s            iPod attached
```

All five logged connections look like this. Twenty logged attempts without the fix all stalled in the certificate step.

**In a simulator** that runs the driver's real machine code against a simulated iPhone:

- The original fails like the car does as soon as the worker is 1 ms late.
- The fixed program connected in all 6,000 randomised runs, which included other message orders, lost replies and unplugging at random moments.
- The radio's own loader code unpacks the file made by this tool to exactly the intended program.

The simulator isn't part of this repository.

## File formats

- `*.out`: 36-byte header (`XOZL`; output size, packed size and CRC32 at `0x18`), LZO1X data, a trailer, then the CRC32 of everything before it.
- The program is a 32-bit little-endian ELF for a MIPS IV processor with 64-bit registers. Disassemble it with `llvm-objdump -d --mcpu=mips4`;
  in plain MIPS32 mode many instructions don't decode.
- The disc holds `ProcHMI.out` twice, in `dnl/bin/system/adit/g__eeu10` (Navi 600) and `g_mpeu10` (Navi 900). Both copies are identical.
