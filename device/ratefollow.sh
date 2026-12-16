#!/system/bin/sh
# USB DAC rate follower: when music (usage 1) plays to the USB DAC at a rate other than the DAC's,
# ask the patched USB HAL for that rate (vendor.usbdac.rate) and reconnect the DAC, so Android
# re-opens the output at the music's rate. (Changing the rate of an open output is broken in
# Android 13's mixer: tracks keep writing to the freed buffer.)
# shortcut: polls dumpsys once a second; a native AudioPolicy hook would react instantly.
LASTF=/data/vendor/usbdac/ratefollow.last

usb_dac_bus() {  # root hub (usbN) the first USB-Audio ALSA card hangs off
  for n in $(grep -E "^ ?[0-9]+ \[.*USB-Audio" /proc/asound/cards | awk '{print $1}'); do
    b=$(readlink -f /sys/class/sound/card$n/device 2>/dev/null | grep -oE "/usb[0-9]+/" | tr -d /)
    [ -n "$b" ] && { echo $b; return; }
  done
}

playing() { dumpsys media_session | grep -q "state=PlaybackState {state=3"; }

# At boot a DAC that is already plugged in loses to the line output (Android prefers the most recently
# connected device), so once Android is up, reconnect it: the DAC becomes the newest device.
while [ "$(getprop sys.boot_completed)" != 1 ]; do sleep 2; done
rm -f $LASTF
sleep 5
BUS=$(usb_dac_bus)
if [ -n "$BUS" ]; then
  log -t usbdac_rate "boot: reconnect $BUS so the DAC gets priority"
  echo $BUS > /sys/bus/usb/drivers/usb/unbind; sleep 2; echo $BUS > /sys/bus/usb/drivers/usb/bind
fi

STABLE=""; COUNT=0
while true; do
  # pids of the apps whose media session is playing: their track decides the rate, so short sounds of
  # other apps (e.g. the volume slider's preview) don't make the DAC reconnect
  PIDS=" $(for pkg in $(dumpsys media_session | awk '/^ +package=/ {p=$1; sub("package=","",p)} /state=PlaybackState \{state=3,/ {print p}' | sort -u); do pidof $pkg; done | tr '\n' ' ') "
  set -- $(dumpsys media.audio_flinger 2>/dev/null | awk -v pids="$PIDS" '
    /^Output thread/          { rate=""; usb=0; next }
    /^  Sample rate:/         { rate=$3 }
    /^  Output devices:.*USB_(HEADSET|DEVICE)/ { usb=1 }
    usb && / yes / {
      for (i=1;i<=NF;i++) if ($i=="yes") { pid=$(i+1); sr=$(i+8); usg=$(i+10); break }
      if (usg==1 && sr ~ /^[0-9]+$/) {
        cur=rate
        if (index(pids, " " pid " ") && want=="") want=sr
        if (sr+0 > any+0) any=sr
      }
    }
    END { if (want=="") want=any; if (want!="") print cur, want }')
  CUR=$1; WANT=$2
  # debounce: act only when the same wanted rate is seen 3 polls in a row
  if [ "$CUR:$WANT" = "$STABLE" ]; then COUNT=$((COUNT+1)); else STABLE="$CUR:$WANT"; COUNT=1; fi
  [ $COUNT -lt 3 ] && { sleep 1; continue; }
  if [ -n "$WANT" ] && [ "$CUR" != "$WANT" ] && [ "$(cat $LASTF 2>/dev/null)" != "$CUR:$WANT" ]; then
    echo "$CUR:$WANT" > $LASTF   # don't retry the same failed switch every second
    BUS=$(usb_dac_bus)
    if [ -n "$BUS" ]; then
      WAS_PLAYING=0; playing && WAS_PLAYING=1
      setprop vendor.usbdac.rate "$WANT"
      log -t usbdac_rate "reconnect $BUS: $CUR -> $WANT (playing=$WAS_PLAYING)"
      # re-bind the DAC's root hub: Android sees a real unplug/replug ("authorized" alone it doesn't notice)
      # (the car link is on the other USB controller, a800000)
      echo $BUS > /sys/bus/usb/drivers/usb/unbind; sleep 2; echo $BUS > /sys/bus/usb/drivers/usb/bind
      if [ $WAS_PLAYING = 1 ]; then  # Android pauses music on "headset unplugged"
        for i in 1 2 3 4 5 6 7 8 9 10; do sleep 1; playing && break; cmd media_session dispatch play; done
      fi
    fi
  fi
  sleep 1
done
