#!/usr/bin/env bash
# 운영 데이터의 읽기 전용 백업과 쓰기 가능한 시험 복사본을 만든다. 운영 서비스·데이터·설정은 바꾸지 않는다(읽기만).
#   백업:       $BACKUPS/<ts>/data  (복사 → 원본과 대조 → 같아질 때까지 반복 → SHA-256 목록 저장 → 쓰기 제거)
#   시험 복사본: $STAGING/<ts>/data  (백업에서 다시 복사, COMPAT_TEST_COPY 표식 추가, 쓰기 가능)
# 사용: sudo bash backup_prod_data.sh            (기본 경로는 아래 변수)
set -euo pipefail
SRC="${CONT_STATE_DATA:-/opt/cont-gateway/state/data}"
BACKUPS="${CONT_BACKUPS:-/opt/cont-gateway/backups}"
STAGING="${CONT_COMPAT_STAGING:-/opt/cont-gateway/staging-compat}"
TS="$(date +%Y%m%d-%H%M%S)"
BK="$BACKUPS/$TS"; TC="$STAGING/$TS"
[ -d "$SRC" ] || { echo "원본 폴더가 없습니다: $SRC" >&2; exit 2; }
case "$BK$TC" in "$SRC"*) echo "백업 위치가 원본 안입니다" >&2; exit 2;; esac
mkdir -p "$BK" "$TC"

# 실행 중 서비스가 쓰는 파일(잠금·로그 끝부분)이 있으므로 일관 복사: 복사 후 원본과 대조하고, 다르면 다시 복사한다(최대 6회).
# 잠금 파일(*.lock)은 내용이 없는 표식이라 대조에서 제외한다.
manifest() { (cd "$1" && find . -type f ! -name '*.lock' -print0 | sort -z | xargs -0 -r sha256sum); }
ok=0
for i in 1 2 3 4 5 6; do
  rm -rf "$BK/data"; cp -a "$SRC" "$BK/data"
  manifest "$SRC" > "$BK/.src.sha"; manifest "$BK/data" > "$BK/.copy.sha"
  if cmp -s "$BK/.src.sha" "$BK/.copy.sha"; then ok=$i; break; fi
  sleep 2
done
[ "$ok" -gt 0 ] || { echo "6회 복사에도 원본과 달라 중단합니다(원본이 계속 바뀌는 중). 백업을 사용하지 마세요: $BK" >&2; exit 3; }
mv "$BK/.copy.sha" "$BK/MANIFEST.sha256"; rm -f "$BK/.src.sha"
{ echo "created=$(date -Is)"; echo "source=$SRC"; echo "attempts=$ok"; echo "files=$(wc -l < "$BK/MANIFEST.sha256")"; echo "bytes=$(du -sb "$BK/data" | cut -f1)"; } > "$BK/INFO.txt"
chmod -R a-w "$BK"
echo "백업 완료(읽기 전용): $BK  시도=$ok  파일=$(wc -l < "$BK/MANIFEST.sha256")"

# 시험 복사본: 백업에서 복사(운영 원본은 다시 읽지 않는다)
cp -a "$BK/data" "$TC/data"; chmod -R u+w "$TC/data"
touch "$TC/data/COMPAT_TEST_COPY"
echo "시험 복사본(쓰기 가능): $TC/data"
echo "백업 검증: (cd $BK/data && sha256sum -c ../MANIFEST.sha256 --quiet) && echo 일치"
echo "$BK" > "$BACKUPS/LATEST"
