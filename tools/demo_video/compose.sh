#!/bin/bash
# Side-by-side demo: Telegram panel (left 640x1080) + robot video (1280x720 at x=640,y=180) -> go2_demo_telegram.mp4.
# Robot side is rebuilt from clips/ without titles (same ORDER and timing as assemble.sh). Titles are drawn at full-frame
# scale in the dark bands (opening top, end bottom), so they stay sharp and never cover the robot or the chair box.
# Run from the repo root: bash tools/demo_video/compose.sh
set -euo pipefail
D=tools/demo_video; C=$D/clips; OUTF=${OUTF:-go2_demo_telegram.mp4}
ORDER="c1 c1b c2 c3 c4 c5 c7"
LIST=$(mktemp --suffix=.txt); trap 'rm -f "$LIST"' EXIT
for n in $ORDER; do echo "file '$PWD/$C/$n.mp4'" >> "$LIST"; done
TOT=$(for n in $ORDER; do ffprobe -v error -show_entries format=duration -of csv=p=0 $C/$n.mp4; done | python3 -c 'import sys;print(sum(float(l) for l in sys.stdin))')
HOLD=3.0   # s: last frame of both sides frozen (music keeps playing) before the fade-out
END=$(python3 -c "print(round($TOT+$HOLD,3))")
read -r E E2 FO < <(python3 -c "t=$TOT;print(round(t-3.4,2),round(t-3.15,2),round(t+$HOLD-1.0,2))")
AFO=$(python3 -c "print(round($END-1.5,3))")
B=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf; L=/usr/share/fonts/truetype/dejavu/DejaVuSans-ExtraLight.ttf
al(){ echo "alpha='if(lt(t,$1),0,if(lt(t,$1+0.4),(t-$1)/0.4,if(lt(t,$2-0.4),1,if(lt(t,$2),($2-t)/0.4,0))))'"; }
SH="shadowcolor=black@0.6:shadowx=2:shadowy=2"
BG=0x1c2733   # dark slate blue, a darker shade of the panel header (#517da2)
VX=640; VY=180; VW=1280; VH=720
ffmpeg -v error -y -f concat -safe 0 -i "$LIST" -i $D/telegram_panel.mp4 -i $D/music/music.mp3 -filter_complex "\
[0:v]setpts=N/(30*TB),tpad=stop_mode=clone:stop_duration=$HOLD,fade=t=in:st=0:d=0.5,scale=$VW:$VH:flags=lanczos,setsar=1,\
pad=1920:1080:$VX:$VY:color=$BG[r];\
[1:v]setpts=N/(30*TB),tpad=stop_mode=clone:stop_duration=$HOLD[p];[r][p]overlay=0:0:shortest=1,\
drawtext=fontfile=$B:text='UNITREE GO2':fontsize=64:fontcolor=white:x=$VX+64:y=34:$(al 0.4 2.8):$SH,\
drawtext=fontfile=$L:text='LLM skill dispatcher · live demo':fontsize=34:fontcolor=white:x=$VX+67:y=112:$(al 0.6 2.8):$SH,\
drawtext=fontfile=$B:text='Go2 LLM Dispatcher':fontsize=64:fontcolor=white:x=$VX+($VW-tw)/2:y=$VY+$VH+30:$(al $E 99):$SH,\
drawtext=fontfile=$L:text='natural language → validated skill plan → robot':fontsize=34:fontcolor=white:x=$VX+($VW-tw)/2:y=$VY+$VH+110:$(al $E2 99):$SH,\
fade=t=out:st=$FO:d=1.0,format=yuv420p[v];\
[2:a]atrim=0:$END,asetpts=PTS-STARTPTS,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo,afade=t=in:st=0:d=0.5,afade=t=out:st=$AFO:d=1.5[a]" \
-map "[v]" -map "[a]" -c:a aac -b:a 192k -ar 48000 -ac 2 -t $END -r 30 -c:v libx264 -crf 18 -preset slow -pix_fmt yuv420p -color_range tv \
-color_primaries bt709 -color_trc bt709 -colorspace bt709 -movflags +faststart "$OUTF"
echo "total $END s ($TOT + $HOLD hold) -> $OUTF"
