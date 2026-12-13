#!/usr/bin/env python3
"""
Ironman Korea 대회 결과 자동 수집 스크립트
- 기존 이벤트 UUID로 데이터 수집
- 새 대회 UUID 자동 탐색 (연도별 패턴)
- data.min.json / names.json 재빌드
"""

import json
import os
import sys
import time
import urllib.request
import urllib.error

API_BASE = "https://labs-v2.competitor.com/api/results"
PAGE_SIZE = 500

# 기존에 수집된 이벤트 목록
KNOWN_EVENTS = {
    "gurye_2017": {"uuid": "30c56958-41d8-e611-9412-005056951bf1", "type": "full", "date": "9/10/2017"},
    "gurye_2018": {"uuid": "bb2effd1-35bf-e711-941b-005056951bf1", "type": "full", "date": "9/9/2018"},
    "gurye_2023": {"uuid": "de9392dc-b470-4f63-a12c-20aeb7c1ae93", "type": "full", "date": "10/22/2023"},
    "gurye_2024": {"uuid": "7c14c361-ef3c-484b-952f-150212710101", "type": "full", "date": "9/29/2024"},
    "gurye_2025": {"uuid": "239e2810-77f5-4d66-a93c-dc59aed8c2a8", "type": "full", "date": "9/28/2025"},
    "gurye_2026": {"uuid": "297b77b0-c4ac-41de-9bf4-a7b3daa1fff7", "type": "full", "date": "10/4/2026", "name": "2026 IRONMAN Gurye Korea"},
    "goseong_2019": {"uuid": "084d5371-feca-e811-a96a-000d3a35f53a", "type": "70.3", "date": "6/30/2019"},
    "goseong_2022": {"uuid": "a857b6f0-d139-410f-b3ff-82c2570be69b", "type": "70.3", "date": "6/19/2022"},
    "goseong_2023": {"uuid": "8b384579-d96d-4b49-bb63-6ddfcc0e8912", "type": "70.3", "date": "6/18/2023"},
    "goseong_2024": {"uuid": "34e8c66b-a3d1-45ea-ad3a-b2fa037034dd", "type": "70.3", "date": "6/16/2024"},
    "goseong_2025": {"uuid": "bb62f578-4535-4293-a1fd-95a1bad7ba46", "type": "70.3", "date": "6/15/2025"},
    "goseong_2026": {"uuid": "f0ac4ace-2dab-4adb-8f11-bc945fa39c22", "type": "70.3", "date": "6/14/2026"},
}

