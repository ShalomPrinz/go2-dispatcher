#!/bin/bash
# Concatenates clips/ in ORDER, adds titles and fades, writes go2_demo.mp4 at the repo root.
set -euo pipefail
D=$(cd "$(dirname "$0")" && pwd); C=$D/clips; OUTF=${OUTF:-$D/../../go2_demo.mp4}
ORDER="c1 c1b c2 c3 c4 c5 c7"
: > $C/list.txt; for n in $ORDER; do echo "file '$C/$n.mp4'" >> $C/list.txt; done
TOT=$(for n in $ORDER; do ffprobe -v error -show_entries format=duration -of csv=p=0 $C/$n.mp4; done | python3 -c 'import sys;print(sum(float(l) for l in sys.stdin))')
read E E2 FO < <(python3 -c "t=$TOT;print(round(t-3.4,2),round(t-3.15,2),round(t-0.7,2))")
B=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf; L=/usr/share/fonts/truetype/dejavu/DejaVuSans-ExtraLight.ttf
al(){ echo "alpha='if(lt(t,$1),0,if(lt(t,$1+0.4),(t-$1)/0.4,if(lt(t,$2-0.4),1,if(lt(t,$2),($2-t)/0.4,0))))'"; }
SH="shadowcolor=black@0.6:shadowx=3:shadowy=3"
ffmpeg -v error -y -f concat -safe 0 -i $C/list.txt -vf "\
eq=eval=frame:brightness='-0.22*clip((t-$E)/0.6,0,1)':saturation='1-0.4*clip((t-$E)/0.6,0,1)',\
drawtext=fontfile=$B:text='UNITREE GO2':fontsize=78:fontcolor=white:x=110:y=h-250:$(al 0.4 2.8):$SH,\
drawtext=fontfile=$L:text='LLM skill dispatcher · live demo':fontsize=40:fontcolor=white:x=114:y=h-155:$(al 0.6 2.8):$SH,\
drawtext=fontfile=$B:text='Go2 LLM Dispatcher':fontsize=86:fontcolor=white:x=(w-tw)/2:y=h-300:$(al $E 99):$SH,\
drawtext=fontfile=$L:text='natural language → validated skill plan → robot':fontsize=40:fontcolor=white:x=(w-tw)/2:y=h-190:$(al $E2 99):$SH,\
fade=t=in:st=0:d=0.5,fade=t=out:st=$FO:d=0.7" \
-c:v libx264 -crf 18 -preset slow -pix_fmt yuv420p -color_primaries bt709 -color_trc bt709 -colorspace bt709 -movflags +faststart "$OUTF" && echo "total $TOT s -> $OUTF"
