"""A Streamlit travel Q&A and monitoring demo, separate from the original app."""

import asyncio
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import gettempdir
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd
import streamlit as st

BASE = Path(__file__).resolve().parent
ORIGINAL = "https://oneulhere.com/"
KST = timezone(timedelta(hours=9))
API_TTL = timedelta(hours=1)  # Both published Oneulhere read endpoints return max-age=3600.
PUBLIC_TIMEOUT = float(os.getenv("ONEULHERE_COURSE_PUBLIC_TIMEOUT", "8"))
MODEL_TIMEOUT = float(os.getenv("ONEULHERE_COURSE_MODEL_TIMEOUT", "30"))
OPENAI_ENDPOINT = "https://api.openai.com/v1/chat/completions"


@st.cache_data(show_spinner=False)
def read_catalog():
    return json.loads((BASE / "places.json").read_text(encoding="utf-8"))


def fetch_json(url):
    headers = {"Accept": "application/json", "User-Agent": "Oneulhere-Course-Demo/1.0"}
    with urlopen(Request(url, headers=headers), timeout=PUBLIC_TIMEOUT) as response:
        return json.load(response)


def clean_places(items):
    return [
        {key: item.get(key) for key in ("contentId", "title", "addr1", "contentTypeId", "lat", "lng")}
        for item in items
        if isinstance(item, dict) and item.get("title") and item.get("contentId")
    ]


@st.cache_data(ttl=API_TTL, show_spinner=False)
def load_places(endpoint):
    places = clean_places(fetch_json(endpoint)["attractions"])
    if not places:
        raise ValueError("No places were returned")
    return places


@st.cache_data(ttl=API_TTL, show_spinner=False)
def load_weather(endpoint, current_day):
    # current_day makes the weather cache expire at a KST date boundary too.
    weather = fetch_json(endpoint)["weather"]
    if weather.get("temp") is None or not weather.get("forecastAt"):
        raise ValueError("Forecast not confirmed")
    return weather


@st.cache_data(ttl=API_TTL, show_spinner=False)
def load_backup_weather(center, current_day):
    latitude, longitude = center
    args = urlencode({"latitude": latitude, "longitude": longitude, "current": "temperature_2m",
                      "daily": "precipitation_probability_max", "timezone": "Asia/Seoul", "forecast_days": 1})
    result = fetch_json("https://api.open-meteo.com/v1/forecast?" + args)
    if result["daily"]["time"][0] != current_day or result["current"]["temperature_2m"] is None:
        raise ValueError("No verified forecast for today")
    return {"temp": result["current"]["temperature_2m"], "pop": result["daily"]["precipitation_probability_max"][0],
            "sourceLabel": "Open-Meteo 보조 예보", "forecastAt": result["current"]["time"]}


def log_observation(kind, outcome, elapsed_ms, usage=None):
    db = os.getenv("ONEULHERE_COURSE_DB", str(Path(gettempdir()) / "oneulhere-course-observation.sqlite3"))
    now = datetime.now(KST).isoformat(timespec="seconds")
    usage = usage or {}
    with sqlite3.connect(db) as conn:
        ensure_log(conn)
        conn.execute(
            "INSERT INTO observations VALUES (?, ?, ?, ?, ?, ?, ?)",
            (now, kind, outcome, elapsed_ms, usage.get("prompt_tokens"),
             usage.get("completion_tokens"), usage.get("total_tokens")),
        )


