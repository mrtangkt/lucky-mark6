#!/usr/bin/env python3
"""
幸運六合彩 — 自動抓取歷史開獎數據、修正官方期號基準、更新 history.json、
並透過私人 GitHub Gist (tickets.json) 自動對獎及經 ntfy 僅於中獎時推送手機彈窗。
"""

import argparse
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone, timedelta

import requests
from bs4 import BeautifulSoup

HKT = timezone(timedelta(hours=8))
HISTORY_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "history.json")
MIN_49_BALL_DATE = "2002/07/04"  # 香港六合彩轉用 49 個號碼時期

# 馬會官方期號校準表（修正舊 seed 基準少 2 期之誤差）
# 由 bet.hkjc.com 實際截圖核對；該年份其餘未列明期號會自動由最近官方校準點前後推算。
OFFICIAL_ISSUE_ANCHORS = {
    "2026/12/27": "26/137",
    "2026/12/24": "26/136",
    "2026/12/22": "26/135",
    "2026/12/19": "26/134",
    "2026/12/17": "26/133",
    "2026/12/15": "26/132",
    "2026/12/12": "26/131",
    "2026/12/10": "26/130",
    "2026/12/08": "26/129",
}
ANCHORED_YEARS = {d[:4] for d in OFFICIAL_ISSUE_ANCHORS}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-HK,zh-TW;q=0.9,zh;q=0.8,en;q=0.7",
}

FIXED_PRIZES_FULL = {
    "4": 9600,
    "5": 640,
    "6": 320,
    "7": 40,
}
PRIZE_LABELS = {
    "1": "頭獎",
    "2": "二獎",
    "3": "三獎",
    "4": "四獎",
    "5": "五獎",
    "6": "六獎",
    "7": "七獎",
}
PRIZE_ORDER = ["1", "2", "3", "4", "5", "6", "7"]


def now_hkt_iso():
    return datetime.now(HKT).isoformat(timespec="seconds")


def normalize_date(raw):
    m = re.search(r"(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})", raw)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1990 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}/{mo:02d}/{d:02d}"
    m2 = re.search(r"(?<!\d)(\d{2})[/\-.](\d{1,2})[/\-.](\d{1,2})(?!\d)", raw)
    if m2:
        y2, mo, d = int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        y = 2000 + y2 if y2 < 80 else 1900 + y2
        if 1990 <= y <= 2100 and 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}/{mo:02d}/{d:02d}"
    return None


def decode_html(resp):
    raw = resp.content
    for enc in ("utf-8", "big5hkscs", "big5", "cp950"):
        try:
            text = raw.decode(enc)
            if any(k in text for k in ("六合彩", "開獎", "特別", "號碼", "日期")):
                return text
        except Exception:
            continue
    return raw.decode(resp.apparent_encoding or "utf-8", errors="ignore")


def parse_draws_from_html(html):
    """彈性解析常見開獎表格（樂透彩幸運發財網 / 樂透雲）。"""
    soup = BeautifulSoup(html, "html.parser")
    results = []
    seen_local = set()

    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        if len(cells) < 2:
            continue

        # 必須含有有效開獎日期
        date_str = None
        date_cell_idx = -1
        for idx, ct in enumerate(cells):
            ds = normalize_date(ct)
            if ds:
                date_str = ds
                date_cell_idx = idx
                break
        if not date_str:
            continue

        # 嘗試抽取明確期號（例：26/137、2026/137 或 137 期）
        issue_str = ""
        for idx, ct in enumerate(cells):
            if idx == date_cell_idx:
                cleaned = re.sub(r"\d{2,4}[/\-.]\d{1,2}[/\-.]\d{1,2}", "", ct)
            else:
                cleaned = ct
            im = re.search(r"(?<!\d)(\d{2})/(\d{3})(?!\d)", cleaned)
            if im:
                issue_str = f"{im.group(1)}/{im.group(2)}"
                break
            im2 = re.search(r"(?<!\d)(\d{4})/(\d{3})(?!\d)", cleaned)
            if im2:
                issue_str = f"{im2.group(1)[-2:]}/{im2.group(2)}"
                break

        # 若有官方校準表，優先採用官方期號
        if date_str in OFFICIAL_ISSUE_ANCHORS:
            issue_str = OFFICIAL_ISSUE_ANCHORS[date_str]

        # 從非日期儲存格抽取號碼
        num_chunks = []
        for idx, ct in enumerate(cells):
            if idx == date_cell_idx:
                continue
            if issue_str and ct.strip() == issue_str:
                continue
            if re.search(r"[,，]\s*\d{3}\b", ct) and "$" in ct:
                continue
            num_chunks.append(ct)

        num_text = " ".join(num_chunks)
        if issue_str:
            num_text = num_text.replace(issue_str, " ")
        num_text = re.sub(r"第\s*\d+\s*期", " ", num_text)
        num_text = re.sub(r"\d{4}[/\-.]\d{1,2}[/\-.]\d{1,2}", " ", num_text)
        num_text = re.sub(r"[（(][^）)]{1,6}[）)]", " ", num_text)

        tokens = re.findall(r"(?<!\d)(\d{1,2})(?!\d)", num_text)
        valid_nums = []
        for tok in tokens:
            val = int(tok)
            if 1 <= val <= 49 and val not in valid_nums:
                valid_nums.append(val)
            if len(valid_nums) == 7:
                break

        if len(valid_nums) != 7:
            continue

        nums = sorted(valid_nums[:6])
        special = valid_nums[6]
        if special in nums:
            continue

        if date_str < MIN_49_BALL_DATE:
            continue

        key = (date_str, tuple(nums), special)
        if key in seen_local:
            continue
        seen_local.add(key)

        results.append({
            "issue": issue_str,
            "date": date_str,
            "nums": nums,
            "special": special,
        })

    return results


