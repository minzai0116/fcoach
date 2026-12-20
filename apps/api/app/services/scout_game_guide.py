"""Source-backed answers for FC Online rules and settings."""

import re

from app.services.scout_lineup import parse_formation
from app.services.scout_notices import normalized


_NEXON = 'https://fconline.nexon.com'
_TACTICS = ('넥슨 공식 전술 가이드', 'https://fco.vod.nexoncdn.co.kr/list/2023/9/note_FCO_202307_sdkfjcv3423.html')
_TRAINING_DETAIL = ('넥슨 훈련코치 특성별 발동 조건표', f'{_NEXON}/news/notice/view?n4ArticleSN=2562')
_TRAINING_UPDATE = ('넥슨 11월 12일 정기점검 · 훈련코치 개편', f'{_NEXON}/news/notice/view?n4ArticleSN=6367')
_TRAINING_USAGE = ('넥슨 훈련코치·특성 도우미', f'{_NEXON}/datacenter/coachhelper')
_TRAINING_SLOT = ('넥슨 11~13강 훈련코치 추가 특성 안내', f'{_NEXON}/news/notice/view?n4ArticleSN=6006')
_TRAINING_TUTORIAL = ('넥슨 훈련코치 튜토리얼', f'{_NEXON}/news/guide/view?n4articlesn=156')
_FOCUSED_TRAINING = ('넥슨 강화 단계별 집중 훈련 안내', f'{_NEXON}/news/notice/view?n4ArticleSN=5511')
_HANDBOOK = ('넥슨 신규·복귀 구단주 종합 가이드', f'{_NEXON}/news/guide/view?n4articlesn=245')
_QUICK_SQUAD = ('넥슨 퀵 스쿼드 이용 가이드', f'{_NEXON}/news/guide/view?n4ArticleSN=226')
_KICK_OFF = ('넥슨 킥오프 모드 안내', f'{_NEXON}/news/notice/view?n4ArticleSN=6023')
_DECEMBER_UPDATE = ('넥슨 12월 10일 정기점검 안내', f'{_NEXON}/news/notice/view?n4ArticleSN=6419')
_TEAM_COLOR = ('넥슨 데이터센터 팀컬러별 발동 조건', f'{_NEXON}/datacenter/teamcolor')
_ACTIVE_COLOR = ('넥슨 현역 팀컬러 운영 기준', f'{_NEXON}/news/notice/view?n4ArticleSN=6327')
_ENHANCE = ('넥슨 강화 부스트 도우미 안내', f'{_NEXON}/news/guide/view?n4articlesn=21')
_ENHANCE_ODDS = ('넥슨 강화 성공·복구 확률 안내', f'{_NEXON}/news/notice/view?n4ArticleSN=5106')
_TRANSFER_FEE = ('넥슨 이적시장 수수료 할인 쿠폰 안내', f'{_NEXON}/news/guide/view?n4articlesn=95')
_MATCH_MODES = ('넥슨 공식 경기 모드 구분', 'https://open.api.nexon.com/static/fconline/meta/matchtype.json')
_MARKET_ORDERS = ('넥슨 이적시장 기준가·거래 주문 안내', f'{_NEXON}/news/notice/view?n4ArticleSN=5307')
_CONTROLS = ('넥슨 키보드·패드 기본 조작법', f'{_NEXON}/news/guide/view?n4ArticleSN=160')
_ATTRIBUTES = ('넥슨 선수 능력치 가이드', f'{_NEXON}/news/guide/view?n4ArticleSN=162')

