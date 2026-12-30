#!/usr/bin/env python3
"""
Hệ thống thu thập, lọc từ khóa 3 lớp, chấm điểm Time-Decay và gom chuỗi diễn biến
Tin tức Lao động - Việc làm - An sinh xã hội trên địa bàn tỉnh Khánh Hòa.

Chạy dữ liệu thật (cần Internet):
    python3 khanh_hoa_labor_monitor.py --live --out khanh_hoa_alerts.json

Chạy kiểm thử logic ngoại tuyến:
    python3 khanh_hoa_labor_monitor.py --self-test
"""

from __future__ import annotations

import argparse
import email.utils
import html
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Iterable


VN_TZ = timezone(timedelta(hours=7))


# ==============================================================================
# 1. CẤU HÌNH NGUỒN TIN 2 TẦNG (TRUNG ƯƠNG + KHÁNH HÒA + CƠ QUAN CHỦ QUẢN)
# ==============================================================================

def build_google_news_rss(query: str, when_days: int = 14) -> str:
    q = query if "when:" in query else f"{query} when:{when_days}d"
    encoded = urllib.parse.quote(q)
    return f"https://news.google.com/rss/search?q={encoded}&hl=vi&gl=VN&ceid=VN:vi"


@dataclass(frozen=True)
class FeedSource:
    name: str
    url: str
    tier: str          # "central" | "local" | "national_press"
    trust_score: int   # +15 cho cơ quan nhà nước, +10 cho báo chí chính thống
    native_kh: bool = False  # True nếu là nguồn báo/cổng tin chính thức của tỉnh Khánh Hòa


