"""Oneulhere: the original product and a separate course demonstration."""

import json

import streamlit as st

SITE_URL = "https://oneulhere.com/"
st.set_page_config(page_title="오늘은여기", layout="wide")


def render_original():
    # The Cloud shell and its Streamlit iframe are served from the same origin.
    # Mount the product in the shell to avoid a second frame clipping its desktop animation.
    # On a standalone Streamlit server the mount belongs to the current document.
    script = r"""
    (() => {
        const site = __SITE_URL__;
        let surface = document;
        try {
            if (window.frameElement?.title === "streamlitApp") {
                surface = window.parent.document;
            }
        } catch (error) {
            if (error.name !== "SecurityError") throw error;
        }
        if (surface.getElementById("oneulhere-original")) return;

        const style = surface.createElement("style");
        style.id = "oneulhere-original-style";
        style.textContent = `
            #oneulhere-original {
                position: fixed;
                inset: 0;
                display: block;
                width: 100%;
                height: 100dvh;
                border: 0;
                background: Canvas;
            }
            ${surface === document ? `
                [data-testid="stHeader"], [data-testid="stToolbar"],
                [data-testid="stDecoration"] { display: none !important; }
            ` : `
                button[data-testid="manage-app-button"],
                a[class*="_viewerBadge_"], div[class*="_profileContainer_"] {
                    display: none !important;
                }
            `}
        `;
        surface.head.append(style);

        const frame = surface.createElement("iframe");
        frame.id = "oneulhere-original";
        frame.title = "오늘은여기 여행 화면";
        frame.src = site;
        frame.allow = "fullscreen; geolocation; clipboard-write";
        frame.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms allow-modals allow-popups allow-popups-to-escape-sandbox allow-downloads");
        surface.body.append(frame);
    })();
    """.replace("__SITE_URL__", json.dumps(SITE_URL))
    st.html(f"<script>{script}</script>", unsafe_allow_javascript=True)


view = st.query_params.get("view")
if view == "react-check" or (view is None and (getattr(st.user, "is_logged_in", False) or "invite" in st.query_params)):
    from streamlit_inline import render_inline

    render_inline()
elif view == "course":
    from course_demo import render_course

    render_course()
else:
    render_original()
