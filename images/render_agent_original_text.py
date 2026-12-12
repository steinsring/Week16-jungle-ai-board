"""Replace only text rectangles of the first Agent PNG; preserve every other pixel."""
from pathlib import Path
from functools import lru_cache
import shutil
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

SOURCE = Path(r'C:\Users\jm\.codex\generated_images\01a25ec2-f849-72f2-b2ea-e0f89ba1760c\exec-091b0731-d8b1-412c-a8ea-49854dc9f074.png')
FONT = r'C:\Windows\Fonts\NotoSansKR-VF.ttf'
NAVY = '#10213C'
RED = '#C8271C'
# Exact visible labels from the first Agent image; no diagram or content changes.
# rect: x0,y0,x1,y1; size and weight approximate that image's existing typography.
LABELS = [
 ((25,8,478,37),'Agent · 요청에 따라 도구를 선택하고 실행',23,750,NAVY),
 ((165,66,340,101),'사용자 · 화면',30,750,NAVY),
 ((686,66,966,102),'내 Python 프로그램',29,750,NAVY),
 ((1343,66,1480,102),'라온 LLM',30,750,NAVY),
 ((48,165,255,224),'이 질문,\n새 글로 올려도 될까?',21,750,NAVY),
 ((125,248,172,273),'예시',20,550,NAVY),
 ((310,170,445,219),'POST\n/api/agent/run',17,650,NAVY),
 ((581,138,866,167),'입력 검증 · 요청 유형 분류',23,750,NAVY),
 ((575,173,873,198),'action·키워드 우선 · 모호하면 LLM',20,550,NAVY),
 ((518,210,603,257),'게시판\n질문 답변',19,750,NAVY),
 ((650,210,707,257),'중복 글\n확인',19,750,NAVY),
 ((763,210,823,257),'글쓰기\n보조',19,750,NAVY),
 ((875,210,920,257),'댓글\n요약',19,750,NAVY),
 ((612,266,831,289),'services/agent_service.py',18,500,NAVY),
 ((1030,174,1168,250),'사용자 요청 +\n도구 설명 +\n지금까지 결과',19,650,NAVY),
 ((1305,166,1424,195),'LLM 판단',25,750,NAVY),
 ((1308,207,1436,257),'도구 선택 /\n최종 답변',21,750,NAVY),
 ((1007,312,1151,337),'도구 이름 + 인자',20,650,NAVY),
 ((577,378,715,405),'중복 호출 검사',21,750,NAVY),
 ((755,361,906,383),'같은 도구·같은 인자',16,650,NAVY),
 ((948,380,1058,405),'재실행 차단',19,700,NAVY),
 ((1159,373,1249,413),'오류 결과\n(중복 호출)',16,650,NAVY),
 ((684,429,723,452),'아님',18,650,NAVY),
 ((578,466,770,492),'Python이 도구 실행',21,750,NAVY),
 ((717,517,880,543),'사용 가능한 도구',21,750,NAVY),
 ((530,577,639,603),'rag_search',21,700,NAVY),
 ((849,574,940,598),'MCP 도구',21,750,NAVY),
 ((763,601,1024,616),'search_posts · get_post · suggest_tags',13,600,NAVY),
 ((515,642,656,661),'retrieve_chunks()',17,650,NAVY),
 ((529,673,640,695),'로컬 벡터 검색',16,650,NAVY),
 ((829,639,962,658),'handle_request()',16,650,NAVY),
 ((810,679,955,699),'execute_tool()',16,650,NAVY),
 ((795,705,1035,725),'같은 프로세스에서 직접 호출',16,650,NAVY),
 ((1079,686,1151,706),'tool_logs',14,650,NAVY),
 ((1295,450,1456,505),'도구 호출 라운드\n최대 5회',22,750,RED),
 ((1262,590,1392,658),'한도 도달 →\n추가 도구 없이\n최종 정리',18,650,NAVY),
 ((1250,747,1381,788),'결과를 전달하고\n다음 행동 판단',17,650,NAVY),
 ((675,753,821,776),'실행 결과 / 오류',20,750,NAVY),
 ((640,804,875,828),'필수 도구 누락 시 보완 실행',21,750,NAVY),
 ((626,831,886,852),'요약: get_post / 초안: 검색·상세·태그',16,500,NAVY),
 ((600,875,912,901),'최종 결과 구성 (구조화된 응답 생성)',20,750,NAVY),
 ((576,901,945,919),'답변 · 요청 유형 · 사용 도구 · 관련 게시글 · 중복 판단',15,550,NAVY),
 ((65,878,369,932),'답변 · 요청 유형 · 사용 도구 ·\n관련 게시글',23,750,NAVY),
 ((61,935,373,955),'초안 점검: 중복 판단 · 개선 제목 · 추천 태그',15,550,NAVY),
 ((130,966,300,989),'도구 실패 이유도 표시',18,700,RED),
 ((643,964,897,988),'MongoDB · agent_logs',22,750,NAVY),
 ((615,989,899,1007),'요청 · 사용 도구 · 단계 · 최종 답변 · 상태',15,550,NAVY),
]


