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
