import os
import streamlit as st
import requests

import firebase_auth

# Backend API Configuration
API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000")
REGIONS = ["서울", "부산", "인천", "대구", "대전", "광주", "울산", "제주"]
SIMULATED = "시연값"
DUST_COLORS = {"좋음": "blue", "보통": "green", "나쁨": "orange", "매우나쁨": "red"}

st.set_page_config(page_title="미세미세 - 스마트 옷차림 추천", layout="wide")

st.title("🧥 미세미세 (Smart Clothing Recommender)")
st.markdown("---")


def api(method: str, path: str, headers: dict, **kwargs):
    return requests.request(method, f"{API_BASE_URL}{path}", headers=headers, timeout=40, **kwargs)


# Sidebar: User Profile
profile, problem = None, ""
with st.sidebar:
    st.header("👤 사용자 프로필")
    if firebase_auth.API_KEY:
        user_id, headers = firebase_auth.sidebar_login()
    else:
        user_id, headers = st.text_input("사용자 ID", value="default_user"), {}

    if user_id:
        try:
            resp = api("GET", f"/users/{user_id}", headers)
            if resp.status_code == 200:
                profile = resp.json()
            elif resp.status_code == 503:
                problem = resp.json().get("detail", "접속이 차단되었습니다.")
            elif resp.status_code != 404:  # 404는 아직 프로필이 없는 것
                problem = "프로필을 불러오지 못했습니다. 다시 로그인해 주세요."
        except requests.RequestException:
            problem = "서버에 연결할 수 없습니다. 잠시 뒤 새로고침해 주세요."

    # 프로필은 로그인한 뒤에만 만들거나 고친다
    if user_id and not problem:
        # 저장된 값은 처음 한 번만 채운다. 위젯의 기본값이나 이름이 바뀌면 Streamlit이 새 위젯으로
        # 여겨, 그때 누른 저장이 사라진다.
        if st.session_state.get("form_user") != user_id or "pf_name" not in st.session_state:
            saved = profile or {"name": "", "region": REGIONS[0], "cold_sensitivity": 3, "heat_sensitivity": 3}
            st.session_state.form_user = user_id
            st.session_state.pf_name = saved["name"]
            st.session_state.pf_region = saved["region"] if saved["region"] in REGIONS else REGIONS[0]
            st.session_state.pf_cold = saved["cold_sensitivity"]
            st.session_state.pf_heat = saved["heat_sensitivity"]
        with st.form("profile"):
            if not profile:
                st.caption("먼저 프로필을 만들어 주세요.")
            name = st.text_input("이름", key="pf_name")
            region = st.selectbox("지역", REGIONS, key="pf_region")
            cold = st.slider("추위를 타는 정도", 1, 5, key="pf_cold")
            heat = st.slider("더위를 타는 정도", 1, 5, key="pf_heat")
            save = st.form_submit_button("프로필 저장")
        if save:
            body = {"name": name.strip(), "region": region, "cold_sensitivity": cold, "heat_sensitivity": heat}
            if not body["name"]:
                st.warning("이름을 입력해 주세요.")
            else:
                try:
                    if profile:
                        resp = api("PUT", f"/users/{user_id}", headers, json=body)
                    else:
                        resp = api("POST", "/users/", headers, json={"user_id": user_id, **body})
                    if resp.status_code == 200:
                        profile = resp.json()
                        st.success("저장했습니다.")
                    else:
                        st.error("저장하지 못했습니다. 잠시 뒤 다시 해 주세요.")
                except requests.RequestException:
                    st.error("서버에 연결할 수 없습니다.")

    # 후원 페이지는 새 탭에서 열린다
    st.link_button("💛 후원하기", "https://inha20.github.io/support/?from=weather")

# Main Area: Dashboard
if problem:
    st.error(problem)
    st.stop()
if not user_id:
    st.info("왼쪽에서 로그인하면 추천을 볼 수 있습니다.")
    st.stop()
if not profile:
    st.warning("왼쪽에서 프로필을 먼저 만들어 주세요.")
    st.stop()

st.info(f"선택된 지역: **{profile['region']}** | 추위 {profile['cold_sensitivity']} / 더위 {profile['heat_sensitivity']}"
        " (5에 가까울수록 많이 탑니다)")

if st.button("🔄 실시간 추천 받기"):
    try:
        rec_resp = api("GET", f"/recommend/{user_id}", headers)
    except requests.RequestException:
        rec_resp = None
    if rec_resp is None or rec_resp.status_code != 200:
        st.error("추천 데이터를 가져오지 못했습니다. 잠시 뒤 다시 눌러 주세요.")
    else:
        data = rec_resp.json()

        # Layout: Weather & Recommendation
        col1, col2 = st.columns([1, 2])

        with col1:
            st.subheader("☀️ 현재 날씨")
            w = data["weather"]
            st.metric("현재 온도", f"{w['temperature']}°C")
            st.metric("체감 온도", f"{w['feels_like']}°C")
            st.write(f"{w['description']} · 💧 습도 {w['humidity']}%")
            st.write(f"☔ 강수확률 {w['rain_prob']}% · 💨 풍속 {w['wind_speed']}m/s")
            if w["source"] == SIMULATED:
                st.warning("날씨는 시연값(임의의 숫자)입니다. 실제 날씨가 아닙니다.")
            else:
                st.caption(f"자료: 기상청 ({w['observed_at']} 관측, 강수확률은 예보)")

            st.subheader("🌫️ 미세먼지")
            d = data["dust"]
            st.markdown(f"상태: :{DUST_COLORS.get(d['status'], 'gray')}[**{d['status']}**]")
            pm10 = "–" if d["pm10"] is None else d["pm10"]
            pm25 = "–" if d["pm25"] is None else d["pm25"]
            st.write(f"PM10 {pm10}µg/m³ · PM2.5 {pm25}µg/m³")
            if d["source"] == SIMULATED:
                st.warning("미세먼지는 시연값(임의의 숫자)입니다. 실제 측정값이 아닙니다.")
            else:
                st.caption(f"자료: 에어코리아 {profile['region']} 측정소 평균 ({d['observed_at']})")

        with col2:
            st.subheader("👔 추천 옷차림")
            r = data["recommendation"]

            # Recommendation Cards
            st.success(f"**보온 지수 (CLO):** {r['warmth_score']}")

            st.markdown("#### [코디 조합]")
            if r["outer"]:
                st.info(f"🧥 **겉옷**: {r['outer']}")
            st.warning(f"👕 **상의**: {r['top']}")
            st.warning(f"👖 **하의**: {r['bottom']}")
            st.info(f"👟 **신발**: {r['shoes']}")

            if r["accessories"]:
                st.markdown(f"👓 **챙길 것**: {', '.join(r['accessories'])}")

            if r["tips"]:
                st.markdown("---")
                st.markdown("#### 💡 오늘을 위한 팁")
                for tip in r["tips"]:
                    st.write(f"- {tip}")

st.markdown("---")
st.caption("Designed with ❤️ for professional portfolio.")