# 별칭과 설명은 공식 조건표 및 가이드의 항목 단위로 관리한다.
_TRAINING = (
    ('티키타카 전술 이해', ('티키타카', '티키타카 패스 전술 이해'), '공을 받은 선수가 세 번째 볼 터치 전에 짧은 패스를 하면 패스 능력이 좋아져요. 로빙 패스와 볼타에는 적용되지 않는다고 안내돼 있어요.'),
    ('다이렉트 패스 전술 이해', ('다이렉트 패스',), '후방이나 중앙에서 공격 지역 쪽으로 깊게 전진 패스를 보낼 때 패스 능력을 보완해요.'),
    ('중원을 지배하라', (), '중앙 지역에서 짧은 패스를 주고받을 때 발동하며, 공식 조건표에서 MF·DF 전용으로 안내해요.'),
    ('안정적인 빌드업', (), '수비 지역에서 짧은 패스로 연결할 때 발동해요. 공식 조건표상 DF 전용이며 로빙 패스에는 적용되지 않아요.'),
    ('침착하게 골 찬스 만들기', ('침착골', '침착하게 골찬스'), '공격 지역에서 동료와 짧은 패스를 주고받는 상황이 발동 조건이에요. 짧은 패스와 박스 안 다이렉트 슛에 관련된 효과예요.'),
    ('빠른 템포 공격', ('빠템공',), '골키퍼와 일대일인 상황에서 박스 안 슈팅 능력을 보완하는 특성이에요.'),
    ('근거리 슛 향상', ('근거리 슛',), '페널티 박스 안에서 일반 슈팅을 할 때 적용된다고 안내돼 있어요.'),
    ('중거리 슛 향상', ('중거리 슛',), '공식 조건표는 페널티 박스 바깥에서 일반 슈팅이나 헤딩을 할 때 발동하는 특성으로 안내해요.'),
    ('낮은 슛 향상', ('낮은 슛',), '낮은 슈팅을 시도할 때 해당 슈팅 능력을 보완하는 특성이에요.'),
    ('감아차기 향상', ('감차 향상', '감아차기'), '감아차기를 시도할 때 해당 슈팅 능력을 보완하는 특성이에요.'),
    ('높은 크로스 향상', ('높은 크로스',), '높게 띄우는 크로스를 사용할 때 해당 크로스 능력을 보완해요.'),
    ('땅볼 크로스 향상', ('땅볼 크로스',), '땅볼 크로스를 사용할 때 해당 크로스 능력을 보완해요.'),
    ('크로스 향상', ('일반 크로스',), '일반 크로스를 올릴 때 발동해요. 높은 크로스와 땅볼 크로스에는 각각 별도의 훈련 특성이 있어요.'),
    ('로빙 쓰루 패스 향상', ('로빙 쓰루', '로빙 스루'), '띄워 보내는 스루 패스 계열을 사용할 때 해당 패스를 보완해요.'),
    ('침투 쓰루 패스 향상', ('침투 쓰루', '침투 스루'), '침투 쓰루 패스를 입력했을 때 적용돼요.'),
    ('쓰루 패스 향상', ('스루 패스 향상',), '일반 쓰루 패스를 시도할 때 적용돼요. 로빙 쓰루와 침투 쓰루는 별개의 훈련 특성이에요.'),
    ('드라이브 땅볼 패스 향상', ('드라이브 땅볼 패스',), '드라이브 땅볼 패스 조작을 했을 때 그 패스를 보완해요.'),
    ('로빙 패스 향상', ('로빙 패스',), '공을 띄워 보내는 로빙 패스 계열에 적용돼요.'),
    ('침투 요청에 즉각 반응', ('침투 요청 즉각 반응', '침즉반', '침요'), '침투를 요청했을 때 그 요청에 반응하는 동료가 이 특성을 갖고 있으면 침투 움직임이 빨라져요.'),
    ('침투 패스 후 바로 침투', ('침패침',), '침투 패스를 보낸 선수가 패스 직후 공간으로 움직이는 데 도움이 돼요.'),
    ('퍼스트 터치 후 바로 이동', ('퍼터', '퍼스트 터치', '퍼터 후 이동'), '공을 받으며 퍼스트 터치 조작을 할 때, 공이 향하는 위치로 더 빠르게 움직이도록 돕는 특성이에요. 일반적인 공 받기와 퍼스트 터치 조작은 구분돼요.'),
    ('페이스 업 드리블 향상', ('페이스업 드리블',), '페이스 업 드리블을 하는 동안 속력과 체력 소모에 영향을 줘요.'),
    ('전력 질주 숙달', ('전질숙',), '전력 질주 중 체력 소모를 줄이는 특성이에요.'),
    ('능숙한 압박', ('능압',), '수비 압박 조작 중 압박 능력을 보완해요. 사용하는 수비 방식에 따라 조작키가 달라요.'),
    ('능숙한 몸 싸움', ('능몸',), '선수끼리 붙어 밀고 당기거나 버티는 몸싸움 상황에서 적용돼요.'),
    ('스탠딩 태클 향상', ('스탠딩 태클',), '서서 하는 태클의 정확도를 보완하며, 공식 조건표에는 밀고 당기는 경합에도 영향을 준다고 안내돼요.'),
    ('슬라이딩 태클 향상', ('슬라이딩 태클',), '슬라이딩 태클을 직접 시도할 때 정확도를 보완해요.'),
    ('가로채기 노리기', ('가로채기 훈련코치',), '선수 개인 전술에서 적극적인 차단을 설정했을 때 가로채기 능력을 보완해요.'),
    ('재정비', ('재정비 코치',), '팀이 공을 빼앗긴 뒤 선수가 수비 위치로 돌아오는 데 도움이 돼요.'),
    ('역 압박', ('역압박',), '공격 지역에서 공을 뺏겼을 때 FW·MF의 압박과 몸싸움에 영향을 줘요. 다시 공을 잡으면 효과가 종료돼요.'),
    ('타겟 스트라이커 특화', ('타겟맨 특화', '타깃맨 특화'), '개인 전술을 타겟 스트라이커 계열로 부여한 상태에서 패스를 받을 때 리시브에 영향을 주는 훈련 특성이에요.'),
    ('빠른 볼 배급', ('골키퍼 빠른 배급',), '골키퍼가 공을 소유한 직후 드리븐 킥으로 공격을 전환할 때 동료와의 연결을 보완해요.'),
    ('전진 압박 이해', (), 'FW에게 개인 전술의 수비 라인 압박을 설정한 경우 공격 지역 압박을 보완해요.'),
)

