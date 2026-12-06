#!/usr/bin/env bash
# probe.sh NAME [NAME2 ...]: two fresh starts per config configs/W228-M2-det-NAME.json (NAME=M2 -> W228-M2.json),
# det mode (levels 8,16 x1, texts kept), labels NAME-a / NAME-b
L=/media/raid0/StrataQ38FN/linux; D=$L/results/w228-20261205/det; T=${TREE:-/media/raid0/StrataQ38FN/Strata-228m2}
arms=()
for n in "$@"; do
  c=$L/configs/W228-M2-det-$n.json; [ "$n" = M2 ] && c=$L/configs/W228-M2.json
  arms+=("$n-a:$c:$T" "$n-b:$c:$T")
done
cd $L && W228_STEPS=det W228_DET2=${W228_DET2:-1} exec ./window-228.sh --out $D "${arms[@]}"