RSS_SOURCES: list[FeedSource] = [
    # --- Tầng 1: Nguồn Trung ương (Chủ trương, Nghị định, Chỉ thị, BHXH, Công đoàn) ---
    FeedSource(
        name="Xây dựng chính sách (Chính phủ) - Bộ luật & Tiền lương",
        url=build_google_news_rss(
            'site:xaydungchinhsach.chinhphu.vn ("Bộ luật Lao động" OR "văn bản hợp nhất" OR "tiền lương")'
        ),
        tier="central",
        trust_score=15,
    ),
    FeedSource(
        name="Xây dựng chính sách (Chính phủ) - BHXH, Việc làm & NCC",
        url=build_google_news_rss(
            'site:xaydungchinhsach.chinhphu.vn ("bảo hiểm xã hội" OR "người có công" OR "việc làm" OR "lao động")'
        ),
        tier="central",
        trust_score=15,
    ),
    FeedSource(
        name="Cổng TTĐT & Văn bản Chính phủ - Lao động & An sinh",
        url=build_google_news_rss(
            'site:chinhphu.vn ("lao động" OR "tiền lương" OR "bảo hiểm xã hội" OR "người có công")'
        ),
        tier="central",
        trust_score=15,
    ),
    FeedSource(
        name="Văn bản Chính phủ - VBHN & Pháp luật Lao động",
        url=build_google_news_rss(
            'site:vanban.chinhphu.vn ("lao động" OR "tiền lương" OR "văn bản hợp nhất")'
        ),
        tier="central",
        trust_score=15,
    ),
    FeedSource(
        name="Bộ Nội vụ - Lao động, Việc làm & Người có công",
        url=build_google_news_rss(
            '"Bộ Nội vụ" ("tiền lương" OR "lao động" OR "việc làm" OR "người có công" OR "bảo hiểm xã hội")'
        ),
        tier="central",
        trust_score=15,
    ),
    FeedSource(
        name="BHXH Việt Nam - Quy định & Chế độ",
        url=build_google_news_rss(
            'site:baohiemxahoi.gov.vn OR ("BHXH Việt Nam" ("bảo hiểm xã hội" OR "BHYT" OR "BHTN" OR "chậm đóng"))'
        ),
        tier="central",
        trust_score=15,
    ),
    FeedSource(
        name="Tổng Liên đoàn Lao động Việt Nam",
        url=build_google_news_rss(
            'site:congdoanvietnam.vn OR ("Tổng Liên đoàn Lao động" ("quan hệ lao động" OR "đình công" OR "công đoàn"))'
        ),
        tier="central",
        trust_score=15,
    ),
    # --- Tầng 2: Nguồn tỉnh Khánh Hòa & Báo chí toàn quốc ---
    FeedSource(
        name="Báo Khánh Hòa - Xã hội",
        url="https://baokhanhhoa.vn/rss/xa-hoi.rss",
        tier="local",
        trust_score=10,
        native_kh=True,
    ),
    FeedSource(
        name="Báo Khánh Hòa - Kinh tế",
        url="https://baokhanhhoa.vn/rss/kinh-te.rss",
        tier="local",
        trust_score=10,
        native_kh=True,
    ),
    FeedSource(
        name="Báo Khánh Hòa - Pháp luật",
        url="https://baokhanhhoa.vn/rss/phap-luat.rss",
        tier="local",
        trust_score=10,
        native_kh=True,
    ),
    FeedSource(
        name="Báo Khánh Hòa - Lao động & Công đoàn",
        url="https://baokhanhhoa.vn/rss/xa-hoi/lao-dong-cong-doan.rss",
        tier="local",
        trust_score=12,
        native_kh=True,
    ),
    FeedSource(
        name="Công báo & Cổng TTĐT tỉnh Khánh Hòa",
        url=build_google_news_rss(
            '(site:congbaokhanhhoa.gov.vn OR site:khanhhoa.gov.vn) ("lao động" OR "việc làm" OR "vị trí việc làm" OR "tiền lương" OR "người có công" OR "bảo hiểm" OR "tiêu chí")'
        ),
        tier="local",
        trust_score=15,
        native_kh=True,
    ),
    FeedSource(
        name="Văn bản QPPL tỉnh Khánh Hòa (Lao động - Vị trí việc làm)",
        url=build_google_news_rss(
            '"Khánh Hòa" ("QĐ-UBND" OR "NQ-HĐND") ("lao động" OR "tiền lương" OR "vị trí việc làm" OR "người có công" OR "tiêu chí")'
        ),
        tier="local",
        trust_score=15,
    ),
    FeedSource(
        name="Cơ quan chuyên môn Khánh Hòa (Sở Nội vụ, BHXH, LĐLĐ)",
        url=build_google_news_rss(
            '("Sở Nội vụ Khánh Hòa" OR "BHXH Khánh Hòa" OR "Liên đoàn Lao động Khánh Hòa" OR "LĐLĐ Khánh Hòa") ("lao động" OR "tiền lương" OR "thưởng Tết" OR "bảo hiểm" OR "người có công" OR "kết quả")'
        ),
        tier="local",
        trust_score=15,
    ),
    FeedSource(
        name="Báo chí tổng hợp - Điểm nóng Lao động Khánh Hòa",
        url=build_google_news_rss(
            '"Khánh Hòa" ("đình công" OR "lãn công" OR "ngừng việc" OR "nợ lương" OR "nợ bảo hiểm" OR "tranh chấp lao động" OR "tập trung đông người")'
        ),
        tier="national_press",
        trust_score=10,
    ),
    FeedSource(
        name="Báo chí tổng hợp - An toàn, Việc làm & Bảo hiểm Khánh Hòa",
        url=build_google_news_rss(
            '"Khánh Hòa" ("tai nạn lao động" OR "an toàn lao động" OR "bảo hiểm xã hội" OR "bảo hiểm thất nghiệp" OR "người có công" OR "lao động nước ngoài" OR "xuất khẩu lao động" OR "thưởng Tết")'
        ),
        tier="national_press",
        trust_score=10,
    ),
]


# ==============================================================================
# 2. BỘ TỪ KHÓA 3 LỚP & CHUỖI DIỄN BIẾN
# ==============================================================================

LOCATION_KEYWORDS: tuple[str, ...] = (
    "khánh hòa",
    "nha trang",
    "cam ranh",
    "ninh hòa",
    "vạn ninh",
    "diên khánh",
    "cam lâm",
    "khánh vĩnh",
    "khánh sơn",
    "trường sa",
    "suối dầu",
    "ninh thủy",
    "vân phong",
    "đắc lộc",
    "diên phú",
    "trảng é",
)

