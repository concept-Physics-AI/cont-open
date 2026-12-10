#!/usr/bin/env bash
# 운영 데이터의 읽기 전용 백업과 쓰기 가능한 시험 복사본을 만든다. 운영 서비스·데이터·설정은 바꾸지 않는다(읽기만).
#   백업:       $BACKUPS/<ts>-<pid>-<난수>/data  (복사 → 원본과 대조 → 같아질 때까지 반복 → SHA-256 목록 저장 → 쓰기 제거 → 복원 확인)
#   시험 복사본: $STAGING/<같은 이름>/data      (백업에서 다시 복사, COMPAT_TEST_COPY 표식 추가, 쓰기 가능)
# 사용: sudo bash backup_prod_data.sh            (기본 경로는 아래 변수)
# 안전 검사: 원본·백업 폴더·시험 폴더를 각각 정규화(realpath)해 ① 서로 같은 경로 ② 한쪽이 다른 쪽 안 ③ 경로 중간의 심볼릭 링크를
#            따로따로 검사한다. 목적지는 고유 이름으로 새로 만들며 이미 있으면 거절한다(덮어쓰지 않는다).
set -euo pipefail
SRC_IN="${CONT_STATE_DATA:-/opt/cont-gateway/state/data}"
BACKUPS_IN="${CONT_BACKUPS:-/opt/cont-gateway/backups}"
STAGING_IN="${CONT_COMPAT_STAGING:-/opt/cont-gateway/staging-compat}"
die() { echo "$1" >&2; exit "${2:-2}"; }

[ -d "$SRC_IN" ] || die "원본 폴더가 없습니다: $SRC_IN"
SRC="$(realpath -e -- "$SRC_IN")"
norm() { realpath -m -- "$1"; }
has_link() {   # 경로(존재하는 부분)의 어느 구성요소든 심볼릭 링크면 참
  local p="$1"; while [ "$p" != "/" ] && [ -n "$p" ]; do [ -L "$p" ] && return 0; p="$(dirname -- "$p")"; done; return 1; }
inside() {     # inside A B : A가 B와 같거나 B 안이면 참
  case "$1/" in "$2"/*) return 0;; esac; return 1; }
check_dest() { # 이름 입력 정규화
  local label="$1" in="$2" n; n="$(norm "$in")"
  has_link "$in" && die "$label 경로에 심볼릭 링크가 있습니다: $in" 2
  inside "$n" "$SRC" && die "$label 위치가 원본과 같거나 원본 안입니다: $n" 2
  inside "$SRC" "$n" && die "원본이 $label 위치 안에 있습니다(백업이 원본을 덮을 수 있음): $n" 2
  echo "$n"
}
has_link "$SRC_IN" && echo "참고: 원본 경로가 심볼릭 링크입니다. 실제 경로 $SRC 를 기준으로 합니다." >&2
BACKUPS="$(check_dest 백업 "$BACKUPS_IN")"
STAGING="$(check_dest 시험 "$STAGING_IN")"
[ "$BACKUPS" != "$STAGING" ] || die "백업 폴더와 시험 폴더가 같습니다: $BACKUPS"
inside "$STAGING" "$BACKUPS" && die "시험 폴더가 백업 폴더 안에 있습니다(백업이 읽기 전용으로 바뀌면 시험이 막힙니다): $STAGING"
inside "$BACKUPS" "$STAGING" && die "백업 폴더가 시험 폴더 안에 있습니다: $BACKUPS"

mkdir -p -- "$BACKUPS" "$STAGING"
NAME="$(date +%Y%m%d-%H%M%S)-$$-$(od -An -N3 -tx1 /dev/urandom | tr -d ' \n')"
BK="$BACKUPS/$NAME"; TC="$STAGING/$NAME"
mkdir -- "$BK" || die "백업 위치가 이미 있어 덮어쓰지 않습니다: $BK" 2     # -p 없음: 이미 있으면 실패한다
mkdir -- "$TC" || die "시험 위치가 이미 있어 덮어쓰지 않습니다: $TC" 2
for d in "$BK" "$TC"; do has_link "$d" && die "만든 위치에 심볼릭 링크가 있습니다: $d" 2; inside "$(realpath -e -- "$d")" "$SRC" && die "만든 위치가 원본 안입니다: $d" 2; done

# 실행 중 서비스가 쓰는 파일(잠금·로그 끝부분)이 있으므로 일관 복사: 복사 후 원본과 대조하고, 다르면 다시 복사한다(최대 6회).
# 잠금 파일(*.lock)은 내용이 없는 표식이라 대조에서 제외한다.
manifest() { (cd "$1" && find . -type f ! -name '*.lock' -print0 | sort -z | xargs -0 -r sha256sum); }
ok=0
for i in 1 2 3 4 5 6; do
  rm -rf -- "$BK/data"; cp -a -- "$SRC" "$BK/data"        # 방금 만든 고유 위치 안의 data만 지운다
  manifest "$SRC" > "$BK/.src.sha"; manifest "$BK/data" > "$BK/.copy.sha"
  if cmp -s "$BK/.src.sha" "$BK/.copy.sha"; then ok=$i; break; fi
  sleep 2
done
[ "$ok" -gt 0 ] || die "6회 복사에도 원본과 달라 중단합니다(원본이 계속 바뀌는 중). 백업을 사용하지 마세요: $BK" 3
mv "$BK/.copy.sha" "$BK/MANIFEST.sha256"; rm -f "$BK/.src.sha"
{ echo "created=$(date -Is)"; echo "source=$SRC"; echo "attempts=$ok"; echo "files=$(wc -l < "$BK/MANIFEST.sha256")"; echo "bytes=$(du -sb "$BK/data" | cut -f1)"; } > "$BK/INFO.txt"
chmod -R a-w "$BK"
echo "백업 완료(읽기 전용): $BK  시도=$ok  파일=$(wc -l < "$BK/MANIFEST.sha256")"

# 복원 확인: 백업을 새 폴더로 복원해 목록과 파일 수가 같은지 본다(백업 파일 자체가 읽히고 목록과 맞는지의 독립 확인).
RS="$(mktemp -d -- "$STAGING/.restore-check.XXXXXX")"
cp -a -- "$BK/data/." "$RS/"
chmod -R u+w -- "$RS"                                  # 백업은 읽기 전용이라 복사본도 그렇다: 지울 수 있게 쓰기 권한을 준다(root가 아니면 지우기가 실패한다)
manifest "$RS" > "$RS.sha" 
cmp -s "$RS.sha" "$BK/MANIFEST.sha256" || { rm -rf -- "$RS" "$RS.sha"; die "백업을 복원해 보니 목록과 다릅니다. 이 백업을 쓰지 마세요: $BK" 4; }
rm -rf -- "$RS" "$RS.sha"
echo "복원 확인 통과: 백업을 새 폴더로 복원했을 때 파일 목록·해시가 같음"

# 시험 복사본: 백업에서 복사(운영 원본은 다시 읽지 않는다)
cp -a -- "$BK/data" "$TC/data"; chmod -R u+w "$TC/data"
touch "$TC/data/COMPAT_TEST_COPY"
echo "시험 복사본(쓰기 가능): $TC/data"
echo "백업 검증: (cd $BK/data && sha256sum -c ../MANIFEST.sha256 --quiet) && echo 일치"
echo "$BK" > "$BACKUPS/LATEST"