def ensure_log(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS observations (
        at TEXT NOT NULL, kind TEXT NOT NULL, outcome TEXT NOT NULL, elapsed_ms REAL NOT NULL,
        input_tokens INTEGER, output_tokens INTEGER, total_tokens INTEGER
    )""")


def read_log():
    db = os.getenv("ONEULHERE_COURSE_DB", str(Path(gettempdir()) / "oneulhere-course-observation.sqlite3"))
    with sqlite3.connect(db) as conn:
        ensure_log(conn)
        return pd.read_sql_query("SELECT * FROM observations ORDER BY at DESC", conn)


async def collect_answers(region, results):
    """Perform independent real requests concurrently and yield completed facts."""
    date_key = datetime.now(KST).date().isoformat()
    weather_url = region["endpoint"].replace("/tour/area-list/", "/weather/")

    async def lookup(kind, loader, *args):
        t0 = perf_counter()
        try:
            data = await asyncio.to_thread(loader, *args)
            status = "조회 완료"
        except (URLError, OSError, ValueError, KeyError, TypeError) as error:
            suffix = f" (HTTP {error.code})" if isinstance(error, HTTPError) else ""
            if kind == "관광지":
                data = clean_places(region["items"])
                status = ("저장본 사용" if data else "확인 불가") + suffix
            else:
                try:
                    data = await asyncio.to_thread(load_backup_weather, tuple(region["center"]), date_key)
                    status = "보조 예보 사용" + suffix
                except (URLError, OSError, ValueError, KeyError, TypeError, IndexError):
                    data = None
                    status = "확인 불가" + suffix
        observed_ms = (perf_counter() - t0) * 1000
        log_observation(kind, status, observed_ms)
        return kind, data, status

    pending = [
        asyncio.create_task(lookup("관광지", load_places, region["endpoint"])),
        asyncio.create_task(lookup("날씨", load_weather, weather_url, date_key)),
    ]
    for completed in asyncio.as_completed(pending):
        kind, data, status = await completed
        results[kind] = (data, status)
        if kind == "관광지":
            source = "TourAPI" if status == "조회 완료" else f"{region['captured_at'][:10]} 저장본"
            yield f"**관광지.** {region['name']}에서 {len(data or [])}곳을 확인했어요. ({source})\n\n"
        elif data:
            temp = data["temp"]
            summary = f"{data['label']}, " if data.get("label") else ""
            rain = f", 강수 확률 {data['pop']}%" if data.get("pop") is not None else ""
            yield f"**날씨.** {summary}{temp}°C{rain} ({data.get('sourceLabel', '기상청')})\n\n"
        else:
            yield "**날씨.** 예보를 확인하지 못했어요. 관광지 조회 결과는 볼 수 있어요.\n\n"


def model_config():
    # Deliberately opt-in. The public demo does not need credentials or any model call.
    return os.getenv("ONEULHERE_COURSE_OPENAI_KEY"), os.getenv("ONEULHERE_COURSE_OPENAI_MODEL")


def stream_model(region, results, question, key, model):
    """Use actual provider deltas and record only provider-reported usage."""
    places = results.get("관광지", ([], None))[0]
    forecast = results.get("날씨", (None, None))[0]
    context = json.dumps({"지역": region["name"], "장소": places, "예보": forecast}, ensure_ascii=False)
    payload = {"model": model, "stream": True, "stream_options": {"include_usage": True}, "messages": [
        {"role": "system", "content": "제공된 관광·날씨 자료만 보고 한국어로 답하세요. 자료에 없는 운영시간이나 이동시간은 미확인으로 표시하세요."},
        {"role": "user", "content": f"자료:\n{context}\n\n질문:\n{question}"},
    ]}
    req = Request(OPENAI_ENDPOINT, data=json.dumps(payload).encode(), method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {key}", "Accept": "text/event-stream",
    })
    t0 = perf_counter()
    usage = None
    status = "조회 완료"
    try:
        with urlopen(req, timeout=MODEL_TIMEOUT) as response:
            for packet in response:
                line = packet.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                raw = line[5:].strip()
                if raw == "[DONE]":
                    break
                event = json.loads(raw)
                if isinstance(event.get("usage"), dict):
                    usage = event["usage"]
                if event.get("error"):
                    raise ValueError("Provider did not finish the stream")
                for choice in event.get("choices", []):
                    token_text = choice.get("delta", {}).get("content")
                    if token_text:
                        yield token_text
    except (URLError, OSError, ValueError, KeyError, TypeError):
        status = "확인 불가"
        yield "\n\n모델 답변을 마치지 못했어요. 위에 확인된 관광·날씨 데이터는 그대로 볼 수 있어요."
    finally:
        log_observation("생성형 AI", status, (perf_counter() - t0) * 1000, usage)


def show_monitoring():
    st.subheader("응답 기록")
    st.caption("요청 내용이나 계정은 저장하지 않아요. 시간은 캐시 조회를 포함한 처리 시간입니다.")
    log = read_log()
    if log.empty:
        st.info("여행 정보를 조회하면 처리 시간과 결과가 여기에 쌓입니다.")
        return
    today = datetime.now(KST).date().isoformat()
    observed = log.assign(day=log["at"].str[:10])
    today_log = observed[observed["day"] == today]
    a, b, c = st.columns(3)
    a.metric("오늘 조회 작업", len(today_log))
    b.metric("미확인·대체 출처 사용", int((today_log["outcome"] != "조회 완료").sum()))
    t = today_log["total_tokens"].dropna()
    c.metric("오늘 AI 토큰", f"{int(t.sum()):,}" if len(t) else "기록 없음")
    daily = observed.groupby(["day", "kind"]).size().unstack(fill_value=0)
    st.bar_chart(daily, x_label="날짜 (KST)", y_label="처리 건수")
    report = log.round({"elapsed_ms": 1}).rename(columns={
        "at": "시간 (KST)", "kind": "처리", "outcome": "결과", "elapsed_ms": "처리 시간 (ms)",
        "input_tokens": "입력 토큰", "output_tokens": "출력 토큰", "total_tokens": "전체 토큰",
    })
    st.dataframe(report, hide_index=True)
    tokens = observed.dropna(subset=["total_tokens"])
    if not tokens.empty:
        st.bar_chart(tokens.groupby("day")[["input_tokens", "output_tokens"]].sum(), x_label="날짜 (KST)")
    else:
        st.caption("모델이 실제 사용량을 반환한 경우에만 토큰을 기록합니다.")


def render_course():
    catalog = read_catalog()
    regions = catalog["regions"]
    key, model = model_config()
    st.title("오늘은여기 · 스마트관광 수업 시연")
    st.caption("지역을 고르면 관광공사 관광지와 오늘 예보를 서로 기다리지 않고 받아옵니다.")
    a, b = st.tabs(["여행 Q&A", "조회·사용량 대시보드"])
    with a:
        code = st.selectbox("여행 지역", tuple(regions), format_func=lambda value: regions[value]["name"], key="course_region")
        region = regions[code]
        question = st.text_input("관광 질문 (선택)", placeholder="날씨를 고려해 어디를 둘러보면 좋을까요?") if key and model else None
        if st.button("이 지역의 여행 정보 확인", type="primary"):
            results = {}
            answer = st.write_stream(collect_answers(region, results))
            st.session_state["course_answer"] = (code, answer, results)
            st.session_state.pop("course_model_answer", None)
            if question and question.strip():
                st.markdown("**AI 답변**")
                st.session_state["course_model_answer"] = st.write_stream(stream_model(region, results, question.strip(), key, model))
        else:
            saved = st.session_state.get("course_answer")
            if saved and saved[0] == code:
                st.markdown(saved[1])
                model_answer = st.session_state.get("course_model_answer")
                if model_answer:
                    st.markdown(model_answer)
        saved = st.session_state.get("course_answer")
        if saved and saved[0] == code:
            places = saved[2].get("관광지", ([], None))[0]
            st.dataframe([{"장소": p["title"], "주소": p["addr1"]} for p in places], hide_index=True)
        st.caption(catalog["source"] + " · 기상청 단기예보 또는 Open-Meteo 보조 예보")
        st.link_button("원본 오늘은여기에서 코스 만들기", ORIGINAL)
    with b:
        show_monitoring()
