"""오늘은여기 | 스마트 관광 AI 서비스 시연 화면."""

import streamlit as st

SITE_URL = "https://oneulhere.com/"

st.set_page_config(page_title="오늘은여기 | 스마트 관광 AI", layout="wide")
st.title("오늘은여기")
st.caption("지역을 고르거나 취향으로 여행지를 찾아, 방문 순서와 이동 경로를 정리하는 국내 여행 플래너입니다.")
st.link_button("오늘은여기 새 탭에서 열기", SITE_URL)
st.caption("카카오 로그인, 내 여행 저장·동기화, 위치 사용은 새 탭에서 이용해 주세요.")
st.iframe(SITE_URL, height=880, alt="오늘은여기 여행지 추천과 코스 만들기")