CENTRAL_POLICY_KEYWORDS: tuple[str, ...] = (
    "nghị định",
    "thông tư",
    "chỉ thị",
    "công điện",
    "quyết định",
    "nghị quyết",
    "pháp lệnh",
    "văn bản hợp nhất",
    "vbhn",
    "bộ luật lao động",
    "bộ luật",
    "quốc hội",
    "văn phòng quốc hội",
    "luật sửa đổi",
    "luật việc làm",
    "lương tối thiểu",
    "tiền lương",
    "chính sách mới",
    "quy định về",
    "chính phủ",
    "thủ tướng",
    "bộ nội vụ",
    "bhxh việt nam",
    "bảo hiểm xã hội việt nam",
    "tổng liên đoàn",
)

TOPIC_GROUPS: dict[str, dict[str, object]] = {
    "Điểm nóng quan hệ lao động": {
        "weight": 50,
        "keywords": (
            "đình công",
            "lãn công",
            "ngừng việc tập thể",
            "ngừng việc",
            "tập trung đông người",
            "tụ tập đông người",
            "khiếu kiện đông người",
            "tranh chấp lao động",
            "căng băng rôn",
            "nợ lương",
            "chậm trả lương",
            "quỵt lương",
            "quan hệ lao động",
        ),
    },
    "An toàn & Lao động đặc thù": {
        "weight": 35,
        "keywords": (
            "tai nạn lao động",
            "an toàn vệ sinh lao động",
            "an toàn lao động",
            "atvslđ",
            "bệnh nghề nghiệp",
            "sự cố nhà xưởng",
            "lao động nước ngoài",
            "lao động người nước ngoài",
            "chuyên gia nước ngoài",
            "giấy phép lao động",
            "lao động chui",
            "quá hạn tạm trú",
            "xuất khẩu lao động",
            "đi làm việc ở nước ngoài",
        ),
    },
    "Bảo hiểm & Chế độ": {
        "weight": 30,
        "keywords": (
            "nợ bhxh",
            "nợ bảo hiểm",
            "chậm đóng bảo hiểm",
            "chậm đóng bhxh",
            "trốn đóng bảo hiểm",
            "trốn đóng bhxh",
            "bảo hiểm xã hội",
            "bhxh",
            "bảo hiểm y tế",
            "bhyt",
            "bảo hiểm thất nghiệp",
            "bhtn",
            "trợ cấp thất nghiệp",
            "rút bhxh một lần",
        ),
    },
    "Việc làm, Chính sách & Người có công": {
        "weight": 20,
        "keywords": (
            "việc làm",
            "tuyển dụng",
            "cắt giảm nhân sự",
            "cắt giảm đơn hàng",
            "lương tối thiểu",
            "lương cơ sở",
            "thưởng tết",
            "tiền thưởng",
            "người có công",
            "thương binh",
            "liệt sĩ",
            "nhà lưu trú công nhân",
            "thỏa ước lao động",
            "hợp đồng lao động",
            "sở nội vụ",
            "người lao động",
            "người lao động lớn tuổi",
            "lao động lớn tuổi",
            "lao động cao tuổi",
            "già hóa dân số",
            "doanh nghiệp thân thiện",
            "vị trí việc làm",
            "phân cấp thẩm quyền",
            "biên chế",
            "viên chức",
            "công chức",
            "trung tâm dịch vụ việc làm",
            "phiên giao dịch việc làm",
            "công đoàn",
            "bộ luật lao động",
            "văn bản hợp nhất",
            "vbhn",
            "luật việc làm",
            "luật bảo hiểm xã hội",
        ),
    },
}

THREAD_RULES: list[tuple[str, str, tuple[str, ...]]] = [
    ("thread-luong-thuong-tet", "Chuỗi tin: Lương & Thưởng Tết tại Khánh Hòa", ("thưởng tết", "tiền thưởng", "khảo sát lương", "báo cáo tình hình lương")),
    ("thread-no-bhxh", "Chuỗi tin: Xử lý nợ & trốn đóng BHXH Khánh Hòa", ("nợ bhxh", "nợ bảo hiểm", "trốn đóng bhxh", "trốn đóng bảo hiểm", "chậm đóng")),
    ("thread-nguoi-co-cong", "Chuỗi tin: Chính sách Người có công & Lương cơ sở", ("người có công", "thương binh", "liệt sĩ", "lương cơ sở")),
    ("thread-atvslđ", "Chuỗi tin: An toàn lao động & Lao động nước ngoài", ("tai nạn lao động", "quá hạn tạm trú", "lao động nước ngoài", "giấy phép lao động")),
]

