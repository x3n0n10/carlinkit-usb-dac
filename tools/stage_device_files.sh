#!/bin/sh
# Copy the runtime files to the box's /data/vendor/usbdac (read by the init hook at every boot).
# usage: tools/stage_device_files.sh <adb-serial> LIBAUDIOFLINGER_PATCHED POLICY_XML USB_HAL
#   LIBAUDIOFLINGER_PATCHED: output of patches/patch_libaudioflinger.py
#   POLICY_XML: the box's /vendor/etc/audio_policy_configuration.xml with patches/audio_policy_configuration.diff applied
#   USB_HAL: usbhal/out/audio.usb.default.so
set -e
S=${1:?adb serial}; cd "$(dirname "$0")/.."
T=/data/local/tmp/usbdacstage
adb -s "$S" shell "mkdir -p $T"
adb -s "$S" push "$2" $T/libaudioflinger.so
adb -s "$S" push "$3" $T/apc.xml
adb -s "$S" push "$4" $T/audio.usb.default.so
adb -s "$S" push device/boot.sh device/ratefollow.sh $T/
adb -s "$S" shell "set -e; D=/data/vendor/usbdac; mkdir -p \$D; chmod 700 \$D; cd $T
  cp libaudioflinger.so apc.xml audio.usb.default.so boot.sh ratefollow.sh \$D/; cp apc.xml \$D/apc2.xml; cd \$D
  chmod 644 *.so *.xml; chmod 700 *.sh
  chcon u:object_r:vendor_configs_file:s0 apc.xml apc2.xml
  chcon u:object_r:system_lib_file:s0 libaudioflinger.so
  chcon u:object_r:vendor_file:s0 audio.usb.default.so
  rm -rf $T; ls -lZ \$D"