def fetch_page(url, timeout=18):
    resp = requests.get(url, headers=HEADERS, timeout=timeout)
    resp.raise_for_status()
    return decode_html(resp)


SOURCES = [
    ("pilio", "https://www.pilio.idv.tw/ltohk/list.asp?indexpage={page}"),
    ("lotto8", "https://www.lotto-8.com/listltohk.asp?indexpage={page}"),
]


def scrape_draws(mode="update", max_pages=150, existing_keys=None):
    """抓取最新一期或分頁建立歷史庫。主來源失敗時自動轉用後備來源。"""
    existing_keys = existing_keys or set()
    all_found = []
    used_source = None

    for source_name, url_tpl in SOURCES:
        print(f"[scrape] Trying source={source_name}, mode={mode}")
        source_found = []
        seen_source = set()
        consecutive_empty = 0
        pages_to_run = 1 if mode == "update" else max(1, int(max_pages))

        for page in range(1, pages_to_run + 1):
            url = url_tpl.format(page=page)
            try:
                html = fetch_page(url)
                parsed = parse_draws_from_html(html)
            except Exception as e:
                print(f"[scrape] {source_name} page {page} error: {e}")
                consecutive_empty += 1
                if page == 1 or consecutive_empty >= 2:
                    break
                time.sleep(1.5)
                continue

            new_on_page = 0
            for d in parsed:
                k = (d["date"], tuple(d["nums"]), d["special"])
                if k not in seen_source:
                    seen_source.add(k)
                    source_found.append(d)
                    new_on_page += 1

            print(f"[scrape] {source_name} page {page}: parsed={len(parsed)}, unique_new={new_on_page}")

            if new_on_page == 0:
                consecutive_empty += 1
                if consecutive_empty >= 2:
                    break
            else:
                consecutive_empty = 0

            if mode == "update":
                break
            time.sleep(0.8)

        if source_found:
            all_found = source_found
            used_source = source_name
            break
        else:
            print(f"[scrape] {source_name} returned 0 usable draws, trying fallback...")

    return all_found, used_source


def load_history():
    if not os.path.exists(HISTORY_PATH):
        return {"updated_at": "", "source": "none", "draws": []}
    with open(HISTORY_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, list):
        return {"updated_at": "", "source": "legacy", "draws": data}
    return data