URGENCY_KEYWORDS: tuple[str, ...] = (
    "công nhân",
    "hàng trăm",
    "hàng nghìn",
    "tập thể",
    "khẩn cấp",
    "đình chỉ",
    "tử vong",
    "nguy kịch",
    "kéo dài",
    "bức xúc",
)

NEGATIVE_PROVINCES_OR_COUNTRIES: tuple[str, ...] = (
    "tại pháp",
    "tại hàn quốc",
    "tại mỹ",
    "tại đức",
    "tại anh",
    "tại nhật bản",
    "tại trung quốc",
    "đà nẵng",
    "hà nội",
    "tp.hcm",
    "tp. hồ chí minh",
    "thành phố hồ chí minh",
    "hồ chí minh",
    "cần thơ",
    "hải phòng",
    "huế",
    "thừa thiên huế",
    "bình dương",
    "đồng nai",
    "long an",
    "tây ninh",
    "bà rịa",
    "vũng tàu",
    "bắc ninh",
    "bắc giang",
    "thái nguyên",
    "hải dương",
    "hưng yên",
    "vĩnh phúc",
    "quảng ninh",
    "nghệ an",
    "thanh hóa",
    "hà tĩnh",
    "quảng bình",
    "quảng trị",
    "quảng nam",
    "quảng ngãi",
    "bình định",
    "phú yên",
    "bình thuận",
    "lâm đồng",
    "đắk lắk",
    "đắk nông",
    "gia lai",
    "kon tum",
    "tiền giang",
    "bến tre",
    "vĩnh long",
    "an giang",
    "đồng tháp",
    "kiên giang",
    "cà mau",
    "sóc trăng",
    "bạc liêu",
    "trà vinh",
    "hậu giang",
    "sơn la",
    "lào cai",
    "lạng sơn",
    "tuyên quang",
    "phú thọ",
    "nam định",
    "thái bình",
    "ninh bình",
    "hà nam",
    "bình phước",
)

NEGATIVE_CONTEXT: tuple[str, ...] = (
    "kết quả tìm kiếm theo tag",
    "tìm kiếm theo tag",
    "kết quả tìm kiếm",
    "bảo hiểm xe máy",
    "bảo hiểm ô tô",
    "bảo hiểm nhân thọ",
    "bắn pháo hoa",
    "lễ hội",
    "kẹt xe",
    "cổ động viên",
)


# ==============================================================================
# 3. CẤU TRÚC DỮ LIỆU & HÀM XỬ LÝ
# ==============================================================================

@dataclass
class RawArticle:
    title: str
    url: str
    summary: str
    published: str
    source_name: str
    tier: str
    trust_score: int
    native_kh: bool = False


@dataclass
class ScoredArticle:
    title: str
    url: str
    published: str
    published_iso: str
    source_name: str
    tier: str
    total_score: int
    effective_score: int       # Điểm sau khi trừ Time-Decay (-4đ/ngày sau 72h)
    alert_level: str           # "KHẨN CẤP" | "THEO DÕI" | "THƯỜNG KỲ"
    primary_topic: str
    matched_topics: list[str]
    matched_keywords: list[str]
    matched_locations: list[str]
    is_central_policy: bool
    thread_id: str = ""
    thread_title: str = ""
    related_sources: list[dict[str, str]] = field(default_factory=list)