_TEAM_TACTICS = (
    ('수비 깊이', ('수비 라인 높이', '수비 라인 깊이'), '수비 대형의 높이를 바꿔요. 높이면 전방 압박을 돕는 대신 뒷공간이 생기고, 낮추면 뒷공간을 줄이는 대신 공을 가진 상대에게 여유를 줄 수 있어요.'),
    ('수비 폭', ('수비 간격', '수비 너비'), '수비할 때 좌우 간격을 조절해요. 좁으면 중앙을 지키기 쉽고, 넓으면 크로스와 컷백에 대응하기 쉬워지지만 중앙 간격이 벌어질 수 있어요.'),
    ('공격 폭', ('공격 너비',), '공격 시 선수가 중앙에 모일지 측면으로 벌어질지 조절해요. 폭을 넓히면 측면 패스 경로가 늘어나고 중앙의 짧은 연결 거리는 길어질 수 있어요.'),
    ('박스 안 선수', ('박스 안쪽 선수', '박스 안 인원', '박스 침투 인원'), '크로스 상황에 상대 페널티 박스로 들어갈 인원을 조절하는 1~10 설정이에요. 공식 가이드는 4~7을 균형 범위로 보고, 8~10은 박스 지원이 늘지만 역습에 노출되기 쉽다고 설명해요.'),
    ('코너킥·프리킥 인원', ('코너킥 전술', '프리킥 전술', '코너킥 수치', '프리킥 수치'), '세트피스 때 상대 박스 안에서 공을 받을 동료의 배치를 조절해요. 크로스를 노리는 상황과 역습에 대비하는 상황에 맞춰 조정할 수 있어요.'),
    ('느린 빌드업', ('짧은 빌드업', '점유율 전술', '티키타카'), '동료가 공을 가진 선수 쪽으로 다가가 짧은 패스 선택지를 제공해요. 가까운 패스로 소유를 이어가는 플레이에 어울려요.'),
    ('긴 패스', ('롱볼 빌드업',), '전방 선수가 상대 수비 라인 뒤 공간으로 움직이는 데 초점을 둬요. 상대 라인이 높을 때 침투를 살리기 좋고, 막힌 경로로 반복하면 공을 잃기 쉬워요.'),
    ('빠른 빌드업', ('빠른 빌드 업',), '수비 포지션을 제외한 선수들이 빠르게 앞으로 지원해요. 공격 숫자는 늘지만 볼을 잃었을 때 복귀와 체력 관리가 중요해요.'),
    ('볼 터치 실수 시 압박', ('볼터치 실수 압박',), '상대가 공격 방향을 등지거나 수비 지역 측면에서 전개하거나 루즈볼이 생길 때처럼 조건이 맞을 때 압박을 시도해요.'),
    ('공 뺏긴 직후 압박', ('공 빼앗긴 직후 압박', '공 뺏긴후 압박', '게겐프레싱'), '공을 잃은 뒤 짧은 시간 동안 주변에서 공을 다시 빼앗으려는 설정이에요. 상대가 압박을 풀어내면 수비 간격이 열리고 체력도 더 소모될 수 있어요.'),
    ('지속적인 압박', ('지속 압박',), '수비 중 계속 압박을 시도하는 설정이에요. 공을 높은 위치에서 되찾을 기회가 생기지만 체력과 수비 뒷공간을 관리해야 해요.'),
    ('오프사이드 트랩', ('옵사트랩',), '수비 라인을 한 번에 올려 상대를 오프사이드 위치로 유도해요. 공식 가이드의 기본 입력은 키보드 F1, 패드 방향키 오른쪽을 두 번 누르는 방식이에요. 타이밍이 늦으면 뒷공간을 내줄 수 있어요.'),
    ('사이드라인 따라가기', ('사이드 라인 따라가기',), '측면 선수들을 터치라인 가까이 벌리는 빠른 공격 전술이에요. 공식 가이드의 기본 입력은 키보드 F7, 패드 방향키 왼쪽 후 위예요.'),
    ('스트라이커 추가', ('공격수 추가',), '센터백이나 중앙 미드필더 중 한 명이 전방으로 올라가는 빠른 공격 전술이에요. 공식 가이드의 기본 입력은 키보드 F8, 패드 방향키 왼쪽 후 아래예요.'),
    ('개인 전술', ('개인전술설정',), '팀 전술이 팀 전체의 움직임을 정한다면 개인 전술은 포지션별 역할을 지정해요. 예를 들어 윙 포워드의 자유 역할과 타겟 스트라이커, 수비형 미드필더의 수비 시 위치는 따로 설정할 수 있어요.'),
)


