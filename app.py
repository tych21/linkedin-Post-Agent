import re
import urllib.parse
import requests
import streamlit as st
from groq import Groq

st.set_page_config(page_title="LinkedIn Post Agent", page_icon="💼", layout="centered")

# --- UNICODE FORMATTING & AUTO-SPLITTER ---
BOLD_UPPER = str.maketrans(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "𝗔𝗕𝗖𝗗𝗘𝗙𝗚𝗛𝗜𝗝𝗞𝗟𝗠𝗡𝗢𝗣𝗤𝗥𝗦𝗧𝗨𝗩𝗪𝗫𝗬𝗭",
)
BOLD_LOWER = str.maketrans(
    "abcdefghijklmnopqrstuvwxyz",
    "𝗮𝗯𝗰𝗱𝗲𝗳𝗴𝗵𝗶𝗷𝗸𝗹𝗺𝗻𝗼𝗽𝗾𝗿𝘀𝘁𝘂𝘃𝘄𝘅𝘆𝘇",
)
BOLD_DIGITS = str.maketrans("0123456789", "𝟬𝟭𝟮𝟯𝟰𝟱𝟲𝟳𝟴𝟵")


def to_unicode_bold(text: str) -> str:
    return text.translate(BOLD_UPPER).translate(BOLD_LOWER).translate(BOLD_DIGITS)


def format_for_linkedin(md_text: str) -> str:
    formatted = re.sub(
        r"\*\*(.+?)\*\*",
        lambda m: to_unicode_bold(m.group(1)),
        md_text,
    )
    formatted = re.sub(r"^\s*[-*]\s+", "• ", formatted, flags=re.MULTILINE)
    return formatted.strip()


def split_long_post(text: str, max_chars: int = 2900) -> list[str]:
    if len(text) <= max_chars:
        return [text]

    paragraphs = text.split("\n\n")
    chunks, current = [], ""

    for para in paragraphs:
        if len(current) + len(para) + 2 <= max_chars:
            current = f"{current}\n\n{para}".strip()
        else:
            if current:
                chunks.append(current)
            current = para
    if current:
        chunks.append(current)

    total = len(chunks)
    return [f"{chunk}\n\n({i}/{total})" for i, chunk in enumerate(chunks, 1)]


