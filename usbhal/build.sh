#!/bin/sh
# Build the patched 32-bit USB audio HAL (audio.usb.default.so) with the Android NDK.
# usage: NDK=/path/to/android-ndk usbhal/build.sh
#   needs: ./aosp (fetch_aosp.sh) and ./devlib with these libraries pulled from the box
#   (they are only linked against, not shipped):
#     adb pull /system/lib/libcutils.so /system/lib/libtinyalsa.so /system/lib/libaudioutils.so /system/lib/liblog.so devlib/
set -e
cd "$(dirname "$0")"
: "${NDK:?set NDK to the Android NDK directory (tested with r27c)}"
CC=$(echo "$NDK"/toolchains/llvm/prebuilt/*/bin/armv7a-linux-androideabi33-clang)
[ -x "$CC" ] || { echo "no armv7a clang in $NDK"; exit 1; }
for l in libcutils libtinyalsa libaudioutils liblog; do
  [ -f devlib/$l.so ] || { echo "missing devlib/$l.so (pull it from the box, see top of this file)"; exit 1; }
done
rm -rf work && mkdir -p work out
cp aosp/usbaudio/audio_hal.c work/
cp aosp/alsa_utils/*.c work/
cp -r aosp/alsa_utils/include work/include
patch -d work -p1 < usbaudio-rate-follow.patch
I=aosp/inc
"$CC" -shared -fPIC -O2 -Wall -Wno-unused-parameter -Wno-unused-function -Wno-unused-variable \
  -Iwork/include -I$I/libhardware -I$I/system_audio -I$I/audio_utils -I$I/cutils -I$I/libsystem \
  -I$I/liblog -I$I/tinyalsa \
  -o out/audio.usb.default.so work/audio_hal.c work/alsa_device_profile.c work/alsa_device_proxy.c \
  work/alsa_format.c work/alsa_logging.c \
  -Wl,-soname,audio.usb.default.so -Ldevlib -lcutils -ltinyalsa -laudioutils -llog -Wl,--no-undefined
echo "built usbhal/out/audio.usb.default.so"
