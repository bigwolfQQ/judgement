#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大法庭裁定統一見解 監控程式
定期抓取最高法院「民事大法庭裁定統一見解」與「刑事大法庭裁定統一見解」頁面，
比對是否有新增裁定，若有則透過 LINE Messaging API 推播通知。

架構比照使用者原本的招考公告監控系統：
requests + BeautifulSoup 抓取 -> 與 data/seen.json 比對 -> 有新項目就用 LINE 推播 -> 更新 state

【已知風險】
司法院/最高法院網站部分頁面設有「流量異常」圖形驗證碼機制，若自動化請求被判定為機器人流量，
可能導致抓取失敗（回傳驗證碼頁面而非正常內容）。本程式已做基本的偽裝（正常瀏覽器 User-Agent、
合理的請求間隔），但無法保證長期穩定不被攔截。若發現連續多次「抓取失敗」的錯誤訊息，
請人工檢查目標網址是否被要求輸入驗證碼，並考慮降低 GitHub Actions 執行頻率。
"""

import json
import os
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------

TARGETS = [
    {
        "id": "civil",
        "name": "最高法院民事大法庭裁定統一見解",
        "url": "https://tps.judicial.gov.tw/tw/lp-1110-011.html",
    },
    {
        "id": "criminal",
        "name": "最高法院刑事大法庭裁定統一見解",
        "url": "https://tps.judicial.gov.tw/tw/lp-1111-011.html",
    },
]

# 用來辨識「裁定案號」的正則，涵蓋常見格式，例如：
# 108年度台上大字第1652號、110年度台抗大字第1153號、111年度台簡上大字第1號 等
CASE_NO_PATTERN = re.compile(
    r"\d{2,3}\s*年度\s*台(?:上|抗|簡上|再|非常上訴)?大字第\s*\d+\s*號"
)

STATE_FILE = Path(__file__).parent / "data" / "seen.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}

LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"


# ---------------------------------------------------------------------------
# 抓取與解析
# ---------------------------------------------------------------------------

def fetch_page(url: str) -> str | None:
    """抓取頁面 HTML，失敗回傳 None（不中斷整體流程）。"""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        resp.encoding = resp.apparent_encoding or "utf-8"
        html = resp.text
        # 粗略偵測是否被導向驗證碼頁面
        if "驗證碼" in html or "流量異常" in html:
            print(f"[警告] {url} 疑似被要求輸入驗證碼，本次略過解析。", file=sys.stderr)
            return None
        return html
    except requests.RequestException as e:
        print(f"[錯誤] 抓取 {url} 失敗：{e}", file=sys.stderr)
        return None


def extract_items(html: str, base_url: str) -> dict[str, dict]:
    """
    從頁面中萃取「裁定項目」。
    策略：掃描所有連結與純文字節點，凡符合案號正則的文字，
    都視為一筆裁定紀錄；同時嘗試抓取該筆文字所在的連結 href（若有）。

    因無法在建置時直接檢視此網站實際渲染後的 DOM 結構（robots 限制 + 無瀏覽器工具可用），
    此處採用「全文字掃描 + 正則比對」的保守策略，盡量不依賴特定 CSS class/id，
    以提高日後網站改版時的存活率。若正式運作後發現漏抓或誤抓，
    請比對實際網頁原始碼，調整 CASE_NO_PATTERN 或改用更精確的 CSS selector。
    """
    soup = BeautifulSoup(html, "html.parser")
    items: dict[str, dict] = {}

    # 先掃描所有 <a> 標籤：文字含案號 且 有連結，最可靠
    for a in soup.find_all("a"):
        text = a.get_text(strip=True)
        if not text:
            continue
        match = CASE_NO_PATTERN.search(text)
        if match:
            case_no = match.group(0).replace(" ", "")
            href = a.get("href", "")
            if href and not href.startswith("http"):
                href = requests.compat.urljoin(base_url, href)
            items[case_no] = {"title": text, "url": href or base_url}

    # 再掃描整體文字，補抓沒有包在 <a> 裡面的案號（例如純文字條列）
    full_text = soup.get_text("\n", strip=True)
    for line in full_text.split("\n"):
        match = CASE_NO_PATTERN.search(line)
        if match:
            case_no = match.group(0).replace(" ", "")
            if case_no not in items:
                items[case_no] = {"title": line.strip(), "url": base_url}

    return items


# ---------------------------------------------------------------------------
# 狀態管理
# ---------------------------------------------------------------------------

def load_state() -> dict:
    if STATE_FILE.exists():
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# LINE 通知
# ---------------------------------------------------------------------------

def send_line_message(text: str) -> None:
    token = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN")
    user_id = os.environ.get("LINE_USER_ID")
    if not token or not user_id:
        print("[錯誤] 缺少 LINE_CHANNEL_ACCESS_TOKEN 或 LINE_USER_ID 環境變數，無法推播。", file=sys.stderr)
        return

    # LINE 單則訊息長度限制約 5000 字，超過就切段
    max_len = 4500
    chunks = [text[i : i + max_len] for i in range(0, len(text), max_len)] or [text]

    for chunk in chunks:
        payload = {
            "to": user_id,
            "messages": [{"type": "text", "text": chunk}],
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        }
        try:
            resp = requests.post(LINE_PUSH_URL, headers=headers, json=payload, timeout=15)
            if resp.status_code != 200:
                print(f"[錯誤] LINE 推播失敗：{resp.status_code} {resp.text}", file=sys.stderr)
        except requests.RequestException as e:
            print(f"[錯誤] LINE 推播發生例外：{e}", file=sys.stderr)


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main() -> None:
    state = load_state()
    new_notifications: list[str] = []

    for target in TARGETS:
        target_id = target["id"]
        name = target["name"]
        url = target["url"]

        print(f"抓取 {name} ...")
        html = fetch_page(url)
        if html is None:
            continue

        current_items = extract_items(html, url)
        if not current_items:
            print(f"[警告] {name} 未解析到任何裁定項目，可能是網站結構變更，請人工檢查。", file=sys.stderr)
            continue

        seen_ids = set(state.get(target_id, {}).keys())
        new_ids = [cid for cid in current_items if cid not in seen_ids]

        if new_ids and seen_ids:
            # 只有在「非第一次執行」時才發通知，避免第一次執行把歷史全部裁定當成新裁定轟炸使用者
            for cid in new_ids:
                info = current_items[cid]
                msg = f"【{name}】新裁定\n{cid}\n{info['title']}\n{info['url']}"
                new_notifications.append(msg)
        elif new_ids and not seen_ids:
            print(f"{name}：首次執行，已建立 {len(new_ids)} 筆基準資料，不發送通知。")

        # 更新 state：保留現有全部（避免因單次解析不完整而誤刪舊紀錄）
        merged = dict(state.get(target_id, {}))
        merged.update(current_items)
        state[target_id] = merged

        time.sleep(2)  # 對同一站台的請求間隔，降低被判定為機器人流量的機率

    save_state(state)

    if new_notifications:
        full_message = "\n\n".join(new_notifications)
        print(f"發現 {len(new_notifications)} 筆新裁定，發送 LINE 通知。")
        send_line_message(full_message)
    else:
        print("沒有新裁定。")


if __name__ == "__main__":
    main()
