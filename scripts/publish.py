"""Middebate 인스타 자동 게시 스크립트 (GitHub Actions에서 실행)

queue/ 안의 게시물 폴더 중 게시 시간이 된 것을 인스타에 캐러셀로 올린다.

게시물 폴더 구조 (queue/NN_주제명/):
  - NN_주제명_01.png ~ NN_주제명_07.png  카드 (파일 이름 순서대로 올라감)
  - NN_주제명_캡션.txt 또는 caption.txt  캡션 (해시태그 포함, 그대로 게시)
  - post.json                          {"publish_at": "2026-12-17T08:00:00+09:00"}
  ('투표'가 들어간 이미지는 스토리용이라 올리지 않는다)

흐름: PNG → JPEG 변환 → 공개 저장소(middebate-images)에 잠깐 올림 → 인스타 컨테이너 생성
     → 게시 → 공개 저장소에서 이미지 삭제 → 폴더를 posted/로 옮김
실패하면 폴더를 failed/로 옮기고 error.txt를 남긴다 (중복 게시 방지).
"""
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from PIL import Image

KST = timezone(timedelta(hours=9))
ROOT = Path(__file__).resolve().parents[1]
QUEUE, POSTED, FAILED = ROOT / "queue", ROOT / "posted", ROOT / "failed"

API = f"https://graph.facebook.com/{os.environ.get('GRAPH_VERSION', 'v26.0')}"
TOKEN = os.environ["IG_TOKEN"].strip()
IG_ID = os.environ["IG_USER_ID"].strip()
IMAGES_DIR = Path(os.environ["IMAGES_REPO_DIR"]).resolve()
RAW_BASE = os.environ["IMAGES_RAW_BASE"].rstrip("/")
DRY_RUN = os.environ.get("DRY_RUN", "false").lower() == "true"
EARLY = timedelta(minutes=int(os.environ.get("EARLY_MINUTES", "15")))


def log(msg):
    print(f"[{datetime.now(KST):%H:%M:%S}] {msg}", flush=True)


def api(method, path, **params):
    # 토큰은 주소가 아니라 헤더로 보낸다 (오류 기록에 토큰이 남지 않게)
    kw = {"data": params} if method == "POST" else {"params": params}
    r = requests.request(method, f"{API}/{path}", timeout=60,
                         headers={"Authorization": f"Bearer {TOKEN}"}, **kw)
    try:
        body = r.json()
    except ValueError:
        body = {"raw": r.text[:300]}
    if r.status_code != 200 or "error" in body:
        err = body.get("error", body)
        if isinstance(err, dict):
            err = {k: err.get(k) for k in ("message", "type", "code", "error_subcode", "error_user_msg") if err.get(k)}
        raise RuntimeError(f"{method} {path} 실패: {err}")
    return body


def git_images(*args):
    subprocess.run(["git", "-C", str(IMAGES_DIR), *args], check=True)


def push_images(message):
    git_images("add", "-A")
    if subprocess.run(["git", "-C", str(IMAGES_DIR), "diff", "--cached", "--quiet"]).returncode:
        git_images("commit", "-m", message)
        git_images("push")


def wait_public(url, limit=120):
    end = time.time() + limit
    while time.time() < end:
        try:
            r = requests.head(url, timeout=20)
            if r.status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(5)
    raise RuntimeError(f"이미지 공개 주소가 열리지 않음: {url}")


def wait_container(cid, limit=300):
    end = time.time() + limit
    while time.time() < end:
        st = api("GET", cid, fields="status_code,status").get("status_code")
        if st == "FINISHED":
            return
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"컨테이너 {cid} 상태 {st}")
        time.sleep(5)
    raise RuntimeError(f"컨테이너 {cid} 준비 시간 초과")


def read_caption(folder):
    files = sorted(folder.glob("*캡션*.txt")) or sorted(folder.glob("caption*.txt"))
    if not files:
        raise RuntimeError("캡션 txt 없음")
    text = files[0].read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip()
    # 캡션 txt에 [캡션] 등 여러 칸이 있으면 [캡션] 칸만 사용
    if "[캡션]" in text:
        body = text.split("[캡션]", 1)[1].split("\n")[1:]   # 제목 줄 나머지 버림
        keep = []
        for line in body:
            if line.startswith("[") and "]" in line:   # 다음 칸([고정 댓글] 등) 시작
                break
            keep.append(line)
        text = "\n".join(keep).strip()
    tags = [w for w in text.split() if w.startswith("#")]
    if len(tags) > 5:
        raise RuntimeError(f"해시태그가 {len(tags)}개 (5개 이하만 가능)")
    if len(text) > 2200:
        raise RuntimeError(f"캡션이 {len(text)}자 (2200자 이하만 가능)")
    return text


def card_files(folder):
    cards = sorted(p for p in folder.glob("*.png") if "투표" not in p.name)
    cards += sorted(p for p in folder.glob("*.jp*g") if "투표" not in p.name)
    cards.sort(key=lambda p: p.name)
    if not 1 <= len(cards) <= 10:
        raise RuntimeError(f"카드 이미지가 {len(cards)}장 (1~10장 필요)")
    return cards


