# MyBible 아키텍처 초안

## 1. 설계 원칙
- 기능별 모듈 분리와 계층화
- UI, 도메인 로직, 저장소, 외부 서비스 어댑터 분리
- SQLite와 Markdown을 로컬 우선 데이터 저장 기반으로 사용
- AI 공급자 종속을 방지
- AI 결과는 원본 데이터와 분리
- 추후 Android 및 동기화 기능을 추가할 수 있도록 도메인 모델을 UI와 분리

## 2. 권장 계층
1. Presentation: PySide6 화면 및 UI 상태
2. Application: 사용 사례/서비스(성경 조회, QT 저장, 검색, 찬송 연결)
3. Domain: QT, BibleReference, Hymn 등 핵심 모델과 규칙
4. Infrastructure: SQLite repository, Markdown 파일 저장, 백업, 외부 API
5. Integrations: AI provider adapter, YouTube 임베드 등

## 3. 주요 모듈 후보
- `bible`: 번역본, 책/장/절 조회, 참조 해석
- `qt`: QT 생성/수정/가져오기, Markdown 저장, 메타데이터
- `hymn`: 찬송 메타데이터 및 성경/QT 연결, 영상 링크
- `search`: 제목/본문/날짜/참조/태그 검색
- `storybook`: QT 컬렉션 및 PDF 내보내기
- `ai`: 공급자 어댑터, 표준 입력/출력 스키마, 결과 검증
- `storage`: SQLite, 파일 경로, 백업/복구
- `ui`: 메인 창, 성경 패널, QT 편집기, 플레이어

## 4. 데이터 저장 원칙
- QT 본문은 개별 Markdown 파일을 원본으로 한다.
- SQLite에는 QT ID, 경로, 날짜, 제목, 공개 범위, 태그, 성경 참조, 검색용 평문, AI 결과 참조 등을 저장한다.
- 검색용 평문은 Markdown 원본으로부터 재생성 가능해야 한다.
- AI 생성 메타데이터와 요약은 원본 본문과 분리한다.
- 파일과 DB 간 불일치 복구 전략을 설계한다.

## 5. AI 구조
- Provider Adapter를 통해 OpenAI, Gemini, Claude 등 공급자를 교체할 수 있게 한다.
- 공급자별 응답을 내부 표준 JSON 스키마로 정규화한다.
- AI 결과는 사용자가 검토·수정·승인한다.
- AI 호출 실패/시간 초과/잘못된 응답은 QT 저장을 실패시키지 않는다.
- API 키는 안전하게 보관하고 로그에 노출하지 않는다.
- 초기에는 선택적 개인 API 연결을 검토하되, 모바일 키 노출 위험을 고려한다.
- 중앙 AI Gateway는 사용자 증가, 비용 통제, 키 중앙 관리가 필요해질 때 검토한다. Gateway가 QT DB를 소유하지 않도록 한다.

## 6. 후속 확장
- 동기화/공유: 필요성이 확인된 후 Supabase 등 검토
- Android: 도메인/데이터 계약을 재사용할 수 있는 API 또는 공통 모델 검토
- Storybook PDF: ReportLab 검토
- 백업: 로컬 백업 및 Google Drive API 등 선택적 연동 검토

## 7. 주의
이 문서는 확정된 요구사항을 기반으로 한 초기 구조 제안이다. 실제 저장소 조사 후 현재 코드와 충돌하는 부분을 확인하고, 사용자 승인 없이 구조를 대규모 변경하지 않는다.