def assign_missing_issues(draws):
    """
    為開獎紀錄按年份由舊至新補齊／校準 YY/NNN 期號：
    - 跨年（如 2027/01/02）獨立由 001 起計（27/001）。
    - 對已有官方校準點之年份（如 2026），強制清除舊推算值並由官方校準點前後重新推算，
      以徹底修正舊版少 2 期嘅偏差。
    """
    by_year = {}
    for d in draws:
        y = d["date"][:4]
        by_year.setdefault(y, []).append(d)

    for y, items in by_year.items():
        items.sort(key=lambda x: x["date"])
        yy = y[-2:]

        # 若該年份內包含官方校準表日期，強制用校準點覆寫並清除其他推算期號
        if y in ANCHORED_YEARS:
            has_anchor_in_items = any(it["date"] in OFFICIAL_ISSUE_ANCHORS for it in items)
            if has_anchor_in_items:
                for it in items:
                    if it["date"] in OFFICIAL_ISSUE_ANCHORS:
                        it["issue"] = OFFICIAL_ISSUE_ANCHORS[it["date"]]
                    else:
                        it["issue"] = ""

        known = []
        for idx, item in enumerate(items):
            iss = (item.get("issue") or "").strip()
            m = re.match(r"^\d{2}/(\d{3})$", iss)
            if m:
                known.append((idx, int(m.group(1))))

        if known:
            first_idx, first_no = known[0]
            for j in range(first_idx - 1, -1, -1):
                guess = max(1, first_no - (first_idx - j))
                if not (items[j].get("issue") or "").strip():
                    items[j]["issue"] = f"{yy}/{guess:03d}"
            cur_no = first_no
            for idx in range(first_idx, len(items)):
                iss = (items[idx].get("issue") or "").strip()
                m = re.match(r"^\d{2}/(\d{3})$", iss)
                if m:
                    cur_no = int(m.group(1))
                else:
                    cur_no += 1
                items[idx]["issue"] = f"{yy}/{cur_no:03d}"
        else:
            # 跨年新一年（例如 2027）自然從 27/001 開始順序編號
            for idx, item in enumerate(items, start=1):
                item["issue"] = f"{yy}/{idx:03d}"
    return draws


