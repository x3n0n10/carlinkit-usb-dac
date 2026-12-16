#!/bin/zsh
# Read-only checks after installing the patched kernel. usage: tools/check_uc10.sh <box-ip>:PORT
S=${1:?adb serial, e.g. <box-ip>:12345}
a(){ adb -s $S shell "$@"; }
echo "== slot / kernel";            a 'getprop ro.boot.slot_suffix; cat /proc/version'
echo "== marker present?";          a 'grep -q UC10-USB@patch /proc/version && echo PATCHED KERNEL || echo stock kernel'
echo "== UC10 on USB";              a 'for d in /sys/bus/usb/devices/*; do [ -e $d/idVendor ] && echo "$(cat $d/idVendor):$(cat $d/idProduct) $(cat $d/product 2>/dev/null)"; done'
echo "== kernel USB-audio messages"; a 'dmesg | grep -iE "zyw-dbg|snd-usb-audio|HiBy|unsupported format" | tail -8'
echo "== ALSA cards";               a 'cat /proc/asound/cards'
echo "== Android audio devices";    a 'dumpsys audio | grep -iE "usb|Connected devices" | head -15'
echo "== audio policy outputs";     a 'dumpsys media.audio_policy | grep -iE -A1 "USB Device Out|USB Headset Out" | grep -iE "connected|USB" | head -10'
echo "== active output threads";    a 'dumpsys media.audio_flinger | grep -E "Output thread|Sample rate|HAL format|Output devices" | head -24'
