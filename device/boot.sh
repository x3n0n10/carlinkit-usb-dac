#!/system/bin/sh
# USB DAC permanent setup. Run by init at early-boot (hook in /vendor/etc/init/ipacm.rc), before the
# audio HAL and audioserver start. Must not block: init waits for it.
# Kill switch: touch /data/vendor/usbdac/disable (then reboot) -> stock audio.
D=/data/vendor/usbdac
[ -e $D/disable ] && exit 0
log -t usbdac_boot "binding USB DAC audio files"
mount -o bind $D/libaudioflinger.so /system/lib64/libaudioflinger.so
mount -o bind $D/apc.xml /vendor/etc/audio_policy_configuration.xml
mount -o bind $D/apc2.xml /vendor/etc/audio/audio_policy_configuration.xml
mount -o bind $D/audio.usb.default.so /vendor/lib/hw/audio.usb.default.so
setprop vendor.audio.feature.usb_offload.enable false
setprop vendor.usbdac.rate 0
# Android caps USB headset volume to a "safe" ~25% at every boot (no screen to confirm on): off
setprop audio.safemedia.bypass true
setprop ctl.start vendor.usbdac_rate   # service defined next to the hook
exit 0
