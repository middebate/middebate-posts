"""인스타에 실제로 올라가 있는 게시물 목록을 instagram_posts.json으로 저장한다.

자동 게시든 휴대폰으로 직접 올린 게시물이든 모두 포함된다.
아침 주제 추천 때 이 파일을 읽어서 이미 올린 주제는 다시 추천하지 않는다.
읽기만 하므로 테스트 모드에서도 실행해도 안전하다.
"""
import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "instagram_posts.json"
API = f"https://graph.facebook.com/{os.environ.get('GRAPH_VERSION', 'v26.0')}"
TOKEN = os.environ["IG_TOKEN"].strip()
IG_ID = os.environ["IG_USER_ID"].strip()


def main():
    url = f"{API}/{IG_ID}/media"
    params = {"fields": "id,caption,timestamp,permalink,media_type", "limit": 50}
    posts = []
    for _ in range(20):  # 최대 1000개
        r = requests.get(url, params=params, timeout=60,
                         headers={"Authorization": f"Bearer {TOKEN}"})
        body = r.json()
        if r.status_code != 200 or "error" in body:
            err = body.get("error", {})
            print(f"인스타 목록 가져오기 실패: {err.get('message', r.status_code)}")
            return 0  # 게시 작업은 막지 않는다
        for m in body.get("data", []):
            cap = (m.get("caption") or "").strip()
            lines = [l.strip() for l in cap.splitlines() if l.strip() and l.strip() != "⠀"]
            posts.append({
                "title": lines[0] if lines else "",
                "hashtags": [w for w in cap.split() if w.startswith("#")],
                "timestamp": m.get("timestamp"),
                "permalink": m.get("permalink"),
                "caption": cap[:600],
            })
        nxt = body.get("paging", {}).get("next")
        if not nxt:
            break
        url, params = nxt, None
    posts.sort(key=lambda p: p["timestamp"] or "", reverse=True)
    new = json.dumps({"count": len(posts), "posts": posts}, ensure_ascii=False, indent=2) + "\n"
    old = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
    if new != old:
        OUT.write_text(new, encoding="utf-8")
        print(f"instagram_posts.json 갱신: 게시물 {len(posts)}개")
    else:
        print(f"변경 없음: 게시물 {len(posts)}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