def strip_html(raw_text: str) -> str:
    text = html.unescape(raw_text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip()


def parse_pub_datetime(pub_str: str, fallback_now: datetime) -> datetime:
    if not pub_str:
        return fallback_now
    try:
        dt = email.utils.parsedate_to_datetime(pub_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=VN_TZ)
        return dt.astimezone(VN_TZ)
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(pub_str.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=VN_TZ)
        return dt.astimezone(VN_TZ)
    except Exception:
        pass
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(pub_str.strip(), fmt).replace(tzinfo=VN_TZ)
        except Exception:
            continue
    return fallback_now


def find_matches(text_norm: str, keywords: Iterable[str]) -> list[str]:
    found: list[str] = []
    for kw in keywords:
        if len(kw) <= 5 and kw.isalpha():
            if re.search(rf"\b{re.escape(kw)}\b", text_norm):
                found.append(kw)
        elif kw in text_norm:
            found.append(kw)
    return found


def detect_thread(body_norm: str) -> tuple[str, str]:
    for tid, ttitle, kws in THREAD_RULES:
        if find_matches(body_norm, kws):
            return tid, ttitle
    return "", ""


def score_article(article: RawArticle, now_dt: datetime | None = None) -> ScoredArticle | None:
    ref_now = now_dt or datetime.now(VN_TZ)
    title_norm = normalize_text(article.title)
    body_norm = normalize_text(f"{article.title} {article.summary}")

    if find_matches(body_norm, NEGATIVE_CONTEXT):
        return None

    matched_locations = find_matches(body_norm, LOCATION_KEYWORDS)
    is_central_policy = (
        article.tier == "central"
        and bool(find_matches(body_norm, CENTRAL_POLICY_KEYWORDS))
    )

    if not matched_locations and not is_central_policy and not article.native_kh:
        return None

    title_has_kh = bool(find_matches(title_norm, LOCATION_KEYWORDS))
    if find_matches(title_norm, NEGATIVE_PROVINCES_OR_COUNTRIES) and not title_has_kh:
        return None
    if (
        not is_central_policy
        and find_matches(body_norm, NEGATIVE_PROVINCES_OR_COUNTRIES)
        and not title_has_kh
    ):
        return None

    matched_topics: list[str] = []
    matched_keywords: list[str] = []
    best_topic_weight = 0
    primary_topic = ""
    in_title = False

    for group_name, cfg in TOPIC_GROUPS.items():
        kws = cfg["keywords"]
        weight = int(cfg["weight"])
        hits = find_matches(body_norm, kws)  # type: ignore[arg-type]
        if hits:
            matched_topics.append(group_name)
            matched_keywords.extend(hits)
            if weight > best_topic_weight:
                best_topic_weight = weight
                primary_topic = group_name
            if find_matches(title_norm, kws):  # type: ignore[arg-type]
                in_title = True

    if not matched_topics:
        return None

    position_score = 20 if in_title else 5
    urgency_score = 15 if find_matches(body_norm, URGENCY_KEYWORDS) else 0
    total_score = min(100, best_topic_weight + position_score + article.trust_score + urgency_score)

    pub_dt = parse_pub_datetime(article.published, ref_now)
    age_days = max(0.0, (ref_now - pub_dt).total_seconds() / 86400.0)
    if age_days > 45.0:
        return None
    # Giữ nguyên điểm trong 72 giờ đầu; sau đó giảm 4 điểm/ngày để tin mới không bị đẩy xuống đáy
    decay = 0 if age_days <= 3.0 else int((age_days - 3.0) * 4)
    effective_score = max(0, total_score - decay)

    if effective_score >= 75:
        alert_level = "KHẨN CẤP"
    elif effective_score >= 45:
        alert_level = "THEO DÕI"
    else:
        alert_level = "THƯỜNG KỲ"

    thread_id, thread_title = detect_thread(body_norm)

    return ScoredArticle(
        title=article.title.strip(),
        url=article.url.strip(),
        published=pub_dt.strftime("%d/%m/%Y"),
        published_iso=pub_dt.isoformat(),
        source_name=article.source_name,
        tier=article.tier,
        total_score=total_score,
        effective_score=effective_score,
        alert_level=alert_level,
        primary_topic=primary_topic,
        matched_topics=matched_topics,
        matched_keywords=sorted(set(matched_keywords)),
        matched_locations=sorted(set(matched_locations)),
        is_central_policy=is_central_policy,
        thread_id=thread_id,
        thread_title=thread_title,
    )


# ==============================================================================
# 4. KHỬ TRÙNG LẶP & GOM CỤM SỰ KIỆN
# ==============================================================================

def title_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize_text(a), normalize_text(b)).ratio()


