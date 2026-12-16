# USB DAC on the Carlinkit SC218 "AI Box"

Play **all** Android audio through any USB Audio Class DAC on the Carlinkit
SC218 Android box, **bit-perfect at the music's own sample rate**, while the box's normal output
(the car link and HDMI) keeps working whenever the DAC is unplugged.

Tested on firmware **SC218-T6.00.05** (Android 13, Qualcomm SDM660, kernel 4.19.157-perf,
`ro.build.date.utc=1767165559`, build 2025-12-31). Other firmware versions will need the offsets checked:
every patch script verifies hashes/patterns and refuses to guess.

> **This repo contains no Carlinkit firmware.** You build everything from *your own box's* images.
> You need: an unlocked bootloader (the SC218 ships "orange"), root `adb` over wireless debugging,
> a microSD card or USB stick, a Mac/Linux machine with Python 3, the Android NDK (r27c), and the
> public AOSP test key (`testkey.pk8` / `testkey.x509.pem` from `build/make/target/product/security`
> in AOSP), which this firmware trusts for updates.
> **Risk:** you are rewriting system partitions of a car device. Read "Ways back" first.

## What it does

| Area | Change | Where |
|---|---|---|
| Kernel | Remove the vendor allowlist that rejects unknown USB sound cards | boot image (`patches/make_boot.py`) |
| Kernel cmdline | `snd_usb_audio.index=8,9,10,11` so a DAC never takes sound card 0 | boot image (`tools/make_perm.py`) |
| Init hook | `on early-boot` runs `/data/vendor/usbdac/boot.sh`; defines service `vendor.usbdac_rate` | vendor image, in place of a licence comment (`tools/make_perm.py`) |
| AudioFlinger | Fix Carlinkit's NULL-client crash in the Track constructor | `/data/vendor/usbdac/libaudioflinger.so`, bind-mounted (`patches/patch_libaudioflinger.py`) |
| Audio policy | Route USB DAC outputs through AOSP's USB HAL instead of Qualcomm's offload | bind-mounted xml (`patches/audio_policy_configuration.diff`) |
| USB audio HAL | AOSP HAL + "open at the requested rate" (`vendor.usbdac.rate`) | bind-mounted (`usbhal/`) |
| Rate service | Reconnects the DAC at the playing app's sample rate; DAC priority at boot | `device/ratefollow.sh` |
| Volume | Disable Android's "safe headphone volume" cap (resets to ~25% every boot, no screen to confirm) | `device/boot.sh` |

Everything that changes behaviour at runtime lives in `/data/vendor/usbdac` and is bind-mounted at boot, so it can
be updated over adb without a new system update. Kill switch: `touch /data/vendor/usbdac/disable` and reboot.

## Why each part is needed (technical)

1. **Kernel refuses the DAC.** Carlinkit's `snd_card_register` only accepts cards named `sdm660-snd-card-mtp`,
   `Loopback` and `UAC1_Gadget`; anything else is logged (`[zyw-dbg]`) and dropped. `make_boot.py` NOPs the
   reject branch (one `cbnz` at a verified offset) and marks the kernel banner `usbdac@patched` (`/proc/version`).
2. **Qualcomm USB offload is silent.** Android sends USB audio to the primary HAL's "USB offload" (ADSP AFE port).
   On this box offload is only wired to the first USB controller (the car link); the DAC port is on the second
   controller (`c200000.hsusb`), where offload fails (`xhci_sec_event_ring_setup failed -22`). Fix: remove the USB
   device ports from the primary module in the policy, add them to the AOSP `usb` module, and set
   `vendor.audio.feature.usb_offload.enable=false`.
3. **audioserver crashes** (SIGSEGV in `DuplicatingThread::addOutputTrack`) once USB goes through the mixer:
   Carlinkit's "suding_audio changePackageName" code in `Track::Track` dereferences the client of tracks that
   AudioFlinger creates itself (no client). 20-byte patch: `cbz` past that code when the client is NULL.
