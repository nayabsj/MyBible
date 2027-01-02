# MyBible

개인 성경 연구용 Windows 데스크톱 앱입니다. 설계 문서는 [docs](docs/README.md)를 보세요.

## KJV 본문 추가 (대조 보기)

KJV 본문은 저장소에 들어 있지 않으므로 직접 받아 설치합니다.

1. [KJV.txt 내려받기](https://raw.githubusercontent.com/nigelmsipa/public-domain-bibles/master/KJV.txt)
   (링크를 마우스 오른쪽 버튼으로 눌러 '다른 이름으로 링크 저장'). 파일 정보: [GitHub 페이지](https://github.com/nigelmsipa/public-domain-bibles/blob/master/KJV.txt)
2. 본문 설치 메뉴는 앱에서 없앴습니다. 가족은 `설정 → 데이터 → 기본 데이터 가져오기…`로 받고, 관리자가 새 본문을 넣을 때는 `storage/bible_import.py`의 `install_kjv`를 사용합니다.
3. 본문 위의 `대조 보기` 버튼을 누르면 두 번역을 나란히 볼 수 있습니다. 대조할 한글 본문이 먼저 설치되어 있어야 합니다.

- 파일 형식: UTF-8, 한 줄에 한 절 (`Genesis 1:1<탭>본문`), 66권 전체. 다른 형식의 파일은 설치되지 않습니다.
- 판본: Pure Cambridge Edition (출처 표기: BibleProtector.com). `[ ]` 안의 단어는 번역자가 보충한 말이며 앱에서는 기울임꼴로 보입니다.
- 저작권: KJV는 대부분의 나라에서 퍼블릭 도메인이지만 영국에서는 왕실 저작권이 적용됩니다.
