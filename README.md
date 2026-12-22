# iPhone USB fix for Opel/Vauxhall Navi 600 and Navi 900

Newer iPhones charge on these radios but never connect. After about 30 seconds the iPhone says the accessory isn't supported.
This tool fixes that by patching **your own copy** of the factory update disc.

With the fix, an iPhone 15 Pro connects in about 2 seconds, and music, track titles, skipping and playlists all work over USB.

This repository contains only original code. It has no firmware, no disc images and no download links to them.

## Status

| | |
|---|---|
| Tested in a car | 2012 Insignia A OPC with Navi 900, iPhone 15 Pro, iOS 27.3, USB-A to USB-C cable: 5 of 5 connections (0 of 20 before) |
| Navi 600 | Uses an identical program file, but is untested |
| Other iPhones and iOS versions | Untested. Reports are welcome |

## Before you start

**You do this at your own risk.** A failed update can leave the radio unusable.

- Only for **European** Navi 600/900 units and firmware **GM10.8V208**. The disc installs that version, whatever version you have now.
- Opel used this same disc for the Astra J, Insignia A, Meriva B and Zafira Tourer (2012-2013), and the Cascada and Mokka (2013). This fix has
  only been tested in an Insignia.
- **Every update wipes** personal settings, the clock, favourites, stored destinations and the navigation calibration. Vehicle coding (such as
  the amplifier type) should survive, because the update scripts don't touch it, but check your speakers afterwards.
  Save your POIs and address book to a USB stick first. The radio's manual explains how.
- **Coming from an older version?** Opel says to use only the new 2014/15 map SD card after this update. An older card may stop working.
- Connect a **battery charger**. Opel's service bulletin for this disc warns that any interruption permanently damages the radio.
- Burn the unmodified factory image too, so you have a disc to go back to.
- Optional: the toolkit credited below can build a disc that backs up the radio's memory to USB. It wasn't used or tested for this fix.
- Don't combine this with other modifications of `ProcHMI`. The toolkit's iPod patch, for example, uses the same free space.

## You need

- Your own image of the factory update disc: 2014 V2.0, GM10.8V208, part number 13490275, with this SHA-256:
  `a65fabfe187de6da04fec36218754d475ab6d2da92a973cee34c43c94378615e`
- Python 3.8 or newer (Windows, macOS or Linux). Nothing else to install.
- A CD burner and blank CDs

## Use

```
python patch_iso.py FACTORY.iso PATCHED.iso
```

It takes a few seconds and stops if anything isn't exactly as expected. Everyone gets the same result:

`2bf4ca46bf998c8aca9b3404415ec89e41363e2d45f92176e1736195dc6b946b`

Then:

1. Burn `PATCHED.iso` **as a disc image**, at low speed and with verification.
2. Connect the charger, switch the ignition and radio on, remove any SD card or USB device. Insert the disc and confirm the update on the screen.
3. Leave it alone until it has finished. Opel gives 10-12 minutes, and the percentage may seem stuck at 15 or 20%. The radio will reboot twice. If it stays off, press the power button. Remove the disc only after the second reboot.
4. Put the map SD card back in. The radio may run another short update from it, so let that finish too.
5. Unlock the iPhone, plug it in and accept any prompt.

To go back, install the factory disc the same way.

## What it changes

One file on the disc, `ProcHMI.out`, gets 252 bytes of new code in an unused gap and small jumps to it in five places. All of them are in the
code that runs when an iPhone or iPod is plugged in. Nothing else on the disc is touched, and the tool checks that.

In short: the radio answered the iPhone's certificate request twice. The second, unwanted answer made the iPhone start its login again,
while the radio waited 60 seconds for a reply that never came. [How it works](docs/HOW_IT_WORKS.md) has the details.

## Reporting results

Please open an issue with your radio (600 or 900), car, iPhone model, iOS version, cable, and what happened. Failures are as useful as successes.
**Please don't upload disc images or files from the radio.** They're copyrighted, and error logs may contain data about your car.

## Credits

Thanks to [mbosschaart](https://github.com/mbosschaart) for the
[Opel NAVI 600/900 Toolkit](https://github.com/mbosschaart/OpelNAVI600-900Toolkit). This fix builds on three things from that work:

- **Proof that it can be done:** modified `ProcHMI` builds had already been flashed and booted.
- **The flashing method:** the complete factory disc with only `ProcHMI.out` replaced.
- **The place for the new code:** the free space at `0x9A87A0`.

If you want to explore these units further, start there. This fix is a separate project and contains no code from the toolkit, so please
report problems with it here, not there.

## Legal

MIT licence, no warranty. This is an independent project, not affiliated with or endorsed by Opel, Vauxhall, General Motors, Bosch or Apple.
All names belong to their owners and are used only to say what this works with. Please don't share patched disc images: they contain the
manufacturer's software.