4. **Bit-perfect rates.** Android 13 runs one fixed rate per mixer output, and changing the rate of an *open*
   output corrupts it (the mixer rebuilds buffers but tracks keep writing to the old one; Android 14 reworked this).
   So the HAL opens the DAC at `vendor.usbdac.rate` (and only advertises that rate), and `ratefollow.sh` sets that
   property and re-binds the DAC's USB root hub (a real unplug/replug for Android; `authorized=0/1` is *not* noticed)
   when the playing app's track rate differs. Cost: a 2-3 s switch when the rate changes, during which audio
   plays through the normal output. Only the app with a playing
   media session is followed, and a rate must be stable for 3 s (the volume slider's 44.1 kHz preview sound made it
   flap). Keep Android media volume at 100% and use the DAC's own volume. In Plexamp set
   *Sample rate matching = Strict*, otherwise it resamples to the device rate itself.
5. **Car link/HDMI silent after booting with the DAC plugged in.** A DAC present at boot became ALSA card 0 and pushed
   the SoC card to card 2; Carlinkit's forwarder (`sdAutoReverse`) expects the SoC on card 0. Fix: kernel cmdline
   `snd_usb_audio.index=8,9,10,11` (snd-usb-audio is built in, its sysfs params are read-only).
6. **DAC loses to line-out at boot.** Android prefers the most recently connected output; at boot the "line" device
   registers after the DAC. `ratefollow.sh` re-binds the DAC once after `sys.boot_completed`.
7. **Volume back to 25% after every boot.** Android's safe-volume state is re-activated at boot for USB headsets
   (`mSafeUsbMediaVolumeIndex`), normally with a confirmation dialog; the box has no screen. `boot.sh` sets
   `audio.safemedia.bypass=true` before system_server reads it.

### Startup hook without touching system files
`/system` and `/vendor` are dm-verity protected and the boot ramdisk is gone after first-stage init, so the hook
is written **in place** over the licence header of `/vendor/etc/init/ipacm.rc` inside the vendor image (same byte
length, the file's data block found by its exact content). `make_perm.py` then regenerates the vendor
dm-verity hash tree (sha1, avbtool layout; it first proves its code reproduces the original root digest) and
writes the new root digest (and the new boot image digest) into vbmeta. vbmeta is not re-signed: the unlocked
bootloader already accepts the modified boot image the same way. Vendor FEC data is left unchanged (it is only
used to repair blocks that fail verification). `exec` in init kills what a script leaves behind (vendor API >= 30),
so the rate service is a real (disabled, oneshot) init service started by `boot.sh`.

## Build and install (outline)
1. Copy your box's partitions (`boot_a`, `dtbo_a`, `vbmeta_a`, `vbmeta_system_a` with `dd`; the dynamic
   `system`, `system_ext`, `product`, `vendor` from `/dev/block/mapper/*_a` to a microSD/USB stick: Wi-Fi adb is too slow).
   Check hashes. Keep these as your backup.
2. Kernel: `patches/make_boot.py boot_a.img boot_patched.img`
3. Images: `tools/make_perm.py boot_patched.img vbmeta_a.img vendor_a.img ipacm.rc out/`
   (`ipacm.rc` = `adb pull /vendor/etc/init/ipacm.rc`).
4. Package: `tools/build_payload.py build/ testkey.pem <ro.build.date.utc> boot=out/boot.img dtbo=dtbo_a.img
   vbmeta=out/vbmeta.img vbmeta_system=vbmeta_system_a.img system=system_a.img system_ext=system_ext_a.img
   product=product_a.img vendor=out/vendor.img`, then `tools/verify_payload.py build/payload.bin testkey.x509.pem
   build/payload_properties.txt` (and round-trip it with `payload-dumper-go`: every image must be byte-identical).
   Firmware partitions (xbl, abl, modem, ...) are deliberately not included.
   Also build a **restore** package the same way from the untouched images.
