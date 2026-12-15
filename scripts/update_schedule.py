"""롯데아이몰 라이브TV 편성표 크롤러.

편성표 페이지가 내부적으로 쓰는 공개 JSON(/main/scheduleLive.lotte?bdDate=YYYYMMDD)을
직접 읽는다. 브라우저(Playwright)가 필요 없고 표준 라이브러리만 쓴다.

수집 규칙 (예전 Playwright 버전과 동일):
  - 오늘(KST)부터 COLLECT_DAYS일치
  - 방송 1건당 [메인 상품] + ['함께 방송하는 상품'들]  ('함께 사면 좋은 상품'은 제외)
  - 날짜 탭 앞에 붙는 '전날 밤' 방송 제외 (sdate가 그 날짜인 방송만)
  - 02:00 ~ 04:59 시작 방송 제외
"""
import os
import re
import sys
import json
import time
import urllib.request
from datetime import datetime, timedelta, timezone


COLLECT_DAYS = 9  # 오늘 포함 수집할 일수 (오늘 ~ 8일 뒤)

LIVE_URL = "https://www.lotteimall.com/main/scheduleLive.lotte?bdDate={}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://www.lotteimall.com/main/viewMain.lotte",
    "Accept": "application/json, text/plain, */*",
}


# 한국 시간(KST) 기준 오늘 날짜 구하기
def get_kst_today():
    kst = timezone(timedelta(hours=9))
    return datetime.now(kst).strftime("%Y-%m-%d")

# 상품코드 정제 함수 (완벽한 숫자로 변환)
def clean_product_code(code_str):
    if not code_str:
        return "코드없음"
    # 숫자 이외의 모든 문자 제거
    cleaned = re.sub(r'[^0-9]', '', str(code_str))
    try:
        # 숫자로 변환하여 반환 (시트에서 ' 표시가 사라짐)
        return int(cleaned)
    except:
        return "코드없음"



def fetch_live(bd_date, retries=3):
    """하루치 라이브TV 편성 JSON의 방송 목록(prod)을 돌려준다."""
    url = LIVE_URL.format(bd_date)
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as res:
                data = json.loads(res.read().decode("utf-8"))
            if data.get("header", {}).get("resultCode") != "0000":
                raise RuntimeError(f"resultCode={data.get('header')}")
            return data["body"].get("prod") or []
        except Exception as e:
            last = e
            print(f"  {bd_date} 요청 실패 ({attempt}/{retries}): {e}")
            time.sleep(3 * attempt)
    raise RuntimeError(f"{bd_date} 수집 실패: {last}")


def clean_name(name):
    # 화면 텍스트(inner_text)처럼 연속 공백을 하나로 줄인다.
    return " ".join(str(name or "").split()) or "상품명 없음"


def scrape_lotte_schedule():
    all_results = []
    kst = timezone(timedelta(hours=9))
    today = datetime.now(kst).date()
    print(f"시스템 알림: 오늘 날짜({today}) 기준 {COLLECT_DAYS}일치 수집 시작 (02:00~04:59 제외)")

    for d_offset in range(COLLECT_DAYS):
        day = today + timedelta(days=d_offset)
        date_val = day.strftime("%Y-%m-%d")
        print(f"[{d_offset+1}/{COLLECT_DAYS}] {date_val} 수집 중...")
        if d_offset:
            time.sleep(1)  # 서버 부담 줄이기
        try:
            programs = fetch_live(day.strftime("%Y%m%d"))
        except Exception as e:
            print(f"{date_val} 오류: {e}")
            continue

        n_prev = n_early = n_rows = 0
        for p in programs:
            # 롯데는 날짜 탭 맨 앞에 '전날 밤' 방송을 함께 노출한다 → 방송 시작일로 걸러낸다.
            if p.get("sdate") != date_val:
                n_prev += 1
                continue
            time_only = p.get("stime") or "00:00"
            if not re.fullmatch(r"\d{2}:\d{2}", time_only):
                continue
            # 02:00 ~ 04:59 방송 제외
            if 2 <= int(time_only[:2]) <= 4:
                n_early += 1
                continue

            broadcast_datetime = f"{date_val} {time_only}"
            # [순서] 상품코드, 방송일시, 상품명
            all_results.append([clean_product_code(p.get("goodsNo")), broadcast_datetime,
                                clean_name(p.get("name"))])
            n_rows += 1
            # '함께 방송하는 상품' (relatedAdd = '함께 사면 좋은 상품'은 수집하지 않음)
            for r in p.get("related") or []:
                all_results.append([clean_product_code(r.get("goodsNo")), broadcast_datetime,
                                    clean_name(r.get("name"))])
                n_rows += 1
        print(f"  {n_rows}건 (전날 밤 방송 {n_prev}건, 02~04시 방송 {n_early}건 제외)")

    return all_results


