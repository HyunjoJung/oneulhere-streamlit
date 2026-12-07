"""오늘은여기 웹 화면을 Streamlit에서 전체화면으로 표시합니다."""

import streamlit as st

SITE_URL = "https://oneulhere.com/"

st.set_page_config(page_title="오늘은여기", layout="wide")
st.html("""
<style>
[data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stDecoration"] {
    display: none !important;
}
[data-testid="stMain"] {
    overflow: hidden !important;
}
[data-testid="stMainBlockContainer"] {
    margin: 0 !important;
    padding: 0 !important;
    max-width: none !important;
}
iframe[data-testid="stIFrame"] {
    position: fixed;
    inset: 0;
    display: block;
    width: 100vw !important;
    height: 100dvh !important;
    margin: 0;
    border: 0;
}
</style>
<script>
(() => {
    // Customize only the same-origin Cloud shell around this app.
    // The Cloud badge lives outside the Streamlit app's own stylesheet.
    try {
        if (window.frameElement?.title !== "streamlitApp") return;
        const shell = window.parent.document;
        if (shell.getElementById("oneulhere-cloud-chrome")) return;

        const style = shell.createElement("style");
        style.id = "oneulhere-cloud-chrome";
        style.textContent = `
            button[data-testid="manage-app-button"],
            a[class*="_viewerBadge_"],
            div[class*="_profileContainer_"] {
                display: none !important;
            }
        `;
        shell.head.append(style);
    } catch (error) {
        // Other hosts may isolate their outer page. Leave it untouched.
        if (error.name !== "SecurityError") throw error;
    }
})();
</script>
""", unsafe_allow_javascript=True)
st.iframe(SITE_URL, height="stretch", alt="오늘은여기 여행 화면")