_TRIGGERS = re.compile(r'뭐|무슨|어떤|어떻|언제|어디|설명|알려|궁금|차이|의미|조건|효과|발동|정리|방법|조작|키|적용|한도|최대|몇|확률|뜻|란|되는지')
_PERSONAL_TACTICS = re.compile(r'fsl|랭커|내경기|내포메이션|내피드|맞춤코칭|내전술')
_ACTION = re.compile(r'추천|짜줘|짜줄|맞춰줘|찾아줘|보강|바꿔줘|찍어줘|교체')
_FULL_GAUGE_ODDS = (100, 81, 64, 50, 26, 15, 7, 5, 4, 3, 2, 1)


def _indexed(topics):
    return tuple((term, name, summary) for name, aliases, summary in topics
                 for term in {normalized(alias) for alias in (name, *aliases)})


_TRAINING_INDEX = _indexed(_TRAINING)
_TACTICS_INDEX = _indexed(_TEAM_TACTICS)
_PASS_KEY = re.compile(r'(?<![a-z])(?:zw|qw|zs|cs|s|w)(?![a-z])', re.I)


def _matching_topics(text, topics):
    matches = [(term, name, summary) for term, name, summary in topics if term in text]
    covered, results = [], {}
    for term, name, summary in sorted(matches, key=lambda hit: (-len(hit[0]), text.index(hit[0]), hit[1])):
        if any(term in previous for previous in covered):
            continue
        covered.append(term)
        results.setdefault(name, (text.index(term), summary))
    return [(name, summary) for name, (_, summary) in sorted(results.items(), key=lambda hit: hit[1][0])][:3]


def training_guide_topic(message: str) -> str | None:
    topics = _matching_topics(normalized(message), _TRAINING_INDEX)
    return topics[0][0] if len(topics) == 1 else None


def training_guide_topics(message: str) -> list[str]:
    return [name for name, _ in _matching_topics(normalized(message), _TRAINING_INDEX)]


def guide_followup(message: str, topic: str | None) -> str:
    if topic and _PASS_KEY.search(message) and re.fullmatch(
            r'(?:그럼|그러면)?(?:zw|qw|zs|cs|s|w)(?:에도|도|에|는|은)?(?:발동(?:해|돼|하나)|적용(?:돼|되나)|됨|돼|먹혀)?[?!.]*',
            normalized(message)):
        return f'{topic} 훈련코치 {message}'
    return message


def _answer(content, *sources):
    return {'answer': content, 'game_guide': True, 'sources': [{'title': title, 'url': url} for title, url in dict.fromkeys(sources)]}