def save_to_data_json(scraped_data):
    data_path = os.path.join(os.path.dirname(__file__), '..', 'frontend', 'public', 'data.json')
    try:
        with open(data_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except FileNotFoundError:
        print('data.json not found!')
        return

    # Keep only master items
    items = data.get('items', [])
    master_items = [i for i in items if i.get('isMaster') == True]
    
    # Format scraped data into schedule items
    new_schedules = []
    for row in scraped_data:
        code, dt_str, name = row
        date_key = dt_str.split(' ')[0] # YYYY-MM-DD
        new_schedules.append({
            'code': str(code),
            'image': '',
            'brand': '',
            'name': name,
            'category': '',
            'colors': '',
            'sizes': '',
            'date': dt_str,
            'dateKey': date_key,
            'location': '-',
            'isMaster': False
        })
    
    # Merge — 이번에 수집된 날짜만 교체하고, 수집되지 않은 오늘 이후 날짜는 기존 편성을 유지한다.
    # (예전에는 기존 편성을 통째로 지워서, 일부 날짜만 수집된 실행 한 번에 나머지 날짜가 전부 사라졌다.)
    today_str = get_kst_today()
    scraped_dates = {s['dateKey'] for s in new_schedules}
    kept_schedules = [
        i for i in items
        if not i.get('isMaster')
        and i.get('dateKey')
        and i['dateKey'] >= today_str
        and i['dateKey'] not in scraped_dates
    ]
    kept_dates = sorted({i['dateKey'] for i in kept_schedules})

    data['items'] = master_items + sorted(
        kept_schedules + new_schedules, key=lambda i: i.get('date') or ''
    )

    with open(data_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f'성공: 수집 {len(new_schedules)}건 ({len(scraped_dates)}일: {", ".join(sorted(scraped_dates))})')
    if kept_schedules:
        print(f'  미수집 날짜 기존 편성 유지 {len(kept_schedules)}건 ({", ".join(kept_dates)})')
    if len(scraped_dates) < 2:
        print(f'⚠️ 경고: {len(scraped_dates)}일치만 수집됨 (목표 {COLLECT_DAYS}일). 사이트 응답(scheduleLive.lotte)을 확인하세요.')
    return len(scraped_dates)

if __name__ == "__main__":
    try:
        scraped_data = scrape_lotte_schedule()
    except Exception as e:
        print(f'치명적 오류: {e}')
        sys.exit(1)
    if not scraped_data:
        # 0건이면 실패로 끝내서 Actions에 빨간불이 들어오게 한다 (조용히 멈추는 것 방지).
        # 실패한 실행은 중복 실행 체크에서 제외되므로 같은 시간대 :37 실행이 다시 시도한다.
        print('수집 데이터 없음.')
        sys.exit(1)
    collected_days = save_to_data_json(scraped_data)
    if not collected_days or collected_days < 2:
        # 당일치만 수집된 경우도 실패로 표시한다. 수집된 만큼은 이미 저장했고,
        # 워크플로의 커밋 단계는 이 실패와 무관하게 실행된다.
        sys.exit(1)
