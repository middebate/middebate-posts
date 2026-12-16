# middebate-posts (비공개)

Middebate 인스타 카드뉴스 자동 게시용 저장소.

## 폴더
- `queue/` — 올릴 게시물. 사용자가 "올려줘"라고 확인한 게시물만 Claude가 여기에 넣는다.
- `posted/` — 게시 완료 (`result.json`에 게시물 링크)
- `failed/` — 실패 (`error.txt`에 이유). 중복 게시를 막기 위해 자동으로 다시 시도하지 않는다.

게시물 폴더 하나 = 게시물 하나:
```
queue/04_정년연장/
  04_정년연장_01.png ~ 04_정년연장_07.png   카드 (이름 순서대로 올라감)
  04_정년연장_캡션.txt                      [캡션] 칸만 게시됨
  post.json                                {"publish_at": "2026-12-17T08:00:00+09:00"}
```

## 자동 실행
`.github/workflows/publish.yml` — 매일 한국시간 07:07부터 23:52까지 15분마다 실행되어
게시 시간이 된 게시물을 올린다. GitHub 사정으로 실행이 몇 분~십몇 분 늦어질 수 있다.

실행할 때마다 인스타에 실제로 올라가 있는 게시물 목록을 `instagram_posts.json`에 저장한다
(휴대폰으로 직접 올린 것 포함). 아침 주제 추천은 이 목록에 있는 주제를 빼고 추천한다.

이미지는 게시 직전에만 공개 저장소 `middebate-images`에 잠깐 올렸다가 게시 후 바로 지운다.

## 필요한 Secrets (Settings → Secrets and variables → Actions)
- `IG_TOKEN` — Meta 시스템 사용자 토큰
- `IG_USER_ID` — 인스타 계정 ID
- `IMAGES_PUSH_TOKEN` — middebate-images에 쓰기 권한이 있는 GitHub 토큰

## 테스트
Actions → 인스타 자동 게시 → Run workflow → "테스트만 하기" 체크 상태로 실행.
토큰을 확인하고, queue에 게시물이 있으면 컨테이너까지만 만들고 실제로 게시하지 않는다.

스토리 투표와 고정 댓글은 API로 할 수 없어서 휴대폰에서 직접 한다.
