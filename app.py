import io
import os
import re
import zipfile
from urllib.parse import urljoin, urlparse

import requests
import streamlit as st
from bs4 import BeautifulSoup

st.set_page_config(page_title="만화 이미지 다운로더", layout="centered")
st.title("만화 이미지 일괄 다운로더")


def sanitize_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "", name).strip() or "downloaded_comic"


def get_extension(url: str, content_type: str) -> str:
    ct = (content_type or "").lower()
    if "webp" in ct:
        return ".webp"
    if "png" in ct:
        return ".png"
    if "gif" in ct:
        return ".gif"
    if "jpeg" in ct or "jpg" in ct:
        return ".jpg"

    path_ext = os.path.splitext(urlparse(url).path)[1].lower()
    if path_ext in [".jpg", ".jpeg", ".png", ".webp", ".gif"]:
        return path_ext
    return ".jpg"


def extract_image_urls(page_url: str, custom_selector: str, exclude_gif: bool):
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Referer": page_url,
    }

    resp = requests.get(page_url, headers=headers, timeout=15)
    resp.raise_for_status()
    resp.encoding = resp.apparent_encoding

    soup = BeautifulSoup(resp.text, "html.parser")

    # 제목 추출 (ZIP 파일명용)
    title_el = soup.select_one("#bo_v_title, .view-title, h1, title")
    title = sanitize_filename(title_el.get_text(strip=True) if title_el else "comic")

    # 본문 영역 탐색 (그누보드 기본/커스텀 스킨 대응)
    container = None
    if custom_selector.strip():
        container = soup.select_one(custom_selector.strip())
    else:
        for sel in ["#bo_v_con", "#bo_v_img", ".view-content", ".view-img", "article"]:
            found = soup.select_one(sel)
            if found and found.find_all("img"):
                container = found
                break

    target = container if container else soup
    raw_urls = []

    for img in target.find_all("img"):
        # Lazy loading 속성 우선 탐색
        src = (
            img.get("data-original")
            or img.get("data-src")
            or img.get("data-lazy-src")
            or img.get("src")
        )
        if not src or src.startswith("data:image"):
            continue

        full_url = urljoin(page_url, src.strip())

        if exclude_gif and full_url.lower().split("?")[0].endswith(".gif"):
            continue

        if full_url not in raw_urls:
            raw_urls.append(full_url)

    return title, raw_urls, headers


# --- UI 구성 ---
url = st.text_input(
    "만화 페이지 URL 입력",
    placeholder="http://.../bbs/board.php?bo_table=toons&wr_id=...",
)

with st.expander("필터 및 고급 옵션"):
    col1, col2 = st.columns(2)
    with col1:
        min_kb = st.number_input("최소 이미지 용량 (KB)", min_value=0, value=30, step=10)
        exclude_gif = st.checkbox("GIF 제외 (움직이는 광고 배너 제거)", value=True)
    with col2:
        custom_selector = st.text_input(
            "CSS 선택자 (비워두면 자동 탐색)",
            placeholder="예: #bo_v_con, .view-content",
        )

if st.button("이미지 추출 및 ZIP 생성", type="primary", disabled=not url):
    try:
        with st.spinner("페이지 분석 중..."):
            title, img_urls, headers = extract_image_urls(url, custom_selector, exclude_gif)

        if not img_urls:
            st.warning("이미지를 찾지 못했습니다. CSS 선택자를 비우거나 개발자 도구(F12)로 본문 영역을 확인해 보세요.")
            st.stop()

        st.info(f"**{title}** — 후보 이미지 {len(img_urls)}개 발견. 다운로드를 시작합니다.")

        zip_buffer = io.BytesIO()
        progress = st.progress(0)
        saved_count = 0
        skipped_count = 0
        preview_imgs = []

        session = requests.Session()
        session.headers.update(headers)

        with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for idx, img_url in enumerate(img_urls):
                try:
                    r = session.get(img_url, timeout=15)
                    r.raise_for_status()
                    content = r.content

                    # 용량 필터링 (아이콘/트래킹 픽셀 제외)
                    if len(content) < min_kb * 1024:
                        skipped_count += 1
                    else:
                        saved_count += 1
                        ext = get_extension(img_url, r.headers.get("Content-Type", ""))
                        filename = f"{saved_count:03d}{ext}"
                        zf.writestr(filename, content)

                        if len(preview_imgs) < 3:
                            preview_imgs.append((filename, content))
                except Exception:
                    skipped_count += 1

                progress.progress((idx + 1) / len(img_urls))

        if saved_count == 0:
            st.error("조건에 맞는 이미지가 없습니다. '최소 이미지 용량'을 낮춰보거나 사이트 차단 여부를 확인해 주세요.")
        else:
            st.success(f"완료: 총 {saved_count}장 저장됨 (제외/실패 {skipped_count}건)")

            # 첫 3장 미리보기
            cols = st.columns(len(preview_imgs))
            for c, (fname, img_bytes) in zip(cols, preview_imgs):
                c.image(img_bytes, caption=fname, use_container_width=True)

            st.download_button(
                label=f"{title}.zip 다운로드 ({saved_count}장)",
                data=zip_buffer.getvalue(),
                file_name=f"{title}.zip",
                mime="application/zip",
                use_container_width=True,
            )

    except requests.exceptions.RequestException as e:
        st.error(f"접속 오류가 발생했습니다: {e}")