5. Runtime files: patch the library (`patches/patch_libaudioflinger.py`), apply the policy diff, build the HAL
   (`usbhal/fetch_aosp.sh`, then `NDK=... usbhal/build.sh`), and
   `tools/stage_device_files.sh <adb-serial> ...`.
6. Install: push `payload.bin` to `/data/ota_package/`, dry check with
   `update_engine_client --verify --metadata=payload_metadata.bin`, then
   `update_engine_client --update --follow --payload=file:///data/ota_package/payload.bin --offset=0
   --size=<FILE_SIZE> --headers="$(cat payload_properties.txt)"`. On `kSuccess`, power-cycle the box
   (software reboots are unreliable on this box) and turn wireless debugging on again.
7. Check: `tools/check_install.sh <adb-serial>`, `cat /proc/asound/cards` (SoC = card 0, DAC = card 8),
   `logcat -s usbdac_boot usbdac_rate`.

## Using this with an AI assistant
A coding agent with shell and ADB access on a computer in the same network as the box (for example Claude Code)
can follow this guide step by step. It should still check that the firmware matches (or that every patch script's
pattern and hash checks pass), make and verify the backups first, and ask before installing anything.

What the person has to do by hand:
- Turn on *Wireless debugging* in Developer options and give the agent the box's IP:port. It turns off at every
  reboot, so turn it on again after each one.
- Provide a microSD card or USB stick (at least 8 GB) and move it between the box and the computer when asked
  (copying the system images over Wi-Fi is too slow).
- Power-cycle the box when asked (software reboots are unreliable on this box).
- Approve the install, and listen: the agent can see rates and routes, but not hear the sound.

A possible first prompt:
```
Follow README.md in this repo to make all audio on my Carlinkit box play through a USB DAC.
The box is reachable with adb at <ip>:<port> (Wireless debugging is on). First check the firmware
version and that the patch scripts recognise it, then back up everything and tell me before you
write anything to the box. Ask me one thing at a time when you need me to do something physical.
```

## Ways back
- **New slot doesn't boot:** the bootloader retries it and falls back to the previous slot by itself
  (standard Qualcomm A/B). A power cycle may be needed per try.
- **Runtime part misbehaves:** `touch /data/vendor/usbdac/disable` + reboot (stock audio, patched kernel stays),
  or delete `/data/vendor/usbdac`.
- **Everything back to stock:** install your restore package the same way. Keep it on the box's microSD.
- After a successful boot Virtual A/B merges the update and the previous slot's dynamic partitions are consumed,
  so from then on "back" means installing the restore package.

## Known limits
- One DAC at a time is followed (the first USB-Audio card).
- A rate change takes 2-3 s (reconnect); meanwhile audio plays through the normal output (car link/HDMI). Notifications during hi-res music are resampled to the music's rate.
- One test DAC sometimes enumerated as USB full-speed (max 96 kHz) instead of high-speed (192 kHz); cause unknown.

## Tested devices
- Box: Carlinkit SC218, firmware SC218-T6.00.05.
- DACs: Nuvoton "AQUA" USB headphone amplifier (44.1/48/96 kHz, 16/24-bit; full test incl. rate following,
  car link/HDMI fallback, boot priority) and HiBy UC10 (tested with rate following; works).
- Apps: Plexamp (Sample rate matching = Strict) and Apple Music (Lossless).
Nothing in the code is specific to these DACs: any USB Audio Class device the kernel's snd-usb-audio driver
accepts is handled the same way (the first USB-Audio sound card is followed).

## Layout
```
patches/  make_boot.py, patch_libaudioflinger.py, audio_policy_configuration.diff
usbhal/   usbaudio-rate-follow.patch (against AOSP android13-release), fetch_aosp.sh, build.sh
device/   boot.sh, ratefollow.sh (go to /data/vendor/usbdac)
tools/    make_perm.py, build_payload.py, verify_payload.py, stage_device_files.sh, check_install.sh
```

## License
Apache License 2.0 (see LICENSE and NOTICE).