def cluster_articles(
    articles: list[ScoredArticle],
    similarity_threshold: float = 0.68,
) -> list[ScoredArticle]:
    # Sắp xếp mặc định theo điểm hiệu dụng (Time-Decay) giảm dần, sau đó theo ngày mới nhất
    sorted_items = sorted(
        articles,
        key=lambda x: (x.effective_score, x.published_iso),
        reverse=True,
    )
    clusters: list[ScoredArticle] = []

    for item in sorted_items:
        matched_cluster: ScoredArticle | None = None
        for rep in clusters:
            if item.url == rep.url or title_similarity(item.title, rep.title) >= similarity_threshold:
                matched_cluster = rep
                break

        if matched_cluster is None:
            clusters.append(item)
        else:
            if item.url != matched_cluster.url:
                matched_cluster.related_sources.append(
                    {"source_name": item.source_name, "url": item.url}
                )

    return clusters


# ==============================================================================
# 5. BỘ ĐỌC RSS & QUÉT HTML CỔNG THÔNG TIN
# ==============================================================================

def parse_rss_xml(xml_bytes: bytes, source: FeedSource) -> list[RawArticle]:
    items: list[RawArticle] = []
    root = ET.fromstring(xml_bytes)

    for item in root.findall(".//item"):
        title = strip_html(item.findtext("title", ""))
        link = (item.findtext("link") or "").strip()
        desc = strip_html(item.findtext("description", ""))
        pub_date = (item.findtext("pubDate") or "").strip()
        if title and link:
            items.append(
                RawArticle(
                    title=title,
                    url=link,
                    summary=desc,
                    published=pub_date,
                    source_name=source.name,
                    tier=source.tier,
                    trust_score=source.trust_score,
                    native_kh=source.native_kh,
                )
            )
    return items


def parse_chinhsach_html(html_bytes: bytes, source: FeedSource) -> list[RawArticle]:
    """Đọc trực tiếp danh sách bài mới từ trang xaydungchinhsach.chinhphu.vn (không phụ thuộc Google News)."""
    text_html = html_bytes.decode("utf-8", errors="ignore")
    now_rfc = datetime.now(VN_TZ).strftime("%a, %d %b %Y %H:%M:%S +0700")
    pattern = re.compile(
        r'<a[^>]+href=["\']([^"\']*-\d{14,}\.htm)["\'][^>]*>(.*?)</a>',
        re.IGNORECASE | re.DOTALL,
    )
    seen_links: set[str] = set()
    articles: list[RawArticle] = []
    for raw_href, raw_inner in pattern.findall(text_html):
        href = raw_href.strip()
        if href.startswith("/"):
            href = "https://xaydungchinhsach.chinhphu.vn" + href
        elif not href.startswith("http"):
            continue
        if href in seen_links:
            continue
        title = re.sub(r"<[^>]+>", " ", raw_inner)
        title = re.sub(r"\s+", " ", html.unescape(title)).strip()
        if len(title) < 20:
            continue
        seen_links.add(href)
        # Trích ngày từ ID URL kiểu -119261227193651741.htm -> 2026-12-27 19:36
        pub_str = now_rfc
        m_dt = re.search(r"-119(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})\d*\.htm", href)
        if m_dt:
            yy, mm, dd, hh, mi = m_dt.groups()
            try:
                dt = datetime(2000 + int(yy), int(mm), int(dd), int(hh), int(mi), tzinfo=VN_TZ)
                pub_str = dt.strftime("%a, %d %b %Y %H:%M:%S +0700")
            except Exception:
                pass
        articles.append(
            RawArticle(
                title=title,
                url=href,
                summary="(Chinhphu.vn) - Trang Xây dựng chính sách, Chính phủ.",
                published=pub_str,
                source_name=source.name,
                tier=source.tier,
                trust_score=source.trust_score,
                native_kh=False,
            )
        )
    return articles


