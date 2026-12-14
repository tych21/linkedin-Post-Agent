import urllib.parse
import requests
import streamlit as st
from groq import Groq
from formatter import markdown_to_linkedin_unicode, split_long_post

st.set_page_config(page_title="LinkedIn Post Agent", page_icon="💼", layout="wide")

# --- Load Developer Secrets (End users never need API keys) ---
GROQ_API_KEY = st.secrets["GROQ_API_KEY"]
LINKEDIN_CLIENT_ID = st.secrets["LINKEDIN_CLIENT_ID"]
LINKEDIN_CLIENT_SECRET = st.secrets["LINKEDIN_CLIENT_SECRET"]
REDIRECT_URI = st.secrets["REDIRECT_URI"]  # e.g., "http://localhost:8501"

groq_client = Groq(api_key=GROQ_API_KEY)

# --- Session State Initialization ---
for key, default in {
    "access_token": None,
    "user_profile": None,
    "raw_markdown": "",
    "formatted_post": "",
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


# --- LinkedIn OAuth 2.0 Helpers ---
def get_linkedin_auth_url() -> str:
    params = {
        "response_type": "code",
        "client_id": LINKEDIN_CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "scope": "openid profile email w_member_social",
        "state": "linkedin_post_agent_auth",
    }
    return f"https://www.linkedin.com/oauth/v2/authorization?{urllib.parse.urlencode(params)}"


def exchange_code_for_token(auth_code: str) -> str | None:
    resp = requests.post(
        "https://www.linkedin.com/oauth/v2/accessToken",
        data={
            "grant_type": "authorization_code",
            "code": auth_code,
            "redirect_uri": REDIRECT_URI,
            "client_id": LINKEDIN_CLIENT_ID,
            "client_secret": LINKEDIN_CLIENT_SECRET,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=15,
    )
    if resp.status_code == 200:
        return resp.json().get("access_token")
    return None


def fetch_linkedin_profile(token: str) -> dict | None:
    resp = requests.get(
        "https://api.linkedin.com/v2/userinfo",
        headers={"Authorization": f"Bearer {token}"},
        timeout=15,
    )
    return resp.json() if resp.status_code == 200 else None


def publish_to_linkedin(token: str, author_sub: str, text: str) -> tuple[bool, str]:
    """Publishes a post directly to the authenticated user's LinkedIn feed."""
    url = "https://api.linkedin.com/rest/posts"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-Restli-Protocol-Version": "2.0.0",
        "LinkedIn-Version": "202501",
    }
    payload = {
        "author": f"urn:li:person:{author_sub}",
        "commentary": text,
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    resp = requests.post(url, json=payload, headers=headers, timeout=15)
    if resp.status_code in (200, 201):
        return True, resp.headers.get("x-restli-id", "Published")
    return False, f"{resp.status_code}: {resp.text}"


# --- Handle OAuth Callback Automatically ---
query_params = st.query_params
if "code" in query_params and not st.session_state.access_token:
    token = exchange_code_for_token(query_params["code"])
    if token:
        st.session_state.access_token = token
        st.session_state.user_profile = fetch_linkedin_profile(token)
        st.query_params.clear()
        st.rerun()

# --- Header UI ---
st.caption("PROJECT OVERVIEW")
st.title("LinkedIn Post Agent")
st.markdown(
    "Turn any topic into a ready-to-publish LinkedIn post with zero configuration, "
    "smart Unicode formatting, and direct auto-publishing."
)
st.divider()

# --- 3-Step Workflow Columns ---
step1, step2, step3 = st.columns(3)

# STEP 1: Connect Account
with step1:
    st.subheader("1. Connect Account")
    st.caption("One-click OAuth 2.0 login.")
    if st.session_state.user_profile:
        profile = st.session_state.user_profile
        st.success(f"Connected as **{profile.get('name', 'LinkedIn Member')}**")
        if st.button("Disconnect Account", use_container_width=True):
            st.session_state.access_token = None
            st.session_state.user_profile = None
            st.rerun()
    else:
        auth_url = get_linkedin_auth_url()
        st.link_button("Connect with LinkedIn", auth_url, type="primary", use_container_width=True)

# STEP 2: Generate Post via Groq
with step2:
    st.subheader("2. Generate Post")
    st.caption("Groq AI writes SEO & lead copy.")
    topic = st.text_area(
        "Topic or rough notes",
        placeholder="e.g., How AI agents are replacing manual B2B outbound workflows in 2026...",
        height=110,
    )
    tone = st.selectbox(
        "Goal & Angle",
        ["SEO & Lead Generation", "Thought Leadership", "Tactical How-To List", "Founder Story"],
    )
    if st.button("Generate Post with Groq", type="primary", use_container_width=True, disabled=not topic.strip()):
        with st.spinner("Generating high-converting LinkedIn copy..."):
            system_prompt = (
                "You are an expert LinkedIn ghostwriter specializing in SEO-rich, high-converting B2B copy. "
                "Write a structured LinkedIn post with a strong scroll-stopping hook, short readable paragraphs, "
                "**bold** key takeaways, bullet points (- ), a clear call-to-action, and 3-5 niche hashtags."
            )
            completion = groq_client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Angle: {tone}\nTopic: {topic}"},
                ],
                temperature=0.7,
            )
            st.session_state.raw_markdown = completion.choices[0].message.content
            st.session_state.formatted_post = markdown_to_linkedin_unicode(st.session_state.raw_markdown)

# STEP 3: Smart Publishing & Auto-Publish
with step3:
    st.subheader("3. Auto-Publish")
    st.caption("Direct posting to LinkedIn feed.")
    chunks = split_long_post(st.session_state.formatted_post) if st.session_state.formatted_post else []
    if chunks:
        st.info(f"Smart Formatter ready: **{len(st.session_state.formatted_post)} chars** ({len(chunks)} post part(s))")
    else:
        st.info("Generate or edit a post to preview Unicode formatting.")

    can_publish = bool(st.session_state.access_token and chunks)
    if st.button("Publish Now to LinkedIn", type="primary", use_container_width=True, disabled=not can_publish):
        sub = st.session_state.user_profile.get("sub")
        for idx, chunk in enumerate(chunks, start=1):
            ok, msg = publish_to_linkedin(st.session_state.access_token, sub, chunk)
            if ok:
                st.success(f"Part {idx}/{len(chunks)} published! (ID: `{msg}`)")
            else:
                st.error(f"Failed on part {idx}: {msg}")
                break

# --- Live Editor & LinkedIn Unicode Preview ---
if st.session_state.raw_markdown:
    st.divider()
    col_edit, col_preview = st.columns(2)
    with col_edit:
        st.markdown("**Markdown Draft (Editable)**")
        edited_md = st.text_area("Edit draft", value=st.session_state.raw_markdown, height=320, label_visibility="collapsed")
        if edited_md != st.session_state.raw_markdown:
            st.session_state.raw_markdown = edited_md
            st.session_state.formatted_post = markdown_to_linkedin_unicode(edited_md)
            st.rerun()

    with col_preview:
        st.markdown("**LinkedIn Smart Unicode Preview**")
        for i, part in enumerate(split_long_post(st.session_state.formatted_post), start=1):
            st.text_area(f"Post Part {i}", value=part, height=320, disabled=True)
