import os
from datetime import datetime, timedelta, timezone

import requests
import streamlit as st

YT_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
YT_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
YT_COMMENTS_URL = "https://www.googleapis.com/youtube/v3/commentThreads"


def load_api_key():
    if "YOUTUBE_API_KEY" in st.secrets:
        return st.secrets["YOUTUBE_API_KEY"]
    return os.environ.get("YOUTUBE_API_KEY", "")


COUNTRY_MAP = {
    "전체": None,
    "대한민국": "KR",
    "미국": "US",
    "일본": "JP",
    "중국": "CN",
    "인도": "IN",
}

EXTRA_COUNTRIES = {
    "영국": "GB", "프랑스": "FR", "독일": "DE", "브라질": "BR", "캐나다": "CA",
    "호주": "AU", "러시아": "RU", "멕시코": "MX", "인도네시아": "ID", "이탈리아": "IT",
    "스페인": "ES", "태국": "TH", "베트남": "VN", "필리핀": "PH", "터키": "TR",
    "사우디아라비아": "SA", "아르헨티나": "AR", "남아프리카공화국": "ZA", "네덜란드": "NL", "폴란드": "PL",
}

COUNTRY_LANG = {
    "KR": ("ko", "영상"),
    "US": ("en", "video"),
    "JP": ("ja", "動画"),
    "CN": ("zh-Hans", "视频"),
    "IN": ("hi", "वीडियो"),
    "GB": ("en", "video"), "FR": ("fr", "vidéo"), "DE": ("de", "video"),
    "BR": ("pt", "vídeo"), "CA": ("en", "video"), "AU": ("en", "video"),
    "RU": ("ru", "видео"), "MX": ("es", "video"), "ID": ("id", "video"),
    "IT": ("it", "video"), "ES": ("es", "vídeo"), "TH": ("th", "วิดีโอ"),
    "VN": ("vi", "video"), "PH": ("en", "video"), "TR": ("tr", "video"),
    "SA": ("ar", "فيديو"), "AR": ("es", "video"), "ZA": ("en", "video"),
    "NL": ("nl", "video"), "PL": ("pl", "wideo"),
}

CATEGORY_KEYWORDS = {
    "전체": "",
    "정치": "정치 시사 뉴스",
    "유머": "웃긴 유머 개그",
    "스포츠": "스포츠 하이라이트 경기",
    "뉴스": "뉴스 속보",
    "시사정보": "시사 정보 이슈",
    "역사": "역사 다큐멘터리",
    "기타": "",
}

PERIOD_MAP = {
    "오늘": (1, None),
    "일주일이내": (7, None),
    "10일이내": (10, None),
    "한달이내": (30, None),
    "3개월이내": (90, None),
    "3개월이상": (None, 90),
}

LENGTH_MAP = {
    "1분미만": (0, 60),
    "1분~5분": (60, 300),
    "5분~10분": (300, 600),
    "10분이상": (600, None),
}

VIEW_MAP = {
    "1만이상": (10_000, None),
    "10만이상": (100_000, None),
    "30만이상": (300_000, None),
    "50만이상": (500_000, None),
    "100만이상": (1_000_000, None),
    "500만이상": (5_000_000, None),
}


def parse_iso_duration(duration):
    h = m = s = 0
    num = ""
    for ch in duration:
        if ch in ("P", "T"):
            continue
        if ch.isdigit():
            num += ch
            continue
        if ch == "H":
            h = int(num or 0)
        elif ch == "M":
            m = int(num or 0)
        elif ch == "S":
            s = int(num or 0)
        num = ""
    return h * 3600 + m * 60 + s


