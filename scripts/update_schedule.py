import asyncio
import re
import sys
import os
import csv
import json
from datetime import datetime, timedelta, timezone
from playwright.async_api import async_playwright

# --- [1] 라이브러리 버전에 따른 호환성 처리 ---
try:
    from playwright_stealth import Stealth
    USE_NEW_STEALTH = True
except ImportError:
    try:
        from playwright_stealth import stealth_async
        USE_NEW_STEALTH = False
    except ImportError:
        USE_NEW_STEALTH = None


COLLECT_DAYS = 10  # 오늘부터 수집할 일수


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



async def scrape_lotte_schedule():
    all_results = []
    today_str = get_kst_today()
    print(f"시스템 알림: 오늘 날짜({today_str}) 기준 {COLLECT_DAYS}일치 수집 시작 (02:00~05:59 제외)")
    
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={'width': 1920, 'height': 1080},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        
        if USE_NEW_STEALTH is True:
            stealth = Stealth()
            await stealth.apply_stealth_async(context)
        
        page = await context.new_page()

        # 편성 API 확인용: 페이지가 호출하는 데이터 요청(XHR/fetch)을 로그로 남긴다.
        seen_api = set()

        async def log_api(res):
            try:
                req = res.request
                if req.resource_type not in ("xhr", "fetch") or "lotteimall" not in req.url:
                    return
                key = (req.method, req.url, req.post_data)
                if key in seen_api or len(seen_api) >= 80:
                    return
                seen_api.add(key)
                body = re.sub(r"\s+", " ", await res.text())
                print(f"[API] {res.status} {req.method} {req.url} post={(req.post_data or '')[:300]} "
                      f"type={res.headers.get('content-type', '')} len={len(body)} body={body[:400]}")
            except Exception as e:
                print(f"[API] 응답 읽기 실패: {res.url} {e}")

        page.on("response", log_api)
        
        if USE_NEW_STEALTH is False:
            await stealth_async(page)

        try:
            await page.goto("https://www.lotteimall.com/main/viewMain.lotte#/main/tvschedule.lotte", 
                            wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_selector("ul.time_list", timeout=30000)
        except Exception as e:
            print(f"로딩 실패: {e}")
            await browser.close()
            return []

        all_tabs = await page.query_selector_all("li.swiper-slide[data-date]")
        start_idx = 0
        for idx, tab in enumerate(all_tabs):
            if await tab.get_attribute("data-date") == today_str:
                start_idx = idx
                break

        for d_offset in range(COLLECT_DAYS):
            target_idx = start_idx + d_offset
            if target_idx >= len(all_tabs): break
            
            current_tabs = await page.query_selector_all("li.swiper-slide[data-date]")
            tab = current_tabs[target_idx]
            date_val = await tab.get_attribute("data-date")
            
            print(f"[{d_offset+1}/{COLLECT_DAYS}] {date_val} 수집 중...")
            
            try:
                await tab.evaluate("el => el.click()") 
                await asyncio.sleep(4) 
                await page.wait_for_selector("ul.time_list", timeout=20000)
                
                time_list = await page.query_selector_all("ul.time_list > li")

                # 1차 패스: 방송 시각만 먼저 읽어 둔다
                entries = []
                for li in time_list:
                    time_elem = await li.query_selector(".time")
                    if not time_elem: continue
                    time_text = await time_elem.inner_text()
                    times = re.findall(r'\d{2}:\d{2}', time_text)
                    entries.append((li, times[-1] if times else "00:00"))

                # 롯데는 날짜 탭 맨 앞에 '전날 밤' 방송을 함께 노출한다. (오늘 탭도 마찬가지)
                # 목록은 시간순이므로 시각이 처음으로 되감기는(=자정을 넘는) 지점을 찾아 그 앞을 잘라낸다.
                # 앞쪽 시간대만 보고 판단하면 사이트가 '현재시각 이후'만 노출할 때 오후 방송이 통째로 날아가므로
                # 되감김이 실제로 있을 때만, 그리고 앞 블록이 전부 오후/밤일 때만 전날 방송으로 간주한다.
                start_pos = 0
                for idx in range(1, len(entries)):
                    if entries[idx][1] >= entries[idx - 1][1]:
                        continue
                    if all(int(t.split(':')[0]) >= 12 for _, t in entries[:idx]):
                        start_pos = idx
                        print(f"  전날 밤 방송 {idx}건 제외 (~{entries[idx - 1][1]})")
                    break

                for li, time_only in entries[start_pos:]:
                    hour = int(time_only.split(':')[0])

                    # 02:00 ~ 05:59 방송 제외 로직
                    if 2 <= hour <= 4:
                        continue

                    broadcast_datetime = f"{date_val} {time_only}"
                    class_attr = await li.get_attribute("class")
                    p_match = re.search(r'time_(\d+)', class_attr)
                    if not p_match: continue
                    program_id = p_match.group(1)
                    
                    program_container = await page.query_selector(f".program_{program_id}")
                    if not program_container: continue
                        
                    main_name_elem = await program_container.query_selector("h3.name")
                    main_name = (await main_name_elem.inner_text()).strip() if main_name_elem else "상품명 없음"
                    
                    noti_btn = await program_container.query_selector("button.noti")
                    main_code = "코드없음"
                    if noti_btn:
                        bdct_class = await noti_btn.get_attribute("data-bdct-classnm")
                        if bdct_class:
                            code_m = re.search(r'(\d{8,})', bdct_class)
                            if code_m: 
                                main_code = clean_product_code(code_m.group(1))
                    
                    # [순서 변경] 상품코드, 방송일시, 상품명
                    all_results.append([main_code, broadcast_datetime, main_name])

                    # 관련 상품 처리
                    related_sections = await program_container.query_selector_all(".related")
                    for section in related_sections:
                        title_elem = await section.query_selector("h4.title")
                        if title_elem and "함께 방송하는 상품" in (await title_elem.inner_text()):
                            more_btn = await section.query_selector("button.more")
                            if more_btn and await more_btn.is_visible():
                                try:
                                    await more_btn.evaluate("el => el.click()")
                                    await asyncio.sleep(2)
                                    modal = await program_container.query_selector(".modal_wrap")
                                    if modal:
                                        items = await modal.query_selector_all(".modal_body .swiper_slide > div")
                                        for item in items:
                                            r_name_e = await item.query_selector(".name")
                                            r_name = (await r_name_e.inner_text()).strip() if r_name_e else "상품명 없음"
                                            img_elem = await item.query_selector("img")
                                            r_code = "코드없음"
                                            if img_elem:
                                                src = await img_elem.get_attribute("data-src") or await img_elem.get_attribute("src")
                                                code_m2 = re.search(r'/(\d{8,})_', src) if src else None
                                                if code_m2: 
                                                    r_code = clean_product_code(code_m2.group(1))
                                            # [순서 변경] 상품코드, 방송일시, 상품명
                                            all_results.append([r_code, broadcast_datetime, r_name])
                                        await (await modal.query_selector("button.close")).evaluate("el => el.click()")
                                except: pass
                            else:
                                rel_lis = await section.query_selector_all("ul.related_list > li")
                                for item in rel_lis:
                                    r_name_e = await item.query_selector(".name")
                                    r_name = (await r_name_e.inner_text()).strip() if r_name_e else "상품명 없음"
                                    img_elem = await item.query_selector("img")
                                    r_code = "코드없음"
                                    if img_elem:
                                        src = await img_elem.get_attribute("data-src") or await img_elem.get_attribute("src")
                                        code_m3 = re.search(r'/(\d{8,})_', src) if src else None
                                        if code_m3: 
                                            r_code = clean_product_code(code_m3.group(1))
                                    # [순서 변경] 상품코드, 방송일시, 상품명
                                    all_results.append([r_code, broadcast_datetime, r_name])
                            break
            except Exception as e:
                print(f"{date_val} 오류: {e}")
                continue

        await browser.close()
        return all_results


def save_to_data_json(scraped_data):
    import json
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
        print(f'⚠️ 경고: {len(scraped_dates)}일치만 수집됨 (목표 {COLLECT_DAYS}일). 사이트 구조나 탭 클릭을 확인하세요.')
    return len(scraped_dates)

if __name__ == "__main__":
    try:
        scraped_data = asyncio.run(scrape_lotte_schedule())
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
