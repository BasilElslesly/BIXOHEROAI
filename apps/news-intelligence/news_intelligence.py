"""BIXOHEROAI news and weather ingestion (stdlib-only, no API keys)."""
from __future__ import annotations

import argparse
import html
import json
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

TANTA = {"name": "Tanta, Gharbia, Egypt", "latitude": 30.7865, "longitude": 31.0004}
UA = "BIXOHEROAI-NewsIntelligence/0.1"
NEWS_QUERIES = [
 ("egypt_economy", "Egypt economy OR Egyptian pound OR Central Bank of Egypt OR Egypt IMF", "en-US", "US"),
 ("egypt_politics", "Egypt government OR Egypt parliament OR Egypt policy", "en-US", "US"),
 ("global_impact_egypt", "Suez Canal OR Red Sea shipping OR oil prices OR Middle East economy", "en-US", "US"),
 ("egypt_arabic", "اقتصاد مصر OR الجنيه المصري OR البنك المركزي المصري OR البورصة المصرية", "ar", "EG"),
 ("egypt_markets", "البورصة المصرية OR EGX OR أسهم مصر OR تداول الأسهم المصرية OR نتائج الشركات المصرية", "ar", "EG"),
 ("egypt_markets_en", "Egyptian Exchange OR EGX OR Egyptian stocks OR Egypt listed companies", "en-US", "US"),
 ("egypt_politics_arabic", "سياسة مصر OR الحكومة المصرية OR قرارات اقتصادية مصر", "ar", "EG"),
 ("technology_ai_en", "artificial intelligence OR AI models OR robotics OR cybersecurity OR technology companies", "en-US", "US"),
 ("technology_ai_ar", "الذكاء الاصطناعي OR نماذج الذكاء الاصطناعي OR التكنولوجيا OR الأمن السيبراني", "ar", "EG"),
]

def fetch(url: str, timeout: int = 10) -> bytes:
 req=urllib.request.Request(url,headers={"User-Agent":UA,"Accept":"application/rss+xml, application/atom+xml, application/xml, text/xml, */*"})
 with urllib.request.urlopen(req,timeout=timeout) as response:
  if response.status != 200: raise RuntimeError(f"HTTP {response.status}")
  return response.read(4_000_000)

def lname(tag: str) -> str: return tag.rsplit("}",1)[-1].lower()
def child_text(node: ET.Element, names: set[str]) -> str:
 for child in node.iter():
  if child is not node and lname(child.tag) in names and child.text: return child.text.strip()
 return ""

def parse_feed(data: bytes, category: str) -> list[dict[str,Any]]:
 root=ET.fromstring(data); items=[n for n in root.iter() if lname(n.tag) in {"item","entry"}]; out=[]
 for item in items:
  title=child_text(item,{"title"}); link=""
  for node in item:
   if lname(node.tag)=="link":
    link=(node.attrib.get("href") or node.text or "").strip()
    if link: break
  source=child_text(item,{"source","author"}); published=child_text(item,{"pubdate","published","updated","date"})
  description=child_text(item,{"description","summary","content"})
  description=re.sub(r"<[^>]+>"," ",html.unescape(description)).strip()
  try:
   dt=parsedate_to_datetime(published) if published else None
   if dt and dt.tzinfo is None: dt=dt.replace(tzinfo=UTC)
   published_iso=dt.astimezone(UTC).isoformat() if dt else (published or None)
  except (TypeError,ValueError,OverflowError): published_iso=published or None
  if title and link: out.append({"title":title,"summary":description[:1200],"url":link,"source":source or "Google News RSS","published_at":published_iso,"category":category})
 return out

def get_news(limit:int=40)->dict[str,Any]:
 def fetch_category(spec: tuple[str,str,str,str]) -> tuple[list[dict[str,Any]],str|None]:
  category,query,language,country=spec
  params=urllib.parse.urlencode({"q":query,"hl":language,"gl":country,"ceid":f"{country}:{language}"})
  try:
   url="https://news.google.com/rss/search?"+params
   return parse_feed(fetch(url,timeout=10),category),None
  except Exception as exc:
   return [],f"{category}: {type(exc).__name__}"
 articles={}; errors=[]
 with ThreadPoolExecutor(max_workers=min(8,len(NEWS_QUERIES))) as pool:
  for rows,error in pool.map(fetch_category,NEWS_QUERIES):
   if error: errors.append(error)
   for article in rows: articles.setdefault(article["url"],article)
 rows=sorted(articles.values(),key=lambda a:a.get("published_at") or "",reverse=True)
 return {"generated_at":datetime.now(UTC).isoformat(),"source":"Google News RSS search feeds","count":min(limit,len(rows)),"articles":rows[:limit],"source_errors":errors}

def get_weather()->dict[str,Any]:
 params=urllib.parse.urlencode({"latitude":TANTA["latitude"],"longitude":TANTA["longitude"],"current":"temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,weather_code,wind_speed_10m,wind_direction_10m","hourly":"temperature_2m,precipitation_probability,precipitation,apparent_temperature","daily":"weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset","forecast_days":3,"timezone":"Africa/Cairo"})
 data=json.loads(fetch("https://api.open-meteo.com/v1/forecast?"+params).decode())
 return {"location":TANTA["name"],"provider":"Open-Meteo","fetched_at":datetime.now(UTC).isoformat(),"timezone":data.get("timezone"),"current":data.get("current",{}),"current_units":data.get("current_units",{}),"daily":data.get("daily",{}),"daily_units":data.get("daily_units",{}),"hourly":data.get("hourly",{})}

def main()->None:
 p=argparse.ArgumentParser(); p.add_argument("command",choices=["news","weather","all"]); p.add_argument("--limit",type=int,default=40); a=p.parse_args()
 result={"news":get_news(a.limit),"weather":get_weather()} if a.command=="all" else (get_news(a.limit) if a.command=="news" else get_weather())
 print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=="__main__": main()
