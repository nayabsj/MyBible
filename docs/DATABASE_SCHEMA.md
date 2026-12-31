# MyBible 데이터베이스 설계 초안

> 아래는 개념 스키마다. 실제 DDL은 저장소 조사와 상세 설계 후 작성한다.

## 1. 핵심 엔터티

### BibleTranslation
- `translation_id` (PK)
- `name`
- `language_code`
- `abbreviation`
- `license_status`
- `source_info`

### BibleBook
- `book_id` (공통 정규 식별자)
- `canonical_order`
- `name_ko`
- `testament`

### BibleVerse
- `translation_id`
- `book_id`
- `chapter`
- `verse`
- `text`
- 복합 키: 번역본/책/장/절

### QT
- `qt_id` (UUID 권장)
- `created_at`
- `updated_at`
- `markdown_path`
- `title`
- `visibility` (기본 private)
- `status`
- `plain_text_index`
- `source_hash` 또는 원본 버전 정보

### QTReference
- `qt_id`
- `translation_id`
- `book_id`
- `chapter_start`, `verse_start`
- `chapter_end`, `verse_end`
- 여러 참조를 허용

### Tag / QTTag
- 태그 사전 및 QT-태그 다대다 연결

### QTAnalysis
- `analysis_id`
- `qt_id`
- `provider`
- `model`
- `schema_version`
- `created_at`
- `analysis_json`
- `user_approved`
- 원본 Markdown과 별도 저장

### Hymn / HymnReference / HymnVideo
- 찬송 기본 정보
- 찬송-성경 참조 다대다 연결
- 찬송별 여러 영상 URL/ID 및 기본 영상 표시

### Storybook / StorybookItem
- 컬렉션 메타데이터
- 포함 QT와 순서
- 표지/목차/회고 콘텐츠

### QTReflection
- 기존 QT에 대한 후속 깨달음/응답/재묵상 기록
- 작성 시각과 본문을 별도로 보존

## 2. 무결성 원칙
- 외래 키 활성화
- 여러 성경 참조와 태그 지원
- QT 원본 Markdown 파일과 DB 메타데이터의 불일치 탐지
- 삭제는 기본적으로 안전한 보관/휴지통 정책 검토
- AI 분석은 독립 레코드로 저장
- 백업과 복구 절차를 테스트

## 3. 성경 식별
번역본이 달라도 책/장/절의 공통 식별자는 유지한다. 특정 번역본의 저작권/배포권 상태를 데이터셋별로 관리한다.

## 파일 분리

| 파일 | 내용 | 백업 |
|---|---|---|
| `data/content.db` | 기본 서비스 데이터: 성경 번역본·책·본문, 장별 영상(`chapter_videos`), 찬송(`hymns`, `hymn_videos`) | 제외 (다시 설치·다운로드) |
| `data/user.db` | 개인 데이터: QT 색인·태그·구절 연결, 사용자 수정분(`user_videos`, `user_hymns`, `user_hymn_videos`), 스키마 버전 | 포함 |

- 연결을 열 때 `user.db`에 `content.db`를 `content`로 ATTACH한다. 두 파일의 테이블 이름은 겹치지 않는다.
- `user_videos`는 장 단위로 기본 연결을 덮는다. `video_id`가 NULL이면 해제한 것이다. ‘기본값 복원’은 이 행을 지운다.
- `user_hymns`에 있는 찬송은 영상 목록 전체가 기본 목록을 대신한다.
- 기본 영상 목록은 `storage/default_videos.csv`로 배포하며, 파일이 바뀌면 시작할 때 `content.db`에 다시 반영한다.
- 예전 `mybible.sqlite3`는 `backups/before-split-*.sqlite3`로 복사한 뒤 분리한다.