# --- SESSION STATE ---
for key, default in {
    "access_token": None,
    "user_urn": None,
    "user_name": None,
    "raw_post": "",
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


def get_secret(name: str, default: str = "") -> str:
    try:
        return st.secrets[name]
    except Exception:
        return default


# --- OAUTH 2.0 CALLBACK HANDLER ---
query_params = st.query_params
if "code" in query_params and not st.session_state.access_token:
    auth_code = query_params["code"]
    token_res = requests.post(
        "https://www.linkedin.com/oauth/v2/accessToken",
        data={
            "grant_type": "authorization_code",
            "code": auth_code,
            "redirect_uri": get_secret("REDIRECT_URI", "http://localhost:8501"),
            "client_id": get_secret("LINKEDIN_CLIENT_ID"),
            "client_secret": get_secret("LINKEDIN_CLIENT_SECRET"),
        },
        timeout=10,
    ).json()

    if "access_token" in token_res:
        st.session_state.access_token = token_res["access_token"]
        profile = requests.get(
            "https://api.linkedin.com/v2/userinfo",
            headers={"Authorization": f"Bearer {st.session_state.access_token}"},
            timeout=10,
        ).json()
        st.session_state.user_urn = f"urn:li:person:{profile.get('sub')}"
        st.session_state.user_name = profile.get("name", "LinkedIn Member")
        st.query_params.clear()
        st.rerun()

# --- UI HEADER ---
st.caption("PROJECT OVERVIEW")
st.title("LinkedIn Post Agent")
st.markdown("Turn any topic into a formatted, ready-to-publish LinkedIn post.")

# --- STEP 1: CONNECT ACCOUNT ---
st.subheader("1. Connect Account")
if st.session_state.access_token:
    col1, col2 = st.columns([4, 1])
    col1.success(f"Connected as **{st.session_state.user_name}**")
    if col2.button("Disconnect"):
        st.session_state.access_token = None
        st.session_state.user_urn = None
        st.rerun()
else:
    client_id = get_secret("LINKEDIN_CLIENT_ID")
    redirect_uri = get_secret("REDIRECT_URI", "http://localhost:8501")
    if client_id:
        params = urllib.parse.urlencode({
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": "openid profile email w_member_social",
        })
        auth_url = f"https://www.linkedin.com/oauth/v2/authorization?{params}"
        st.link_button("Connect with LinkedIn (OAuth 2.0)", auth_url, type="primary")
    else:
        st.warning("Add `LINKEDIN_CLIENT_ID`, `LINKEDIN_CLIENT_SECRET`, and `REDIRECT_URI` to `.streamlit/secrets.toml` to enable LinkedIn login.")

# --- STEP 2: GENERATE POST ---
st.subheader("2. Generate Post")
topic = st.text_input("Topic or rough idea", placeholder="e.g., Why RAG pipelines fail in production")
goal = st.selectbox("Copy Style", ["SEO & Lead Copy", "Thought Leadership", "Tactical Playbook", "Founder Story"])

if st.button("Generate with Groq AI", disabled=not topic):
    groq_key = get_secret("GROQ_API_KEY")
    if not groq_key:
        st.error("Missing `GROQ_API_KEY` in `.streamlit/secrets.toml`.")
    else:
        client = Groq(api_key=groq_key)
        with st.spinner("Generating high-converting copy..."):
            completion = client.chat.completions.create(
                model="llama-3.3-70b-versatile",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            f"You are an expert LinkedIn ghostwriter specializing in {goal}. "
                            "Write an engaging post with a strong hook, short scannable lines, "
                            "**bold** key phrases, bullet points (-), and 3 relevant hashtags."
                        ),
                    },
                    {"role": "user", "content": f"Write a LinkedIn post about: {topic}"},
                ],
                temperature=0.7,
            )
            st.session_state.raw_post = completion.choices[0].message.content

# --- STEP 3: SMART PUBLISHING & AUTO-PUBLISH ---
if st.session_state.raw_post:
    st.subheader("3. Auto-Publish")
    edited_md = st.text_area("Edit Markdown Draft", value=st.session_state.raw_post, height=220)

    formatted_text = format_for_linkedin(edited_md)
    post_parts = split_long_post(formatted_text)

    st.caption(f"Live LinkedIn Unicode Preview ({len(formatted_text)} chars • {len(post_parts)} part(s))")
    for part in post_parts:
        st.info(part)

    if st.button("Publish to LinkedIn Feed", type="primary", disabled=not st.session_state.access_token):
        headers = {
            "Authorization": f"Bearer {st.session_state.access_token}",
            "Content-Type": "application/json",
            "X-Restli-Protocol-Version": "2.0.0",
            "LinkedIn-Version": "202409",
        }
        for idx, part in enumerate(post_parts, 1):
            payload = {
                "author": st.session_state.user_urn,
                "commentary": part,
                "visibility": "PUBLIC",
                "distribution": {
                    "feedDistribution": "MAIN_FEED",
                    "targetEntities": [],
                    "thirdPartyDistributionChannels": [],
                },
                "lifecycleState": "PUBLISHED",
                "isReshareDisabledByAuthor": False,
            }
            res = requests.post("https://api.linkedin.com/rest/posts", headers=headers, json=payload, timeout=15)
            if res.status_code not in (200, 201):
                st.error(f"Failed on part {idx}: {res.text}")
                break
        else:
            st.success("Published directly to your LinkedIn feed!")
        for i, part in enumerate(split_long_post(st.session_state.formatted_post), start=1):
            st.text_area(f"Post Part {i}", value=part, height=320, disabled=True)