def merge_and_save_history(existing_data, new_draws, used_source):
    existing_draws = existing_data.get("draws", [])
    old_issues = {
        (d["date"], tuple(sorted(int(x) for x in d["nums"])), int(d["special"])): (d.get("issue") or "").strip()
        for d in existing_draws
    }
    by_key = {}

    for d in existing_draws:
        nums = sorted(int(x) for x in d["nums"])
        sp = int(d["special"])
        key = (d["date"], tuple(nums), sp)
        by_key[key] = {
            "issue": (d.get("issue") or "").strip(),
            "date": d["date"],
            "nums": nums,
            "special": sp,
        }

    added_count = 0
    for d in new_draws:
        nums = sorted(int(x) for x in d["nums"])
        sp = int(d["special"])
        key = (d["date"], tuple(nums), sp)
        if key not in by_key:
            by_key[key] = {
                "issue": (d.get("issue") or "").strip(),
                "date": d["date"],
                "nums": nums,
                "special": sp,
            }
            added_count += 1
        elif d["date"] in OFFICIAL_ISSUE_ANCHORS:
            by_key[key]["issue"] = OFFICIAL_ISSUE_ANCHORS[d["date"]]
        elif not by_key[key]["issue"] and d.get("issue"):
            by_key[key]["issue"] = d["issue"].strip()

    merged = list(by_key.values())
    merged = assign_missing_issues(merged)
    merged.sort(key=lambda x: (x["date"], x.get("issue", "")), reverse=True)

    # 檢查期號有否經校準更動，確保修正後即使冇新期都會寫回 history.json
    issues_fixed = 0
    for d in merged:
        key = (d["date"], tuple(d["nums"]), d["special"])
        if key in old_issues and old_issues[key] != d["issue"]:
            issues_fixed += 1

    changed = (added_count > 0) or (len(merged) != len(existing_draws)) or (issues_fixed > 0)
    payload = {
        "updated_at": now_hkt_iso() if changed else existing_data.get("updated_at", now_hkt_iso()),
        "source": used_source or existing_data.get("source", "seed"),
        "draws": merged,
    }
    if changed or not os.path.exists(HISTORY_PATH):
        with open(HISTORY_PATH, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print(f"[history] Saved {len(merged)} draws (added {added_count}, issues_fixed {issues_fixed}).")
    else:
        print(f"[history] No new draws added. Total remains {len(merged)}.")
    return payload, added_count


# ---------- Exact HKJC Combinatorial Prize Checker ----------
def check_entry_against_draw(entry_nums, stake_type, draw):
    """回傳各獎注數 dict 及固定獎金合計（HK$）。"""
    pick = set(int(x) for x in entry_nums)
    n = len(pick)
    if n < 6:
        return {}, 0.0
    reg = set(int(x) for x in draw["nums"])
    sp = int(draw["special"])

    h = len(pick & reg)
    has_sp = 1 if sp in pick else 0
    rest = n - h - has_sp
    scale = 0.5 if stake_type == "half" else 1.0

    counts = {k: 0 for k in PRIZE_ORDER}
    fixed_payout = 0.0

    for k in range(3, min(6, h) + 1):
        for b in (0, 1):
            if b > has_sp:
                continue
            rem = 6 - k - b
            if rem < 0 or rem > rest:
                continue
            c = math.comb(h, k) * math.comb(has_sp, b) * math.comb(rest, rem)
            if c <= 0:
                continue
            if k == 6 and b == 0:
                tier = "1"
            elif k == 5 and b == 1:
                tier = "2"
            elif k == 5 and b == 0:
                tier = "3"
            elif k == 4 and b == 1:
                tier = "4"
            elif k == 4 and b == 0:
                tier = "5"
            elif k == 3 and b == 1:
                tier = "6"
            elif k == 3 and b == 0:
                tier = "7"
            else:
                continue
            counts[tier] += c
            if tier in FIXED_PRIZES_FULL:
                fixed_payout += c * FIXED_PRIZES_FULL[tier] * scale

    return {k: v for k, v in counts.items() if v > 0}, fixed_payout


def check_ticket_against_draw(ticket, draw):
    total_counts = {}
    total_fixed = 0.0
    for entry in ticket.get("entries", []):
        nums = entry.get("nums", [])
        stake = entry.get("stake", ticket.get("stake", "full"))
        ec, fp = check_entry_against_draw(nums, stake, draw)
        for k, v in ec.items():
            total_counts[k] = total_counts.get(k, 0) + v
        total_fixed += fp
    return total_counts, total_fixed


def send_ntfy(topic, title, message):
    url = "https://ntfy.sh"
    payload = {
        "topic": topic,
        "title": title,
        "message": message,
        "priority": 4,
        "tags": ["tada", "trophy"],
    }
    resp = requests.post(url, json=payload, timeout=15)
    resp.raise_for_status()
    return True


def format_prize_summary(counts, fixed_payout):
    parts = []
    for k in PRIZE_ORDER:
        if counts.get(k, 0) > 0:
            parts.append(f"{PRIZE_LABELS[k]}×{counts[k]}注")
    text = "、".join(parts)
    has_floating = any(counts.get(k, 0) > 0 for k in ("1", "2", "3"))
    if fixed_payout > 0 and has_floating:
        text += f"（另固定獎金 HK${fixed_payout:,.0f}）"
    elif fixed_payout > 0:
        text += f"（固定獎金 HK${fixed_payout:,.0f}）"
    elif has_floating:
        text += "（浮動獎金按馬會公佈為準）"
    return text


def sync_gist_and_notify(draws):
    token = os.environ.get("GIST_TOKEN", "").strip()
    gist_id = os.environ.get("GIST_ID", "").strip()
    ntfy_topic = os.environ.get("NTFY_TOPIC", "").strip()

    if not token or not gist_id:
        print("[gist] GIST_TOKEN or GIST_ID not set; skipping cloud ticket check.")
        return

    gh_headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    gist_url = f"https://api.github.com/gists/{gist_id}"
    try:
        r = requests.get(gist_url, headers=gh_headers, timeout=15)
        r.raise_for_status()
        gist_data = r.json()
    except Exception as e:
        print(f"[gist] Failed to read Gist: {e}")
        return

    files = gist_data.get("files", {})
    if "tickets.json" not in files:
        print("[gist] tickets.json not found inside Gist; skipping.")
        return

    raw_content = files["tickets.json"].get("content") or "{}"
    try:
        store = json.loads(raw_content)
    except Exception as e:
        print(f"[gist] Invalid JSON in tickets.json: {e}")
        return

    tickets = store.get("tickets", [])
    notified_keys = set(store.get("notifiedKeys", []))
    if not tickets:
        print("[gist] No saved tickets.")
        return

    draws_asc = sorted(draws, key=lambda x: (x["date"], x.get("issue", "")))
    changed = False
    pending_notifications = []

    for ticket in tickets:
        if ticket.get("status") == "completed":
            continue
        tid = str(ticket.get("id", ""))
        duration = max(1, int(ticket.get("duration", 1)))
        base_date = ticket.get("baseDrawDate", "")
        # 修正：僅以開獎日期判斷基準期之後的攪珠，避免期號校準後（26/135 -> 26/137）誤判同日舊期為新期
        qualifying = [d for d in draws_asc if (not base_date or d["date"] > base_date)][:duration]

        checked_map = ticket.get("checkedDraws", {}) or {}
        notify_enabled = ticket.get("notifyEnabled", True) is not False

        for d in qualifying:
            dkey = f"{d['date']}|{d.get('issue', '')}"
            # 亦檢查有否同日期已對獎（防止期號修正後重複記錄）
            same_date_exists = any(k.startswith(f"{d['date']}|") for k in checked_map)
            counts, fixed_payout = check_ticket_against_draw(ticket, d)
            won = len(counts) > 0
            if not same_date_exists:
                checked_map[dkey] = {
                    "issue": d.get("issue", ""),
                    "date": d["date"],
                    "nums": d["nums"],
                    "special": d["special"],
                    "won": won,
                    "counts": counts,
                    "fixedPayout": fixed_payout,
                    "checkedAt": now_hkt_iso(),
                }
                changed = True
                if won:
                    ticket["hasUnreadWin"] = True
                    ticket["lastWinSummary"] = f"第 {d.get('issue', d['date'])} 期：{format_prize_summary(counts, fixed_payout)}"
                # 僅限開啟通知、有中獎且尚未通知過
                nkey = f"{tid}::{d['date']}"
                legacy_nkey = f"{tid}::{dkey}"
                if notify_enabled and won and nkey not in notified_keys and legacy_nkey not in notified_keys:
                    pending_notifications.append((nkey, ticket, d, counts, fixed_payout))

        ticket["checkedDraws"] = checked_map
        ticket["checkedCount"] = len(checked_map)
        ticket["remaining"] = max(0, duration - len(checked_map))
        if ticket["remaining"] == 0 and ticket.get("status") != "completed":
            ticket["status"] = "completed"
            changed = True

    if pending_notifications and ntfy_topic:
        for nkey, ticket, d, counts, fixed_payout in pending_notifications:
            title = f"🎉 幸運六合彩中獎！第 {d.get('issue', d['date'])} 期"
            nums_str = " ".join(f"{n:02d}" for n in d["nums"]) + f" + {d['special']:02d}"
            summary = format_prize_summary(counts, fixed_payout)
            tname = ticket.get("name", "已儲存跟進飛")
            msg = f"【{tname}】\n開獎：{nums_str}（{d['date']}）\n中出：{summary}\n剩餘跟進期數：{ticket.get('remaining', 0)} 期"
            try:
                send_ntfy(ntfy_topic, title, msg)
                notified_keys.add(nkey)
                changed = True
                print(f"[ntfy] Sent win notification for {nkey}")
            except Exception as e:
                print(f"[ntfy] Failed to send {nkey}: {e}")
    elif pending_notifications and not ntfy_topic:
        print("[ntfy] Win detected, but NTFY_TOPIC secret is not configured.")
    else:
        print("[ntfy] No new wins — staying silent as configured.")

    if changed:
        store["updated_at"] = now_hkt_iso()
        store["notifiedKeys"] = sorted(notified_keys)
        store["tickets"] = tickets
        try:
            pr = requests.patch(
                gist_url,
                headers=gh_headers,
                json={"files": {"tickets.json": {"content": json.dumps(store, ensure_ascii=False, indent=2)}}},
                timeout=15,
            )
            pr.raise_for_status()
            print("[gist] Updated tickets.json successfully.")
        except Exception as e:
            print(f"[gist] Failed to update Gist: {e}")
    else:
        print("[gist] No ticket updates needed.")


def main():
    parser = argparse.ArgumentParser(description="幸運六合彩 history updater & prize notifier")
    parser.add_argument("--mode", choices=["seed", "update"], default="update")
    parser.add_argument("--max-pages", type=int, default=150)
    args = parser.parse_args()

    existing = load_history()
    existing_keys = {
        (d["date"], tuple(sorted(int(x) for x in d["nums"])), int(d["special"]))
        for d in existing.get("draws", [])
    }

    new_draws, used_source = scrape_draws(mode=args.mode, max_pages=args.max_pages, existing_keys=existing_keys)
    if not new_draws:
        print("[warn] Scraper returned 0 draws — applying issue anchor check on existing history.json.")
        merged_payload, _ = merge_and_save_history(existing, [], existing.get("source"))
    else:
        merged_payload, _ = merge_and_save_history(existing, new_draws, used_source)

    if args.mode == "update":
        sync_gist_and_notify(merged_payload.get("draws", []))


if __name__ == "__main__":
    main()