@lru_cache(None)
def font(size, weight):
    f = ImageFont.truetype(FONT, round(size*4))
    f.set_variation_by_axes([weight])
    return f


original = Image.open(SOURCE).convert('RGB')
before = np.asarray(original).copy()
after = before.copy()
allowed = np.zeros(before.shape[:2], dtype=bool)
fitted = []

for rect, value, size, weight, color in LABELS:
    x0,y0,x1,y1 = rect
    allowed[y0:y1,x0:x1] = True
    # Remove the text ink only, keeping borders/background in the rectangle.
    region_pixels=before[y0:y1,x0:x1]
    r,g,b=region_pixels[:,:,0],region_pixels[:,:,1],region_pixels[:,:,2]
    backgrounds=[]
    for pixels in region_pixels:
        brightness=pixels.astype(float).mean(axis=1)
        backgrounds.append(np.median(pixels[brightness>=np.quantile(brightness,.70)],axis=0))
    backgrounds=np.asarray(backgrounds)
    deviation=np.max(np.abs(region_pixels.astype(float)-backgrounds[:,None,:]),axis=2)
    if color == RED:
        ink=(r.astype(int)>g.astype(int)+20)&(deviation>8)
    else:
        ink=((b.astype(int)>=r.astype(int))|((r<180)&(g<190)))&(deviation>8)
    # Fill the tight label interior to remove antialiasing/shadow remnants too.
    # Preserve coral outline pixels if a rounded bubble curves into its label area.
    ink=np.ones(ink.shape,dtype=bool)
    if color != RED:
        coral_outline=(r>220)&(g<170)&(b<170)
        ink[coral_outline]=False
    for row,y in enumerate(range(y0,y1)):
        after[y,x0:x1][ink[row]]=np.round(backgrounds[row]).astype(np.uint8)

    patch = Image.new('RGBA', ((x1-x0)*4,(y1-y0)*4))
    pd = ImageDraw.Draw(patch)
    lines=value.split('\n')
    chosen=size
    while True:
        f=font(chosen,weight)
        spacing=chosen*1.23*4
        bounds=[f.getbbox(line) for line in lines]
        text_width=max(f.getlength(line) for line in lines)
        text_height=max(b[3]-b[1] for b in bounds)+(len(lines)-1)*spacing
        if text_width <= patch.width-4 and text_height <= patch.height-4:
            break
        chosen-=.25
        if chosen < size-2.5:
            raise ValueError(f'Original-size fit needs attention: {value!r}, {rect}')
    center_y=(patch.height-(len(lines)-1)*spacing)/2
    for i,line in enumerate(lines):
        pd.text((patch.width/2,center_y+i*spacing),line,font=f,fill=color,anchor='mm')
    rendered=patch.resize((x1-x0,y1-y0),Image.Resampling.LANCZOS)
    region=Image.fromarray(after[y0:y1,x0:x1])
    region.paste(rendered,(0,0),rendered)
    after[y0:y1,x0:x1]=np.asarray(region)
    fitted.append((value,chosen))

assert not np.any(before[~allowed] != after[~allowed]), 'Pixels outside text regions changed'
destination=Path(__file__).resolve().parent/'agent-original-font-rendered.png'
Image.fromarray(after).save(destination,dpi=(192,192))
print(destination)
print(f'{original.width}x{original.height}; {len(LABELS)} text regions; all pixels outside regions identical')
print('Font: Noto Sans KR, original layout and connectors unchanged')
for value,chosen in fitted:
    if chosen != next(row[2] for row in LABELS if row[1] == value):
        print(f'Font fitted to original area: {value!r}: {chosen}')