@st.cache_data(ttl=600, show_spinner=False)
def search_videos(api_key, country, extra_country, category, period, length, view):
    region_code = COUNTRY_MAP.get(country)
    if country == "외 주요20개국" and extra_country in EXTRA_COUNTRIES:
        region_code = EXTRA_COUNTRIES[extra_country]

    keyword = CATEGORY_KEYWORDS.get(category, "")
    lang, default_term = COUNTRY_LANG.get(region_code, (None, "video"))
    query_text = keyword if keyword else default_term

    now = datetime.now(timezone.utc)
    after_days, before_days = PERIOD_MAP.get(period, (30, None))

    base_params = {
        "key": api_key,
        "part": "snippet",
        "type": "video",
        "maxResults": 50,
        "order": "viewCount",
        "q": query_text,
    }
    if region_code:
        base_params["regionCode"] = region_code
    if lang:
        base_params["relevanceLanguage"] = lang
    if after_days:
        base_params["publishedAfter"] = (now - timedelta(days=after_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if before_days:
        base_params["publishedBefore"] = (now - timedelta(days=before_days)).strftime("%Y-%m-%dT%H:%M:%SZ")

    min_len, max_len = LENGTH_MAP.get(length, (0, None))
    min_view, max_view = VIEW_MAP.get(view, (0, None))

    results = []
    page_token = None
    MAX_PAGES = 3  # search.list 호출당 100유닛(일일 10,000유닛) 소모라 페이지를 과하게 돌지 않도록 제한

    for _ in range(MAX_PAGES):
        params = dict(base_params)
        if page_token:
            params["pageToken"] = page_token

        resp = requests.get(YT_SEARCH_URL, params=params, timeout=15)
        if resp.status_code != 200:
            raise RuntimeError(f"YouTube 검색 실패: {resp.text}")

        sresult = resp.json()
        items = sresult.get("items", [])
        video_ids = [it["id"]["videoId"] for it in items if it.get("id", {}).get("videoId")]

        if video_ids:
            vparams = {
                "key": api_key,
                "part": "statistics,contentDetails,snippet",
                "id": ",".join(video_ids),
            }
            vresp = requests.get(YT_VIDEOS_URL, params=vparams, timeout=15)
            if vresp.status_code != 200:
                raise RuntimeError(f"영상 상세 조회 실패: {vresp.text}")

            for v in vresp.json().get("items", []):
                iso_duration = v.get("contentDetails", {}).get("duration")
                if not iso_duration:
                    continue
                duration_sec = parse_iso_duration(iso_duration)
                view_count = int(v["statistics"].get("viewCount", 0))

                if duration_sec < min_len:
                    continue
                if max_len is not None and duration_sec >= max_len:
                    continue
                if view_count < min_view:
                    continue
                if max_view is not None and view_count > max_view:
                    continue

                sn = v["snippet"]
                results.append({
                    "video_id": v["id"],
                    "title": sn["title"],
                    "channel": sn["channelTitle"],
                    "thumbnail": sn["thumbnails"]["medium"]["url"],
                    "view_count": view_count,
                    "published_at": sn["publishedAt"][:10],
                })

        if len(results) >= 50:
            results = results[:50]
            break

        page_token = sresult.get("nextPageToken")
        if not page_token:
            break

    results.sort(key=lambda r: r["view_count"], reverse=True)
    return results


@st.cache_data(ttl=600, show_spinner=False)
def get_comments(api_key, video_id, max_results=5):
    params = {
        "key": api_key,
        "part": "snippet",
        "videoId": video_id,
        "maxResults": max_results,
        "order": "relevance",
        "textFormat": "plainText",
    }
    resp = requests.get(YT_COMMENTS_URL, params=params, timeout=15)
    if resp.status_code != 200:
        return None  # 댓글 비활성화 등의 사유로 조회 불가
    comments = []
    for item in resp.json().get("items", []):
        top = item["snippet"]["topLevelComment"]["snippet"]
        comments.append({
            "author": top["authorDisplayName"],
            "text": top["textDisplay"],
            "like_count": top.get("likeCount", 0),
        })
    return comments


st.set_page_config(page_title="콘텐츠 탐색기", layout="wide")
st.title("콘텐츠 탐색기")

api_key = load_api_key()
if not api_key:
    st.error("YouTube API 키가 설정되지 않았습니다. Streamlit Cloud의 Secrets에 YOUTUBE_API_KEY를 등록해주세요.")
    st.stop()

st.radio("플랫폼선택", ["유튜브"], horizontal=True, disabled=True)

c1, c2 = st.columns([3, 1])
with c1:
    country = st.radio("국가", list(COUNTRY_MAP.keys()) + ["외 주요20개국"], horizontal=True)
with c2:
    extra_country = ""
    if country == "외 주요20개국":
        extra_country = st.selectbox("국가 선택", list(EXTRA_COUNTRIES.keys()))

length = st.radio("영상길이", list(LENGTH_MAP.keys()), horizontal=True, index=1)
period = st.radio("업로드시기", list(PERIOD_MAP.keys()), horizontal=True, index=3)
category = st.radio("내용카테고리", list(CATEGORY_KEYWORDS.keys()), horizontal=True)
view = st.radio("조회수", list(VIEW_MAP.keys()), horizontal=True, index=1)

if st.button("조회하기", type="primary") or "results" not in st.session_state:
    with st.spinner("검색 중..."):
        try:
            st.session_state["results"] = search_videos(
                api_key, country, extra_country, category, period, length, view
            )
        except Exception as e:
            st.session_state["results"] = []
            st.error(str(e))

results = st.session_state.get("results", [])

if not results:
    st.info("조건에 맞는 영상이 없습니다.")
else:
    cols = st.columns(4)
    for i, v in enumerate(results):
        with cols[i % 4]:
            with st.popover(v["title"][:40] + ("..." if len(v["title"]) > 40 else "")):
                st.video(f"https://www.youtube.com/watch?v={v['video_id']}")
                st.markdown("**댓글**")
                comments = get_comments(api_key, v["video_id"])
                if comments is None:
                    st.caption("댓글을 가져올 수 없습니다 (댓글 비활성화된 영상일 수 있어요).")
                elif not comments:
                    st.caption("댓글이 없습니다.")
                else:
                    for c in comments:
                        st.markdown(f"**{c['author']}** (👍{c['like_count']})  \n{c['text']}")
            st.image(v["thumbnail"])
            st.caption(f"{v['channel']} · 조회수 {v['view_count']:,}회 · 업로드 {v['published_at']}")
