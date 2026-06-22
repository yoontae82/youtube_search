import os
import json
from datetime import datetime, timedelta, timezone

import requests
from flask import Flask, render_template, request, jsonify

app = Flask(__name__)

BASE_DIR = os.path.dirname(__file__)
KEY_FILE = os.path.join(BASE_DIR, "youtube_api_key.txt")

YT_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
YT_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
YT_COMMENTS_URL = "https://www.googleapis.com/youtube/v3/commentThreads"


def load_api_key():
    if os.path.exists(KEY_FILE):
        with open(KEY_FILE, "r") as f:
            return f.read().strip()
    return os.environ.get("YOUTUBE_API_KEY", "")


# 국가 -> regionCode
COUNTRY_MAP = {
    "전체": None,
    "대한민국": "KR",
    "미국": "US",
    "일본": "JP",
    "중국": "CN",
    "인도": "IN",
}

# 외 주요 20개국
EXTRA_COUNTRIES = {
    "영국": "GB", "프랑스": "FR", "독일": "DE", "브라질": "BR", "캐나다": "CA",
    "호주": "AU", "러시아": "RU", "멕시코": "MX", "인도네시아": "ID", "이탈리아": "IT",
    "스페인": "ES", "태국": "TH", "베트남": "VN", "필리핀": "PH", "터키": "TR",
    "사우디아라비아": "SA", "아르헨티나": "AR", "남아프리카공화국": "ZA", "네덜란드": "NL", "폴란드": "PL",
}

# 국가코드 -> (relevanceLanguage, 기본 검색어) : regionCode만으로는 결과가 전세계로 흩어지므로
# 언어/기본 검색어로 강하게 보정한다.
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

# 카테고리 -> 검색 키워드(근사 매핑)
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

# 업로드 시기 -> (publishedAfter일수, publishedBefore일수) 둘 다 None이면 제한없음
PERIOD_MAP = {
    "오늘": (1, None),
    "일주일이내": (7, None),
    "10일이내": (10, None),
    "한달이내": (30, None),
    "3개월이내": (90, None),
    "3개월이상": (None, 90),
}

# 영상길이 -> (최소초, 최대초)
LENGTH_MAP = {
    "1분미만": (0, 60),
    "1분~5분": (60, 300),
    "5분~10분": (300, 600),
    "10분이상": (600, None),
}

# 조회수 -> (최소, 최대) : 모두 "이상" 기준이라 최대값은 없음
VIEW_MAP = {
    "1만이상": (10_000, None),
    "10만이상": (100_000, None),
    "30만이상": (300_000, None),
    "50만이상": (500_000, None),
    "100만이상": (1_000_000, None),
    "500만이상": (5_000_000, None),
}


def parse_iso_duration(duration):
    # PT#H#M#S
    h = m = s = 0
    num = ""
    in_time = False
    for ch in duration:
        if ch == "P":
            continue
        if ch == "T":
            in_time = True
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


@app.route("/")
def index():
    return render_template(
        "index.html",
        countries=list(COUNTRY_MAP.keys()),
        extra_countries=list(EXTRA_COUNTRIES.keys()),
        categories=list(CATEGORY_KEYWORDS.keys()),
        periods=list(PERIOD_MAP.keys()),
        lengths=list(LENGTH_MAP.keys()),
        views=list(VIEW_MAP.keys()),
    )


@app.route("/search", methods=["POST"])
def search():
    api_key = load_api_key()
    if not api_key:
        return jsonify({"error": "YouTube API 키가 설정되지 않았습니다."}), 400

    data = request.json or {}
    country = data.get("country", "전체")
    extra_country = data.get("extra_country", "")
    category = data.get("category", "전체")
    period = data.get("period", "한달이내")
    length = data.get("length", "1분~5분")
    view = data.get("view", "10만이내")

    region_code = COUNTRY_MAP.get(country)
    if country == "외 주요20개국" and extra_country in EXTRA_COUNTRIES:
        region_code = EXTRA_COUNTRIES[extra_country]

    keyword = CATEGORY_KEYWORDS.get(category, "")
    lang, default_term = COUNTRY_LANG.get(region_code, (None, "video"))
    query_text = keyword if keyword else default_term

    now = datetime.now(timezone.utc)
    after_days, before_days = PERIOD_MAP.get(period, (30, None))

    # 모든 조회수 구간이 "이상"(최소값) 기준이므로 조회수 높은 순으로 가져오는 게 가장 효율적이다.
    order = "viewCount"

    base_params = {
        "key": api_key,
        "part": "snippet",
        "type": "video",
        "maxResults": 50,
        "order": order,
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
            return jsonify({"error": f"YouTube 검색 실패: {resp.text}"}), 500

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
                return jsonify({"error": f"영상 상세 조회 실패: {vresp.text}"}), 500

            for v in vresp.json().get("items", []):
                iso_duration = v.get("contentDetails", {}).get("duration")
                if not iso_duration:
                    continue  # 라이브 방송 등 길이 정보 없는 영상은 제외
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
                    "published_at": sn["publishedAt"],
                    "view_count": view_count,
                    "duration_sec": duration_sec,
                })

        if len(results) >= 50:
            results = results[:50]
            break

        page_token = sresult.get("nextPageToken")
        if not page_token:
            break

    results.sort(key=lambda r: r["view_count"], reverse=True)
    return jsonify({"results": results})


@app.route("/comments")
def comments():
    api_key = load_api_key()
    video_id = request.args.get("video_id", "")
    if not api_key or not video_id:
        return jsonify({"comments": None})

    params = {
        "key": api_key,
        "part": "snippet",
        "videoId": video_id,
        "maxResults": 5,
        "order": "relevance",
        "textFormat": "plainText",
    }
    resp = requests.get(YT_COMMENTS_URL, params=params, timeout=15)
    if resp.status_code != 200:
        return jsonify({"comments": None})  # 댓글 비활성화 등의 사유로 조회 불가

    items = []
    for item in resp.json().get("items", []):
        top = item["snippet"]["topLevelComment"]["snippet"]
        items.append({
            "author": top["authorDisplayName"],
            "text": top["textDisplay"],
            "like_count": top.get("likeCount", 0),
        })
    return jsonify({"comments": items})


if __name__ == "__main__":
    app.run(host="0.0.0.0", debug=True, port=int(os.environ.get("PORT", 5050)))