def guide_answer(message: str) -> dict | None:
    text = normalized(message)
    action = _ACTION.search(text)
    question = _TRIGGERS.search(text) or '?' in message
    if '얼리크로스' in text and question and not (action or '전술' in text or '훈련코치' in text):
        return _answer('공식 기본 조작은 키보드 Q+A, 패드 LB+X예요. 일반 크로스는 A 또는 X예요. '
                       '측면 깊이 들어가기 전에 공격수가 달려드는 앞 공간으로 한 박자 빠르게 올려 보세요. '
                       '키를 바꿔 쓰면 인게임 조작 설정에 표시된 키를 따르세요.', _CONTROLS)
    if re.search(r'공(?:을)?안(?:뺏|뺐|빼앗)기|공지키기', text) and question and not action:
        return _answer('공을 소유한 상태에서 기본 공 지키기 입력은 키보드 C, 패드 LT예요. '
                       '상대와 공 사이에 몸을 두고, 붙어 들어오는 방향의 반대로 공을 돌리거나 가까운 동료에게 연결해 보세요. '
                       '직접 바꾼 키는 인게임 조작 설정에서 확인할 수 있어요.', _CONTROLS)
    if re.search(r'수비.{0,10}(?:달리기|전력질주)|달리며견제', text) and question and not action:
        return _answer('상대와 거리가 벌어졌을 때 달려서 따라가고, 가까워지면 질주를 풀어 진행 방향을 막아 보세요. '
                       '기본 입력에서 달리며 견제는 키보드 C+E, 패드 LT+RT예요. 상대가 공을 길게 터치할 때까지 '
                       '정면 태클보다 패스 길이나 안쪽 진입 경로를 먼저 좁히면 대응하기 쉬워요.', _CONTROLS)
    if '민첩' in text and '밸런스' in text and not (action or re.search(r'\d+\s*(?:강|카)', message)):
        return _answer('윙어가 공을 몰면서 짧게 방향을 바꾸는 게 중요하면 민첩성을 먼저 보세요. '
                       '몸싸움이나 태클을 버티고 턴을 이어가는 장면이 많으면 밸런스도 중요해요. '
                       '두 능력치는 역할이 달라 표시 숫자만으로 우열을 정하기 어려워요. 후보 카드가 있다면 약발·드리블·볼 컨트롤도 같이 비교해 보세요.',
                       _ATTRIBUTES)
    if re.search(r'강화.{0,8}(?:풀칸|풀게이지|재료)|(?:풀칸|풀게이지).{0,6}강화', text) and question:
        grades = [int(level) for level in re.findall(r'(?<!\d)(1[0-3]|[1-9])\s*(?:강|카|(?=\s*에서))', message)]
        odds = ''
        if len(grades) == 2 and grades[0] + 1 == grades[1] <= 13:
            odds = f'{grades[0]}→{grades[1]}강은 풀게이지 기준 1회 성공률 {_FULL_GAUGE_ODDS[grades[1] - 2]}%예요. '
        return _answer(odds + '풀칸을 채울 재료는 데이터센터 [강화 부스트 도우미]에서 대상 카드와 현재 강화, '
                       '실제로 넣을 재료를 설정해 100%가 되는지 확인할 수 있어요. 대상 OVR과 목표 등급만으로 재료 OVR 하나를 확정하기는 어려워요.',
                       _ENHANCE, _ENHANCE_ODDS)
    if re.search(r'모바일출석|pc출석|출석체크|출석여정', text) and re.search(r'모바일|pc|프리롬|출석여정', text):
        return _answer('FC 온라인 M의 [출석 체크] 메뉴에 들어가면 모바일 접속, PC에서 로그인하고 프리롬에 들어가면 PC 접속으로 인정돼요. '
                       '접속 기록 반영에는 최대 약 30분이 걸릴 수 있어요. 둘 다 달성했다면 모바일 보상부터 받으세요. '
                       '미션은 매일 0시에 초기화되고 당일 보상은 그날 받아야 해요. 빠진 날이 있어도 출석 여정 단계는 유지돼요.',
                       _DECEMBER_UPDATE)
    if re.search(r'킥오프|빠른경기', text) and re.search(r'어디|왜|사라|없어|이름|바뀌|미션|친구', text) and '퀵스쿼드' not in text:
        return _answer('12월 10일부터 기존 킥오프 모드의 이름이 빠른 경기로 바뀌었어요. 대표팀 화면의 [추천 모드]에서 빠른 경기를 찾을 수 있어요. '
                       '이름이 바뀌면서 관련 미션명·보상도 일부 변경됐고, 점검 전 완료한 관련 미션도 다시 진행해 보상을 받을 수 있어요.',
                       _DECEMBER_UPDATE)
    if '이벤트' in text and '친선' in text and re.search(r'공식경기|공경', text):
        return _answer('이벤트 미션에 공식경기 1vs1이 지정돼 있다면 공식 친선경기는 별도 모드라 그 조건을 충족하지 않아요. '
                       '친선 인정 여부는 이벤트별로 다를 수 있으니, 참여한 이벤트의 미션별 인정 경기 모드를 확인하세요.',
                       _MATCH_MODES)
    if '직접강화' in text:
        levels = [int(grade) for grade in re.findall(r'(?<!\d)(1[0-3]|[1-9])\s*(?:강|카)', message)]
        odds = ''
        if len(levels) >= 2 and 1 <= levels[0] < levels[-1] <= 13:
            rates = ' · '.join(f'{level - 1}→{level}강 {_FULL_GAUGE_ODDS[level - 2]}%'
                               for level in range(levels[0] + 1, levels[-1] + 1))
            odds = f'부스트 100%에서 단계별 1회 성공률은 {rates}예요.\n\n'
        return _answer(odds + '직접 강화와 완제품 매수를 비교할 때는 재료비와 실패 후 재도전 비용, 목표 강화 카드의 기준가를 함께 보세요. '
                       '보유 카드를 팔아 교체할 생각이라면 판매 수수료를 뺀 실수령 BP도 비교에 넣어야 해요. '
                       '확인할 카드의 시즌과 현재·목표 강화가 있으면 기준을 좁힐 수 있어요.', _ENHANCE_ODDS, _ENHANCE)
    if re.search(r'관계팀컬러|현역(?:특성)?팀컬러', text) and not re.search(r'(?<![a-z])vs(?![a-z])', message, re.I) and re.search(
            r'왜|깨|조건|인원|몇명|못받|안받|안뜨|안되|적용|발동', text):
        return _answer('현역 특성 팀컬러는 시즌별 적용 선수 목록과 발동 인원이 있어요. 같은 구단 소속이라도 '
                       '해당 연도의 현역 목록에 들어 있는지 확인해야 해요. 선수를 바꾼 뒤 보너스가 빠졌다면 '
                       '바꾼 두 선수의 자격과 교체 후 적용 인원을 비교해 보세요. 필요한 인원은 확인할 팀컬러의 공식 항목에서 볼 수 있어요. '
                       '팀컬러 이름과 교체 전후 선수를 알려주면 어느 조건을 볼지 짚어드릴게요.', _TEAM_COLOR, _ACTIVE_COLOR)
    if '백금' in text and '신규특성' in text and re.search(r'아이콘|팀|금카|몇개|개수|슬롯', text) and not re.search(
            r'(?<![a-z])vs(?![a-z])|훈련코치|언제|패치', message, re.I):
        return _answer('금카(8강)부터 신규 특성 슬롯 한 칸이 열려요. 필요한 신규 특성 두 개를 동시에 쓰려면 카드에 '
                       '적어도 하나가 고유 특성으로 붙어 있어야 해요. 백금(11~13강)에서 열리는 추가 슬롯은 훈련코치 특성용이에요. '
                       '팀을 짤 때는 포지션별로 필요한 고유 특성·급여·능력치·시세를 함께 비교해 보세요.',
                       _FOCUSED_TRAINING, _TRAINING_SLOT)
    if '집중훈련' in text and not re.search(r'패치|업데이트|정기점검|\bvs\b', message, re.I):
        description = '집중 훈련은 선택한 세부 능력치를 각각 2씩 올려요. 최대 5개까지 고를 수 있고, 11강부터는 최대 6개예요.'
        if re.search(r'키퍼|골키퍼|(?<![a-z])gk(?![a-z])', text):
            description += '\n\n선방이 고민이면 GK 반응속도와 다이빙부터 비교해 보세요. 키퍼를 자주 전진시켜 공을 먼저 잡는 플레이라면 속력과 가속력도 후보로 볼 만해요.'
        elif re.search(r'홀란|원톱|스트라이커|격수|공격수', text) and question:
            description += '\n\n홀란처럼 박스에서 마무리하는 원톱이라면 골 결정력·침착성을 먼저 보세요. 침투 위주면 가속력·위치 선정, 크로스 위주면 헤더·점프를 우선하세요. 이미 찍은 항목을 제외하고 플레이에 맞는 항목을 고르면 돼요.'
        return _answer(description, _FOCUSED_TRAINING)
    if '퀵스쿼드' in text and not re.search(r'패치|업데이트|정기점검', text) and (
            question or re.search(r'사용|변경|안돼|안되|어케|쓰는법|쓰나요|가능', text)):
        return _answer(
            '친선에서도 퀵 스쿼드를 쓸 수 있어요. 경기 모드를 먼저 고르고, 그 모드에서 사용 가능한 퀵 스쿼드를 선택하세요. '
            '선택이 안 되면 스쿼드별 이용 가능 모드, 사용 기간, 일일 횟수를 먼저 확인해 보세요.\n\n'
            '퀵 스쿼드에서는 포메이션과 선수 위치, 제공된 선수의 획득 특성을 바꿀 수 있어요. 팀·개인 전술과 훈련코치는 변경할 수 없어요. '
            '친구와 특정 국가대표 팀을 써 보고 싶다면 빠른 경기(기존 킥오프)에서 초대 코드로 1대1을 할 수 있어요.',
            _QUICK_SQUAD, _KICK_OFF,
        )
    training = _matching_topics(text, _TRAINING_INDEX)
    if training and training[0][0] == '티키타카 전술 이해' and (key := _PASS_KEY.search(message)):
        command = key[0].upper()
        if command == 'QW':
            detail = 'QW는 로빙 쓰루 패스여서 티키타카 전술 이해의 적용 범위에서 제외돼요.'
        else:
            action_name = {'ZW': '침투 쓰루 패스', 'W': '쓰루 패스', 'ZS': '드라이브 땅볼 패스',
                           'CS': '플레어 패스', 'S': '짧은 패스'}[command]
            detail = f'{command} {action_name}도 땅볼 패스로 연결하면 적용돼요. 공을 받은 선수가 세 번째 볼 터치 전에 패스해야 해요.'
        return _answer(detail + ' 로빙 패스와 볼타에는 적용되지 않아요.', _TRAINING_DETAIL, _CONTROLS)
    if re.search(r'훈련(?:코치|특성)|코치특성', text):
        if re.search(r'1[1-3](?:강|카)|백금', text) and re.search(r'추가|슬롯|몇|중복|장착', text):
            return _answer('11~13강 선수는 선수 정보의 획득 특성 메뉴에서 훈련코치 특성 한 개를 추가할 수 있어요. 이미 장착된 동일 훈련 특성은 중복 장착할 수 없고, 추가 슬롯의 적용 상한은 특성별 한도 안에서 최대 8레벨이에요.', _TRAINING_SLOT)
        system_change = re.search(r'모집|채용|레벨업|성장|정기점검|개편|패치|업데이트', text)
        if system_change and not training and not re.search(r'(?<!\d)(?:[1-9]|10|12)월', text):
            return _answer('2026년 11월 12일 공지 기준, 모집으로 최대 10성 훈련코치를 얻을 수 있고 훈련 특성 레벨업은 실패 없이 진행돼요. 코치 등급이 높아도 일반 훈련 특성의 일반 성장 상한은 5성이에요.', _TRAINING_UPDATE)
    explicit_training = bool(re.search(r'훈련(?:코치|특성)|코치특성|코치의효과|코치추천|코치효과|코치발동', text))
    specific = re.search(r'전술이해|향상|특화|숙달|능압|능몸|침패침|침즉반|전질숙|빠템공|침착골|퍼터|발동|효과', text)
    explicit_card_comparison = re.search(r'\bvs\b', message, re.I) and re.search(r'\d+(?:강|카)|금카', text)
    if explicit_card_comparison:
        return None
    if explicit_training or (training and specific and question and not action and not re.search(r'패치|정기점검|업데이트', text)):
        if training:
            lines = [f'{name}\n{summary}' for name, summary in training]
            sources = [_TRAINING_DETAIL]
            if any(name == '티키타카 전술 이해' for name, _ in training):
                lines.append('빠르게 짧은 패스를 돌리는 플레이에 어울려요. 11월 12일 공지에서는 일반 훈련 특성으로 분류돼요.')
                sources.append(_TRAINING_UPDATE)
            if action:
                lines.append('포지션별로 실제 사용 빈도를 비교하고 싶다면 넥슨 훈련코치·특성 도우미에서 해당 자리를 확인할 수 있어요.')
                sources.append(_TRAINING_USAGE)
            return _answer('\n\n'.join(lines), *sources)
        if re.search(r'장착|교체|등록|어디|메뉴', text):
            return _answer('인게임 훈련코치 메뉴에서 훈련코치 관리 화면을 열어 보세요. 장착하거나 변경할 선수와 보유 훈련코치를 선택할 수 있어요. 조작 순서는 공식 튜토리얼에서 확인할 수 있어요.', _TRAINING_TUTORIAL, _TRAINING_UPDATE)
        if '크로스' in text:
            return _answer('일반 크로스를 자주 올리면 ‘크로스 향상’, 높게 띄우는 크로스는 ‘높은 크로스 향상’, 땅볼 크로스는 ‘땅볼 크로스 향상’을 확인하세요. 실제로 가장 많이 입력하는 크로스 종류에 맞추면 돼요.', _TRAINING_DETAIL, _TRAINING_USAGE)
        if action or re.search(r'인기|픽률|조합|어떤코치', text):
            return _answer('자주 쓰는 플레이부터 정해 보세요. 측면에서 일반 크로스를 자주 올리면 ‘크로스 향상’, 짧은 패스를 빠르게 돌리면 ‘티키타카 전술 이해’, 수비 복귀가 중요하면 ‘재정비’가 후보예요. 자주 쓰는 포지션과 플레이를 알려주면 관련 효과를 더 구체적으로 설명할게요.', _TRAINING_DETAIL, _TRAINING_USAGE)
        if re.search(r'효과|발동|특성이름', text) and not re.search(r'훈련코치(?:효과|특성)이?뭐', text):
            return _answer('효과나 발동 조건을 확인하려면 훈련 특성 이름을 알려주세요. 예를 들어 “재정비 효과”나 “티키타카 훈련코치 발동 조건”을 물어볼 수 있어요.', _TRAINING_DETAIL)
        return _answer('훈련코치는 선수에게 상황별 훈련 특성을 부여해요. 짧은 패스, 태클, 침투처럼 효과가 적용되는 행동이 특성마다 달라서 실제로 자주 하는 플레이에 맞춰 고르는 게 좋아요. 구체적인 특성 이름을 알려주면 효과와 발동 조건을 찾아드릴게요.', _TRAINING_DETAIL, _TRAINING_USAGE)

    if _PERSONAL_TACTICS.search(text) or action or not question or re.search(r'패치|업데이트|정기점검', text):
        return None
    tactics = _matching_topics(text, _TACTICS_INDEX)
    if tactics and ('전술' in text or re.search(r'공격폭|수비폭|수비깊이|수비라인|박스안|빌드업|압박|사이드라인|스트라이커추가|오프사이드트랩|옵사트랩|코너킥수치|프리킥수치', text)):
        return _answer('\n\n'.join(f'{name}\n{summary}' for name, summary in tactics), _TACTICS)
    if re.search(r'팀전술|전술가이드|빌드업종류', text):
        return _answer('팀 전술은 수비 스타일·수비 폭과 깊이·빌드업·공격 폭·박스 안 지원 등을 설정해요. 가까운 패스는 느린 빌드업, 뒷공간 활용은 긴 패스, 여러 선수의 빠른 전진은 빠른 빌드업이 출발점이에요. 궁금한 설정 이름을 적으면 각각의 움직임을 설명할게요.', _TACTICS)
    if re.search(r'팀컬러|팀케미|팀캐미', text) and not parse_formation(message) and not re.search(
            r'내(?:가|팀|스쿼드|선수|공격진|피드)|지금쓰는|현재(?:팀|스쿼드)|누구', text):
        return _answer('팀컬러는 특정 조건을 만족하는 선수 조합에 능력치 효과를 주는 시스템이에요. 소속 팀컬러는 구단·국가 등의 소속, 특성 팀컬러는 지정된 조합, 강화 팀컬러는 강화 등급 조건을 봐요. 필요한 인원과 효과는 확인하려는 팀컬러의 공식 항목에서 볼 수 있어요.', _HANDBOOK, _TEAM_COLOR)
    if '강화' in text and '복구' in text:
        return _answer('강화 실패 후 복구 확률은 강화 대상과 동일한 선수를 재료로 사용했는지에 따라 다른 표가 적용돼요. 부스트 게이지는 복구 확률에 영향을 주지 않아요. 공지에서 현재 등급과 재료 조건에 해당하는 표를 확인하세요.', _ENHANCE_ODDS)
    if '강화' in text and '크리티컬' in text:
        return _answer('공식 확률 안내에서 크리티컬 강화는 1~4강 카드에서 동일 선수를 재료로 넣고 강화에 성공한 경우에 적용돼요. 공지의 크리티컬 확률은 강화에 성공한 시도 중 두 단계가 오를 확률이에요.', _ENHANCE_ODDS)
    if '확률' in text and ('강화' in text or re.search(r'\d+(?:강|카)', text)):
        grades = [int(grade) for grade in re.findall(r'(\d+)(?:강|카)', text)]
        if grades and 2 <= grades[-1] <= 13 and (len(grades) == 1 or len(grades) == 2 and grades[0] + 1 == grades[1]):
            target = grades[-1]
            rate = _FULL_GAUGE_ODDS[target - 2]
            gauge_match = re.search(r'(?:게이지|부스트)\s*(\d{1,3}(?:\.\d+)?)\s*%', message)
            gauge = float(gauge_match[1]) if gauge_match else None
            detail = (f'부스트 게이지가 {gauge:g}%이면 성공 확률은 {rate * gauge / 100:g}%예요.' if gauge is not None and 0 <= gauge <= 100
                      else '게이지가 덜 차면 이 기본 확률에 게이지 비율을 곱해요.')
            return _answer(f'{target - 1}강에서 {target}강으로 올릴 때, 부스트 게이지 100% 기준 성공 확률은 {rate}%예요. {detail}', _ENHANCE_ODDS, _ENHANCE)
        return _answer('강화 성공률은 등급별 기본 확률에 부스트 게이지 비율을 곱해 계산해요. 올리려는 강화 단계나 시작·목표 단계를 알려주세요.', _ENHANCE_ODDS)
    if re.search(r'강화부스트|강화실패|강화확정성공권|강화등급보호', text):
        return _answer('선수 강화는 재료 카드를 넣어 부스트를 채운 뒤 시도해요. 일반 강화는 단계별 성공률이 적용되고, 강화 확정 성공권은 사용 가능한 구간에서 부스트를 모두 채운 상태로 쓰면 성공해요. 실패 후 복구 확률도 공식 공지에서 확인할 수 있어요.', _HANDBOOK, _ENHANCE_ODDS)
    market_limit = re.search(r'(하한|상한)(?:가)?(?:에|이)?(?:쌓|매물)', text)
    if market_limit and not re.search(r'\bvs\b', message, re.I):
        limit = market_limit[1]
        order = '판매' if limit == '하한' else '구매'
        return _answer(f'“{limit}이 쌓였다”는 말은 보통 {limit}가에 {order} 주문이 많이 대기 중이라는 뜻이에요. '
                       '인게임 이적시장에서 같은 시즌·강화의 구매·판매 주문과 최근 거래가를 함께 확인하세요. '
                       '특정 카드에서 주문이 갑자기 늘어난 이유를 판단하려면 그 카드의 거래와 주문 내역이 필요해요.', _MARKET_ORDERS)
    if re.search(r'이적시장|수수료쿠폰|즉시판매|즉시구매', text) and not re.search(r'시세|지금가격|얼마', text):
        if '수수료' in text or '쿠폰' in text:
            return _answer('수수료 할인 쿠폰은 이적시장 판매 대금을 받을 때 적용할 수 있어요. 사용할 수 있는 쿠폰과 할인 적용 후 실수령 BP는 대금 수령 화면에서 확인하세요.', _TRANSFER_FEE)
        return _answer('이적시장은 BP로 선수 카드를 거래하는 곳이에요. 선수를 검색해 구매하거나 보유 선수를 판매 등록할 수 있고, 즉시 매매 지원은 대상 조건을 충족할 때 이용할 수 있어요.', _HANDBOOK)
    if re.search(r'감독모드|볼타라이브|공식경기1vs1|경기모드|클럽하우스|전술훈련|미션허브', text):
        if re.search(r'클럽하우스|전술훈련', text):
            return _answer('전술 훈련은 클럽 하우스에서 전술과 선수 움직임을 시험해 볼 수 있는 콘텐츠예요. 공식 종합 가이드에 따르면 클럽에 가입하지 않아도 이용할 수 있어요.', _HANDBOOK)
        if '미션허브' in text:
            return _answer('미션 허브는 일간·주간 미션 진행도와 보상을 한곳에서 확인하는 메뉴예요.', _HANDBOOK)
        return _answer('공식경기 1대1은 선수를 직접 조작해 순위를 경쟁하고, 공식경기 감독모드는 AI가 경기를 진행해 스쿼드와 전술로 순위를 경쟁해요. 볼타 라이브는 한 선수를 맡아 4대4로 경기하는 풋살 모드예요.', _HANDBOOK)
    return None
