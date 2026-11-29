
import requests
import re
import html
import json
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from urllib.parse import urljoin
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime

BASE_URL = "https://www.stheadline.com"
CATEGORY_URL = "https://www.stheadline.com/china/中國"
FEED_FILE = "feed.xml"
MAX_ITEMS = 60

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 Chrome/120.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,zh-CN;q=0.8"
}

session = requests.Session()
session.headers.update(HEADERS)


def get_soup(url):
    response = session.get(url, timeout=25)
    response.raise_for_status()
    response.encoding = response.apparent_encoding
    return BeautifulSoup(response.text, "html.parser")


def clean_text(text):
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def get_meta(soup, names):
    for attr, value in names:
        tag = soup.find("meta", attrs={attr: value})
        if tag and tag.get("content"):
            content = clean_text(tag["content"])
            if content:
                return content
    return ""


def get_jsonld_description(soup):
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or tag.get_text())
            objects = data if isinstance(data, list) else [data]

            for obj in objects:
                if isinstance(obj, dict):
                    if obj.get("@graph"):
                        objects.extend(obj["@graph"])

                    description = clean_text(obj.get("description", ""))
                    if description:
                        return description
        except Exception:
            continue

    return ""


def fallback_summary(soup):
    """
    網站沒有現成摘要時，
    從正文多個段落提取資訊，避免只截取第一句。
    """
    container = (
        soup.find("article")
        or soup.find("main")
        or soup.body
        or soup
    )

    paragraphs = []

    for p in container.find_all("p"):
        text = clean_text(p.get_text(" ", strip=True))

        if len(text) < 25:
            continue

        if text not in paragraphs:
            paragraphs.append(text)

    if not paragraphs:
        return ""

    # 優先綜合文章不同段落
    selected = paragraphs[:3]

    if len(paragraphs) >= 5:
        selected.append(paragraphs[len(paragraphs) // 2])

    if len(paragraphs) >= 7:
        selected.append(paragraphs[-1])

    result = " ".join(dict.fromkeys(selected))
    result = re.sub(r"\s+", " ", result).strip()

    if len(result) > 500:
        result = result[:500].rsplit("。", 1)[0] + "。"

    return result


def get_summary(soup, title):
    # 第一優先：網站原有摘要
    summary = get_meta(soup, [
        ("property", "og:description"),
        ("name", "description"),
        ("name", "twitter:description"),
    ])

    # 第二優先：JSON-LD 內的摘要
    if not summary:
        summary = get_jsonld_description(soup)

    # 排除空摘要及與標題完全相同的內容
    if summary and (
        summary.strip() == title.strip()
        or len(summary) < 20
    ):
        summary = ""

    if summary:
        return summary

    # 第三優先：文章正文的網站導語
    container = soup.find("article") or soup.find("main")

    if container:
        for p in container.find_all("p"):
            text = clean_text(p.get_text(" ", strip=True))
            if len(text) >= 40:
                return text

    # 最後才從多個正文段落綜合提取
    return fallback_summary(soup)


def get_pubdate(soup):
    date_text = get_meta(soup, [
        ("property", "article:published_time"),
        ("name", "datePublished"),
    ])

    if not date_text:
        time_tag = soup.find("time")
        if time_tag:
            date_text = time_tag.get("datetime", "")

    if date_text:
        try:
            dt = datetime.fromisoformat(
                date_text.replace("Z", "+00:00")
            )
            if dt.tzinfo is None:
                dt = dt.replace(
                    tzinfo=timezone(timedelta(hours=8))
                )
            return format_datetime(dt)
        except Exception:
            pass

    # 無法取得原始時間時使用目前時間
    return format_datetime(datetime.now(timezone.utc))

def get_article_links():
    print("正在读取星岛头条中国栏目...")

    soup = get_soup(CATEGORY_URL)
    articles = []
    seen = set()

    for a in soup.find_all("a", href=True):
        url = urljoin(BASE_URL, a["href"]).split("?")[0].split("#")[0]

        # 只接受星岛头条的正式文章链接
        if not re.match(
            r"^https?://(?:www\.)?stheadline\.com/",
            url
        ):
            continue

        # 文章链接通常包含：分类名称/文章ID/文章标题
        if not re.search(r"/[a-z0-9-]+/\d+/", url):
            continue

        if url in seen:
            continue

        seen.add(url)

        title_tag = a.find(["h1", "h2", "h3", "h4"])

        title = (
            clean_text(title_tag.get_text(" ", strip=True))
            if title_tag
            else clean_text(a.get("title", ""))
        )

        if not title:
            title = clean_text(a.get_text(" ", strip=True))[:150]

        articles.append({
            "url": url,
            "title": title or "星岛头条新闻"
        })

    print(f"栏目中找到 {len(articles)} 篇新闻")

    return articles[:MAX_ITEMS]

def build_feed():
    articles = get_article_links()

    if not articles:
        raise RuntimeError("没有找到中国栏目新闻，停止生成 RSS")

    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")

    ET.SubElement(channel, "title").text = "星岛头条 - 中国新闻"
    ET.SubElement(channel, "link").text = CATEGORY_URL
    ET.SubElement(channel, "description").text = (
        "星岛头条中国栏目新闻，包含即时中国、大国外交、"
        "两岸热话、奇闻趣事及大湾区等内容。"
    )
    ET.SubElement(channel, "language").text = "zh-Hant"
    ET.SubElement(channel, "lastBuildDate").text = (
        format_datetime(datetime.now(timezone.utc))
    )

    success = 0

    for index, article in enumerate(articles, 1):
        try:
            print(f"[{index}/{len(articles)}] 正在处理：{article['title']}")

            soup = get_soup(article["url"])

            title = get_meta(soup, [
                ("property", "og:title")
            ]) or article["title"]

            summary = get_summary(soup, title)

            if not summary:
                print("  未取得有效摘要，跳过")
                continue

            pubdate = get_pubdate(soup)

            item = ET.SubElement(channel, "item")

            ET.SubElement(item, "title").text = title
            ET.SubElement(item, "link").text = article["url"]
            ET.SubElement(item, "guid", isPermaLink="true").text = (
                article["url"]
            )
            ET.SubElement(item, "description").text = summary
            ET.SubElement(item, "pubDate").text = pubdate

            success += 1
            print(f"  摘要成功：{summary[:80]}...")

        except Exception as e:
            print(f"  处理失败：{e}")
            continue

    if success == 0:
        raise RuntimeError("所有新闻均处理失败，不生成空 RSS")

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")

    tree.write(
        FEED_FILE,
        encoding="utf-8",
        xml_declaration=True
    )

    print("=" * 40)
    print(f"RSS 生成成功！共收录 {success} 篇新闻")
    print(f"文件：{FEED_FILE}")


if __name__ == "__main__":
    build_feed()
