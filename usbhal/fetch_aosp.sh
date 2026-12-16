#!/bin/sh
# Download the AOSP android13-release sources the USB audio HAL needs (Apache-2.0), into ./aosp.
# Only the needed directories are fetched (gitiles tarballs), a few MB in total.
set -e
cd "$(dirname "$0")"
BR=refs/heads/android13-release
G=https://android.googlesource.com
get() {  # repo path dest
  mkdir -p "aosp/$3"
  curl -fsSL "$G/$1/+archive/$BR/$2.tar.gz" | tar -xzf - -C "aosp/$3"
}
get platform/hardware/libhardware modules/usbaudio usbaudio
get platform/hardware/libhardware include              inc/libhardware
get platform/system/media        alsa_utils            alsa_utils
get platform/system/media        audio/include         inc/system_audio
get platform/system/media        audio_utils/include   inc/audio_utils
get platform/system/core         libcutils/include     inc/cutils
get platform/system/core         libsystem/include     inc/libsystem
get platform/system/logging      liblog/include        inc/liblog
get platform/external/tinyalsa   include               inc/tinyalsa
echo "AOSP sources in $(pwd)/aosp"