def fetch_event_results(event_uuid):
    """API에서 전체 결과를 페이지네이션으로 가져옴"""
    all_results = []
    seen_ids = set()
    skip = 0

    while True:
        url = f"{API_BASE}?wtc_eventid={event_uuid}&$top={PAGE_SIZE}&$skip={skip}"
        print(f"  Fetching skip={skip}...", end="", flush=True)

        try:
            req = urllib.request.Request(url, headers={"User-Agent": "IronStats/1.0"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, urllib.error.HTTPError) as e:
            print(f" ERROR: {e}")
            break

        results = data.get("resultsJson", {}).get("value", [])
        if not results:
            print(f" done (0 results)")
            break

        new_results = []
        for r in results:
            r_id = r.get("wtc_resultid")
            if r_id not in seen_ids:
                seen_ids.add(r_id)
                new_results.append(r)

        if not new_results:
            print(f" done (no new results)")
            break

        all_results.extend(new_results)
        print(f" got {len(new_results)} new results (total {len(all_results)})")

        if len(results) < PAGE_SIZE:
            break

        skip += PAGE_SIZE
        time.sleep(0.5)

    return all_results


def parse_record(r, race_type, race_date, default_name=""):
    """API 레코드를 정규화된 딕셔너리로 변환"""
    contact = r.get("wtc_ContactId") or {}
    name = contact.get("fullname") or r.get("wtc_name") or ""
    if not name:
        fn = contact.get("firstname", "")
        ln = contact.get("lastname", "")
        name = f"{fn} {ln}".strip()

    event_name = (r.get("_wtc_eventid_value_formatted")
                  or (r.get("wtc_EventId") or {}).get("wtc_name")
                  or default_name)
    country_iso = r.get("countryiso2") or contact.get("address1_country", "")
    country_name = r.get("_wtc_countryrepresentingid_value_formatted", "")
    city = contact.get("address1_city", "") or ""
    ag = r.get("_wtc_agegroupid_value_formatted", "")
    gc = contact.get("gendercode_formatted", "")
    if gc:
        gender = "M" if gc == "Male" else "F"
    else:
        gender = "F" if ag.upper().startswith("F") else "M"

    return {
        "race": event_name,
        "date": race_date,
        "type": race_type,
        "name": name,
        "country": country_iso,
        "country_name": country_name,
        "city": city,
        "age_group": ag,
        "gender": gender,
        "bib": r.get("wtc_bibnumber"),
        "contactid": contact.get("contactid") or "",
        "swim": r.get("wtc_swimtimeformatted", ""),
        "t1": r.get("wtc_transition1timeformatted", ""),
        "bike": r.get("wtc_biketimeformatted", ""),
        "t2": r.get("wtc_transitiontime2formatted", ""),
        "run": r.get("wtc_runtimeformatted", ""),
        "total": r.get("wtc_finishtimeformatted", ""),
        "rank_overall": r.get("wtc_finishrankoverall"),
        "rank_gender": r.get("wtc_finishrankgender"),
        "rank_ag": r.get("wtc_finishrankgroup"),
        "dnf": bool(r.get("wtc_dnf")),
    }


def try_discover_new_events():
    """
    새 대회 UUID를 발견하기 위한 시도.
    기존 UUID로 API를 호출하면 응답에 이벤트 이름이 포함됨.
    새 UUID는 수동으로 추가해야 하지만, 기존 UUID에서
    결과가 업데이트되었는지 확인 가능.
    """
    print("\n=== Checking for result updates ===")
    updated = {}

    for key, info in KNOWN_EVENTS.items():
        url = f"{API_BASE}?wtc_eventid={info['uuid']}&$top=1"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "IronStats/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            results = data.get("resultsJson", {}).get("value", [])
            if results:
                updated[key] = len(results) > 0
                print(f"  {key}: accessible")
            else:
                print(f"  {key}: no results")
        except Exception as e:
            print(f"  {key}: error ({e})")
        time.sleep(0.3)

    return updated


def build_compact(all_records):
    """data.min.json 형식으로 압축"""
    races = list(dict.fromkeys(r["race"] for r in all_records))
    ags = list(dict.fromkeys(r["age_group"] for r in all_records))
    countries = list(dict.fromkeys(
        v for r in all_records for v in [r["country"], r["country_name"]] if v
    ))
    names = list(dict.fromkeys(r["name"] for r in all_records))
    cities = [""] + list(dict.fromkeys(r["city"] for r in all_records if r["city"]))

    ri = {v: i for i, v in enumerate(races)}
    ai = {v: i for i, v in enumerate(ags)}
    ci = {v: i for i, v in enumerate(countries)}
    ni = {v: i for i, v in enumerate(names)}
    cti = {v: i for i, v in enumerate(cities)}
    # 선수 고유 ID(contactid) → 정수 인덱스 (UUID 원문은 용량 때문에 저장 안 함)
    # contactid가 없으면 이름 기준 임시 키 사용
    pid_map = {}
    for r in all_records:
        key = r["contactid"] or ("name:" + r["name"])
        pid_map.setdefault(key, len(pid_map))

    compact_rows = []
    for r in all_records:
        compact_rows.append([
            ri[r["race"]], ai[r["age_group"]], ci.get(r["country"], 0), ni[r["name"]],
            r["rank_overall"], r["gender"], r["date"],
            r["swim"], r["t1"], r["bike"], r["t2"], r["run"], r["total"],
            r["type"], 1 if r["dnf"] else 0, r["rank_ag"], r["rank_gender"],
            ci.get(r["country_name"], 0), cti.get(r["city"], 0),
            r["bib"],
            pid_map[r["contactid"] or ("name:" + r["name"])],
        ])

    return {
        "races": races, "ags": ags, "countries": countries,
        "names": names, "cities": cities, "r": compact_rows,
    }, names


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    root_dir = os.path.dirname(script_dir)
    os.chdir(root_dir)

    # 새 UUID가 환경변수로 전달되었는지 확인
    new_events_json = os.environ.get("NEW_EVENTS", "")
    if new_events_json:
        try:
            new_events = json.loads(new_events_json)
            KNOWN_EVENTS.update(new_events)
            print(f"Added {len(new_events)} new events from env")
        except json.JSONDecodeError:
            print("Warning: could not parse NEW_EVENTS env var")

    print("=== Ironman Korea Results Fetcher ===\n")

    all_records = []
    for key, info in sorted(KNOWN_EVENTS.items()):
        cache_file = f"{key}.json"

        # 캐시된 raw 파일이 있으면 사용
        if os.path.exists(cache_file):
            print(f"[{key}] Using cached {cache_file}")
            with open(cache_file) as f:
                raw = json.load(f)
        else:
            print(f"[{key}] Fetching from API...")
            raw = fetch_event_results(info["uuid"])
            if raw:
                with open(cache_file, "w") as f:
                    json.dump(raw, f, ensure_ascii=False)
                print(f"  Saved {len(raw)} records to {cache_file}")
            else:
                print(f"  No results for {key}, skipping")
                continue

        for r in raw:
            all_records.append(parse_record(r, info["type"], info["date"], info.get("name", "")))

    print(f"\nTotal records: {len(all_records)}")

    # Build compact files
    compact, names = build_compact(all_records)

    with open("data.min.json", "w") as f:
        json.dump(compact, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Saved data.min.json")

    with open("names.json", "w") as f:
        json.dump(names, f, ensure_ascii=False)
    print(f"Saved names.json ({len(names)} names)")

    print("\nDone!")


if __name__ == "__main__":
    main()