def fetch_live_feeds(sources: list[FeedSource], timeout: int = 12) -> list[RawArticle]:
    all_raw: list[RawArticle] = []
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
    }

    for src in sources:
        req = urllib.request.Request(src.url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                xml_data = resp.read()
                parsed = parse_rss_xml(xml_data, src)
                print(f"[Nguồn RSS] {src.name}: {len(parsed)} tin thô")
                all_raw.extend(parsed)
        except Exception as exc:
            print(f"[Cảnh báo] Không đọc được nguồn '{src.name}': {exc}")

    # Kênh dự phòng trực tiếp: đọc HTML từ trang Xây dựng chính sách (Chính phủ)
    direct_src = FeedSource(
        name="Xây dựng chính sách (Chính phủ - trực tiếp)",
        url="https://xaydungchinhsach.chinhphu.vn/",
        tier="central",
        trust_score=15,
    )
    try:
        req = urllib.request.Request(direct_src.url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html_data = resp.read()
            direct_parsed = parse_chinhsach_html(html_data, direct_src)
            print(f"[Nguồn trực tiếp] {direct_src.name}: {len(direct_parsed)} liên kết")
            all_raw.extend(direct_parsed)
    except Exception as exc:
        print(f"[Cảnh báo] Không đọc trực tiếp được xaydungchinhsach.chinhphu.vn: {exc}")

    return all_raw




def load_existing_urls(json_path: str) -> set[str]:
    if not os.path.exists(json_path):
        return set()
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {item.get("url", "") for item in data.get("items", []) if item.get("url")}
    except Exception:
        return set()


def filter_telegram_candidates(
    items: list[ScoredArticle],
    seen_urls: set[str],
    now_dt: datetime | None = None,
    max_age_hours: int = 72,
) -> list[ScoredArticle]:
    ref_now = now_dt or datetime.now(VN_TZ)
    candidates: list[ScoredArticle] = []
    for x in items:
        if x.url in seen_urls:
            continue
        if x.effective_score < 55:
            continue
        try:
            pub_dt = datetime.fromisoformat(x.published_iso)
            if pub_dt.tzinfo is None:
                pub_dt = pub_dt.replace(tzinfo=VN_TZ)
        except Exception:
            continue
        age_hours = (ref_now - pub_dt).total_seconds() / 3600.0
        if -6.0 <= age_hours <= float(max_age_hours):
            candidates.append(x)
    candidates.sort(key=lambda x: (x.published_iso, x.effective_score), reverse=True)
    return candidates


def send_telegram_alerts(items: list[ScoredArticle], seen_urls: set[str]) -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return 0

    max_age_hours = int(os.environ.get("TELEGRAM_MAX_AGE_HOURS", "72"))
    recent_new = filter_telegram_candidates(items, seen_urls, max_age_hours=max_age_hours)
    sent = 0
    api_url = f"https://api.telegram.org/bot{token}/sendMessage"
    for item in recent_new[:5]:
        locs = ", ".join(item.matched_locations) or ("Trung ương (áp dụng chung)" if item.tier == "central" else "Chưa rõ địa bàn")
        badge = "🚨 *CẢNH BÁO KHẨN" if item.alert_level == "KHẨN CẤP" else "📰 *TIN MỚI ĐÁNG CHÚ Ý"
        text = (
            f"{badge} ({item.effective_score}đ)*\n"
            f"*{item.title}*\n"
            f"• Chuyên đề: {item.primary_topic}\n"
            f"• Địa bàn: {locs}\n"
            f"• Nguồn: {item.source_name} ({item.published})\n"
            f"🔗 {item.url}"
        )
        body = json.dumps({
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "Markdown",
            "disable_web_page_preview": False,
        }).encode("utf-8")
        req = urllib.request.Request(
            api_url,
            data=body,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                if resp.status == 200:
                    sent += 1
        except Exception as exc:
            print(f"[Cảnh báo] Không gửi được Telegram: {exc}")
    return sent

# ==============================================================================
# 6. KIỂM THỬ NGOẠI TUYẾN (--self-test)
# ==============================================================================

SAMPLE_LOCAL_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>Mẫu tin Khánh Hòa</title>
  <item>
    <title>Sở Nội vụ Khánh Hòa yêu cầu doanh nghiệp báo cáo tình hình lương, thưởng Tết</title>
    <link>https://baokhanhhoa.vn/yeu-cau-bao-cao-thuong-tet</link>
    <description>Sở Nội vụ đề nghị doanh nghiệp báo cáo tình hình tiền lương, nợ lương, thưởng Tết 2027.</description>
    <pubDate>Sun, 22 Nov 2026 09:00:00 +0700</pubDate>
  </item>
  <item>
    <title>Khánh Hòa: Doanh nghiệp vốn đầu tư nước ngoài thưởng Tết cao nhất 500 triệu đồng/người</title>
    <link>https://tinnhanhchungkhoan.vn/ket-qua-khao-sat-thuong-tet-khanh-hoa</link>
    <description>Sở Nội vụ tỉnh Khánh Hòa vừa công bố kết quả khảo sát tình hình lao động, tiền lương năm 2026 và thưởng Tết 2027 tại 1.296 doanh nghiệp.</description>
    <pubDate>Wed, 02 Dec 2026 10:00:00 +0700</pubDate>
  </item>
  <item>
    <title>Khánh Hòa khảo sát lương, thưởng Tết 2027 tại doanh nghiệp</title>
    <link>https://laodong.vn/ldld-khanh-hoa-khao-sat-thuong-tet</link>
    <description>LĐLĐ tỉnh Khánh Hòa thành lập 3 đoàn công tác kiểm tra chi trả lương, thưởng Tết 2027.</description>
    <pubDate>Thu, 10 Dec 2026 14:00:00 +0700</pubDate>
  </item>
  <item>
    <title>Công nhân tại Pháp đình công phản đối cải cách hưu trí</title>
    <link>https://example.vn/phap-dinh-cong</link>
    <description>Cuộc đình công diễn ra tại Paris.</description>
    <pubDate>Sat, 12 Dec 2026 07:00:00 +0700</pubDate>
  </item>
</channel></rss>""".encode("utf-8")


def run_self_test() -> None:
    ref_now = datetime(2026, 12, 12, 10, 30, tzinfo=VN_TZ)
    src_agency = FeedSource("Cơ quan chuyên môn Khánh Hòa (Mẫu)", "local://sample", "local", 15)

    raw = parse_rss_xml(SAMPLE_LOCAL_RSS, src_agency)
    scored = [res for item in raw if (res := score_article(item, now_dt=ref_now)) is not None]
    clustered = cluster_articles(scored)

    assert len(raw) == 4
    assert len(clustered) == 3, f"Kỳ vọng 3 bài trong chuỗi Lương-Thưởng Tết (loại Pháp), nhận {len(clustered)}"
    assert all(x.thread_id == "thread-luong-thuong-tet" for x in clustered), "Phải gom đúng chuỗi diễn biến Lương & Thưởng Tết"
    # Bài 10/12 mới hơn nên effective_score phải cao hơn bài 22/11 đã bị Time-Decay trừ điểm
    assert clustered[0].published == "10/12/2026", f"Kỳ vọng bài mới 10/12 đứng đầu nhờ Time-Decay, thực tế: {clustered[0].published}"

    print("=== KẾT QUẢ KIỂM THỬ PHIÊN BẢN 2.0 ===")
    print(f"Tổng tin thô: {len(raw)} | Hợp lệ: {len(clustered)} (Cùng chuỗi: {clustered[0].thread_title})\n")
    for idx, item in enumerate(clustered, 1):
        print(f"[{idx}] {item.published} | Hiệu dụng: {item.effective_score}đ (Gốc: {item.total_score}đ) | {item.title}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Theo dõi tin tức Lao động - An sinh Khánh Hòa v2.0")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--live", action="store_true", help="Quét dữ liệu RSS thật từ Internet")
    group.add_argument("--self-test", action="store_true", help="Chạy kiểm thử logic ngoại tuyến")
    parser.add_argument("--out", default="khanh_hoa_alerts.json", help="Đường dẫn file JSON kết quả")
    args = parser.parse_args()

    if args.self_test:
        run_self_test()
        return

    seen_urls = load_existing_urls(args.out)
    raw_articles = fetch_live_feeds(RSS_SOURCES)
    scored = [res for item in raw_articles if (res := score_article(item)) is not None]
    clustered = cluster_articles(scored)
    sent_count = send_telegram_alerts(clustered, seen_urls)
    if sent_count:
        print(f"Đã gửi {sent_count} cảnh báo khẩn cấp qua Telegram.")

    payload = {
        "generated_at": datetime.now(VN_TZ).isoformat(),
        "total_raw": len(raw_articles),
        "total_alerts": len(clustered),
        "items": [asdict(x) for x in clustered],
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"Đã quét {len(raw_articles)} tin, lọc được {len(clustered)} tin liên quan -> {args.out}")
    for item in clustered[:10]:
        print(f"- [{item.published} | {item.effective_score}đ hiệu dụng | {item.alert_level}] {item.title}")


if __name__ == "__main__":
    main()