def poll_params(folder):
    """post.json의 "poll": {"option_a": "...", "option_b": "..."} → 게시물 투표 (2~4개, 각 1~25자)"""
    meta = json.loads((folder / "post.json").read_text(encoding="utf-8"))
    poll = meta.get("poll")
    if not poll:
        return {}
    opts = {k: str(poll[k]).strip() for k in ("option_a", "option_b", "option_c", "option_d") if poll.get(k)}
    if "option_a" not in opts or "option_b" not in opts or ("option_d" in opts and "option_c" not in opts):
        raise RuntimeError("투표 선택지는 option_a, option_b가 필요 (c, d는 선택)")
    for k, v in opts.items():
        if not 1 <= len(v) <= 25:
            raise RuntimeError(f"투표 선택지 {k}가 {len(v)}자 (1~25자만 가능)")
    raw = json.dumps(opts, ensure_ascii=False, separators=(",", ":"))
    if len(raw) > 200:
        raise RuntimeError("투표 선택지 전체가 너무 김 (200자 이하)")
    params = {"poll_attachment": raw}
    if meta.get("poll_extended", True):   # 기본: 투표를 기한 없이 열어둠 (false면 3일)
        params["is_poll_duration_extended"] = "true"
    return params


def publish(folder):
    cards = card_files(folder)
    caption = read_caption(folder)
    poll = poll_params(folder)
    key = f"p{int(time.time())}"
    dest = IMAGES_DIR / key
    dest.mkdir(parents=True)
    urls = []
    try:
        for i, src in enumerate(cards, 1):
            out = dest / f"{i:02d}.jpg"
            Image.open(src).convert("RGB").save(out, "JPEG", quality=95)
            urls.append(f"{RAW_BASE}/{key}/{out.name}")
        push_images(f"임시 업로드 {key}")
        for u in urls:
            wait_public(u)
        log(f"이미지 {len(urls)}장 공개 주소 준비 완료")

        if len(urls) == 1:
            cid = api("POST", f"{IG_ID}/media", image_url=urls[0], caption=caption, **poll)["id"]
        else:
            children = []
            for u in urls:
                children.append(api("POST", f"{IG_ID}/media", image_url=u, is_carousel_item="true")["id"])
            for c in children:
                wait_container(c)
            cid = api("POST", f"{IG_ID}/media", media_type="CAROUSEL",
                      children=",".join(children), caption=caption, **poll)["id"]
        if poll:
            log(f"게시물 투표 포함: {poll['poll_attachment']}")
        wait_container(cid)
        log("인스타 컨테이너 준비 완료")

        if DRY_RUN:
            log("테스트 모드: 실제 게시는 하지 않음 (컨테이너는 24시간 뒤 자동 만료)")
            return None
        media_id = api("POST", f"{IG_ID}/media_publish", creation_id=cid)["id"]
        link = api("GET", media_id, fields="permalink").get("permalink", "")
        log(f"게시 완료: {link}")
        return {"media_id": media_id, "permalink": link,
                "published_at": datetime.now(KST).isoformat(timespec="seconds")}
    finally:
        if dest.exists():
            shutil.rmtree(dest)
            try:
                push_images(f"임시 이미지 삭제 {key}")
            except subprocess.CalledProcessError:
                log("경고: 공개 저장소에서 임시 이미지를 지우지 못함")


def due_posts(now):
    items = []
    for folder in sorted(QUEUE.iterdir()) if QUEUE.exists() else []:
        meta = folder / "post.json"
        if not folder.is_dir() or not meta.exists():
            continue
        at = datetime.fromisoformat(json.loads(meta.read_text(encoding="utf-8"))["publish_at"])
        if at.tzinfo is None:
            at = at.replace(tzinfo=KST)
        items.append((at, folder))
    items.sort()
    if DRY_RUN:
        return [f for _, f in items[:1]]
    return [f for at, f in items if at <= now + EARLY]


def main():
    who = api("GET", IG_ID, fields="username")
    log(f"토큰 확인 완료: @{who.get('username')}")
    now = datetime.now(KST)
    posts = due_posts(now)
    if not posts:
        log("지금 올릴 게시물 없음")
        return 0
    failed = 0
    for folder in posts:
        log(f"처리 중: {folder.name}")
        try:
            result = publish(folder)
            if result:
                POSTED.mkdir(exist_ok=True)
                (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                shutil.move(str(folder), str(POSTED / folder.name))
        except Exception as e:  # noqa: BLE001
            failed += 1
            log(f"실패: {folder.name}: {e}")
            if not DRY_RUN:
                FAILED.mkdir(exist_ok=True)
                (folder / "error.txt").write_text(f"{now.isoformat()}\n{e}\n\n{traceback.format_exc()}", encoding="utf-8")
                shutil.move(str(folder), str(FAILED / folder.name))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
