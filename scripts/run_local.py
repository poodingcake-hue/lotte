"""내 PC에서 편성표를 수집하고 GitHub에 자동으로 올린다.

GitHub 서버(데이터센터)에서는 롯데아이몰이 요청을 거절해서,
수집은 이 PC에서 하고 결과(frontend/public/data.json)만 GitHub에 올린다.
GitHub에 올라가면 기존 deploy 워크플로가 사이트를 다시 배포한다.

순서:
  1. GitHub 최신 내용 받기 (git pull --rebase)
  2. 편성표 수집 (scripts/update_schedule.py)
  3. data.json이 바뀌었으면 커밋 → GitHub에 푸시 (실패 시 3번까지 재시도)

사용법:
  편성표_업데이트.bat 더블클릭                 (바로 실행)
  python scripts/run_local.py --random-delay 50  (0~50분 중 랜덤하게 기다린 뒤 실행)

기록: logs/local_update.log
"""
import argparse
import os
import random
import subprocess
import sys
import time
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = "frontend/public/data.json"
LOG_DIR = os.path.join(ROOT, "logs")
LOG_FILE = os.path.join(LOG_DIR, "local_update.log")


def log(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    print(line, flush=True)
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(cmd, check=True):
    """명령을 실행하고 출력을 로그에 남긴다. (returncode, output)"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    out = (p.stdout + p.stderr).strip()
    for line in out.splitlines():
        log("    " + line)
    if check and p.returncode != 0:
        raise RuntimeError(f"실패 ({p.returncode}): {' '.join(cmd)}")
    return p.returncode, out


def push_with_retry():
    for i in range(1, 4):
        # 날씨 워크플로가 수시로 푸시하므로, 올리기 직전에 최신 내용을 다시 받는다.
        code, _ = run(["git", "pull", "--rebase", "--autostash", "origin", "main"], check=False)
        if code == 0:
            code, _ = run(["git", "push", "origin", "HEAD:main"], check=False)
            if code == 0:
                return True
        else:
            run(["git", "rebase", "--abort"], check=False)
        log(f"  푸시 실패 - {i}/3, 10초 후 재시도")
        time.sleep(10)
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--random-delay", type=int, default=0, metavar="분",
                    help="0~N분 중 랜덤하게 기다린 뒤 실행 (작업 스케줄러용)")
    args = ap.parse_args()

    log("=" * 50)
    if args.random_delay > 0:
        wait = random.randint(0, args.random_delay)
        log(f"랜덤 대기 {wait}분")
        time.sleep(wait * 60)

    log("1) GitHub 최신 내용 받기")
    run(["git", "pull", "--rebase", "--autostash", "origin", "main"])

    log("2) 편성표 수집")
    code, _ = run([sys.executable, "scripts/update_schedule.py"], check=False)
    if code != 0:
        log(f"  수집 스크립트가 실패로 끝남 (exit {code}) - 수집된 만큼은 올린다")

    log("3) 변경 사항 올리기")
    run(["git", "add", DATA])
    changed = subprocess.run(["git", "diff", "--staged", "--quiet"], cwd=ROOT).returncode != 0
    if changed:
        run(["git", "commit", "-m", "chore: auto update schedule to data.json (PC)"])
    else:
        log("  data.json 변경 없음")

    # 아직 GitHub에 안 올라간 커밋이 있으면 (이전 실행에서 푸시 실패한 것 포함) 올린다.
    run(["git", "fetch", "-q", "origin", "main"], check=False)
    _, ahead = run(["git", "rev-list", "--count", "origin/main..HEAD"], check=False)
    if ahead.strip().splitlines()[-1:] != ["0"]:
        if push_with_retry():
            log("완료: GitHub에 올렸습니다")
        else:
            log("오류: GitHub 푸시 실패 (다음 실행 때 다시 올립니다)")
            return 1
    else:
        log("완료: 올릴 것 없음")
    return 0 if code == 0 else code


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        log(f"오류: {e}")
        sys.exit(1)
