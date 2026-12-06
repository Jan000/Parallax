"""Kandidaten für den Quellenkatalog prüfen: Feed erreichbar, parsebar, aktuelle Einträge (≤ 7 Tage)."""

import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta

import httpx

from app.ingest.feeds import parse_entries

YT = "https://www.youtube.com/feeds/videos.xml?channel_id="


def C(slug, name, url, feed, bubble, typ, country, lang, lean, est, **kw):
    return {"slug": slug, "name": name, "url": url, "feeds": [feed] if feed else [], "bubble": bubble, "type": typ, "country": country,
            "language": lang, "lean_lr": lean, "establishment": est, "suggest": True, **kw}


CANDIDATES = [
    # --- Öffentlich-rechtlich regional ---
    C("br24", "BR24", "https://www.br.de/nachrichten", "https://www.br.de/nachrichten/meldungen/rss.xml", "oeffentlich_rechtlich", "public", "DE", "de", -0.2, 1),
    C("ndr", "NDR", "https://www.ndr.de/nachrichten", "https://www.ndr.de/nachrichten/index-rss.xml", "oeffentlich_rechtlich", "public", "DE", "de", -0.3, 1),
    C("wdr", "WDR", "https://www1.wdr.de/nachrichten", "https://www1.wdr.de/uebersicht-100.feed", "oeffentlich_rechtlich", "public", "DE", "de", -0.3, 1),
    C("mdr", "MDR", "https://www.mdr.de/nachrichten", "https://www.mdr.de/nachrichten/index-rss.xml", "oeffentlich_rechtlich", "public", "DE", "de", -0.2, 1),
    C("swr", "SWR Aktuell", "https://www.swr.de/swraktuell", "https://www.swr.de/~rss/swraktuell/swraktuell-100.xml", "oeffentlich_rechtlich", "public", "DE", "de", -0.2, 1),
    C("hr", "hessenschau", "https://www.hessenschau.de", "https://www.hessenschau.de/index.rss", "oeffentlich_rechtlich", "public", "DE", "de", -0.2, 1),
    C("rbb", "rbb24", "https://www.rbb24.de", "https://www.rbb24.de/aktuell/index.xml/feed=rss.xml", "oeffentlich_rechtlich", "public", "DE", "de", -0.3, 1),
    # --- Leitmedien / Wirtschaft / Tech ---
    C("rnd", "RND", "https://www.rnd.de", "https://www.rnd.de/arc/outboundfeeds/rss/", "leitmedien_links", "mainstream", "DE", "de", -0.4, 1),
    C("berlinerzeitung", "Berliner Zeitung", "https://www.berliner-zeitung.de", "https://www.berliner-zeitung.de/feed.xml", "leitmedien_links", "mainstream", "DE", "de", -0.3, 0.8),
    C("ksta", "Kölner Stadt-Anzeiger", "https://www.ksta.de", "https://www.ksta.de/feed/index.rss", "leitmedien_links", "mainstream", "DE", "de", -0.3, 0.9),
    C("watson", "watson.ch", "https://www.watson.ch", "https://www.watson.ch/api/1.0/rss/index.xml", "boulevard", "mainstream", "CH", "de", -0.3, 0.8),
    C("merkur", "Merkur", "https://www.merkur.de", "https://www.merkur.de/welt/rssfeed.rdf", "leitmedien_rechts", "mainstream", "DE", "de", 0.4, 0.9),
    C("kurier", "Kurier", "https://kurier.at", "https://kurier.at/xml/rss", "leitmedien_rechts", "mainstream", "AT", "de", 0.3, 1),
    C("wiwo", "WirtschaftsWoche", "https://www.wiwo.de", "https://www.wiwo.de/contentexport/feed/rss/schlagzeilen", "leitmedien_rechts", "mainstream", "DE", "de", 0.5, 1, paywall="soft"),
    C("managermagazin", "manager magazin", "https://www.manager-magazin.de", "https://www.manager-magazin.de/news/index.rss", "leitmedien_rechts", "mainstream", "DE", "de", 0.3, 1, paywall="soft"),
    C("heise", "heise online", "https://www.heise.de", "https://www.heise.de/rss/heise-top-atom.xml", "leitmedien_links", "mainstream", "DE", "de", -0.2, 1),
    C("golem", "Golem.de", "https://www.golem.de", "https://rss.golem.de/rss.php?feed=RSS2.0", "leitmedien_links", "mainstream", "DE", "de", -0.2, 0.9),
    C("t3n", "t3n", "https://t3n.de", "https://t3n.de/rss.xml", "leitmedien_links", "mainstream", "DE", "de", -0.2, 0.8),
    # --- Alternativ links ---
    C("correctiv", "CORRECTIV", "https://correctiv.org", "https://correctiv.org/feed/", "alternativ_links", "alternative", "DE", "de", -1.0, 0.6),
    C("overton", "Overton Magazin", "https://overton-magazin.de", "https://overton-magazin.de/feed/", "alternativ_links", "alternative", "DE", "de", -1.0, 0.2),
    C("klassegegenklasse", "Klasse Gegen Klasse", "https://www.klassegegenklasse.org", "https://www.klassegegenklasse.org/feed/", "alternativ_links", "alternative", "DE", "de", -1.8, 0.1),
    C("jacobin", "Jacobin (DE)", "https://jacobin.de", "https://jacobin.de/rss", "alternativ_links", "alternative", "DE", "de", -1.6, 0.3),
    C("krautreporter", "Krautreporter", "https://krautreporter.de", "https://krautreporter.de/feed", "alternativ_links", "alternative", "DE", "de", -0.8, 0.5, paywall="soft"),
    # --- Alternativ rechts ---
    C("reitschuster", "reitschuster.de", "https://reitschuster.de", "https://reitschuster.de/feed/", "alternativ_rechts", "alternative", "DE", "de", 1.3, 0.1),
    C("epochtimes", "Epoch Times Deutschland", "https://www.epochtimes.de", "https://www.epochtimes.de/feed", "alternativ_rechts", "alternative", "DE", "de", 1.3, 0.1),
    C("freilich", "Freilich", "https://www.freilich-magazin.com", "https://www.freilich-magazin.com/feed", "alternativ_rechts", "alternative", "AT", "de", 1.6, 0.1),
    C("compact", "COMPACT", "https://www.compact-online.de", "https://www.compact-online.de/feed/", "alternativ_rechts", "alternative", "DE", "de", 1.9, 0.0),
    C("kontrafunk", "Kontrafunk", "https://kontrafunk.radio", "https://kontrafunk.radio/de/?format=feed&type=rss", "alternativ_rechts", "alternative", "CH", "de", 1.2, 0.2),
    # --- International ---
    C("spiegelintl", "DER SPIEGEL International", "https://www.spiegel.de/international", "https://www.spiegel.de/international/index.rss", "international", "mainstream", "DE", "en", -0.6, 1),
    C("lemonde", "Le Monde (English)", "https://www.lemonde.fr/en", "https://www.lemonde.fr/en/rss/une.xml", "international", "mainstream", "FR", "en", -0.5, 1),
    C("elpais", "El País (English)", "https://english.elpais.com", "https://feeds.elpais.com/mrss-s/pages/ep/site/english.elpais.com/portada", "international", "mainstream", "ES", "en", -0.5, 1),
    C("kyivindependent", "The Kyiv Independent", "https://kyivindependent.com", "https://kyivindependent.com/feed/", "international", "mainstream", "UA", "en", 0.0, 0.8),
    C("meduza", "Meduza (English)", "https://meduza.io/en", "https://meduza.io/rss/en/all", "international", "alternative", "LV", "en", -0.3, 0.6),
    C("npr", "NPR World", "https://www.npr.org", "https://feeds.npr.org/1004/rss.xml", "international", "public", "US", "en", -0.6, 1),
    C("wapo", "Washington Post World", "https://www.washingtonpost.com", "https://feeds.washingtonpost.com/rss/world", "international", "mainstream", "US", "en", -0.6, 1, paywall="soft"),
    C("jpost", "The Jerusalem Post", "https://www.jpost.com", "https://www.jpost.com/rss/rssfeedsfrontpage.aspx", "international", "mainstream", "IL", "en", 0.6, 0.9),
    C("timesofindia", "Times of India World", "https://timesofindia.indiatimes.com", "https://timesofindia.indiatimes.com/rssfeeds/296589292.cms", "international", "mainstream", "IN", "en", 0.3, 0.9),
    C("scmp", "South China Morning Post", "https://www.scmp.com", "https://www.scmp.com/rss/91/feed", "international", "mainstream", "HK", "en", 0.0, 0.9),
    C("cgtn", "CGTN (China, Staatsmedium)", "https://www.cgtn.com", "https://www.cgtn.com/subscribe/rss/section/world.xml", "international", "primary", "CN", "en", 0.0, 0.5),
    # --- Primärquellen ---
    C("nato", "NATO News", "https://www.nato.int", "https://www.nato.int/cps/rss/en/natohq/rssFeed.xsl/rssFeed.xml", "primaerquelle", "primary", "INT", "en", 0, 1),
    C("europarl", "Europäisches Parlament", "https://www.europarl.europa.eu", "https://www.europarl.europa.eu/rss/doc/top-stories/de.xml", "primaerquelle", "primary", "EU", "de", 0, 1),
    C("bundesbank", "Deutsche Bundesbank", "https://www.bundesbank.de", "https://www.bundesbank.de/service/rss/de/633286/feed.rss", "primaerquelle", "primary", "DE", "de", 0, 1),
    C("bundesrat", "Bundesrat", "https://www.bundesrat.de", "https://www.bundesrat.de/SiteGlobals/Functions/RSSFeed/RSSGenerator_Announcement.xml", "primaerquelle", "primary", "DE", "de", 0, 1),
    C("ecb", "Europäische Zentralbank", "https://www.ecb.europa.eu", "https://www.ecb.europa.eu/rss/press.html", "primaerquelle", "primary", "EU", "en", 0, 1),
    # --- YouTube ---
    C("yt_tagesschau", "tagesschau (YouTube)", "https://www.youtube.com/@tagesschau", YT + "UC5NOEUbkLheQcaaRldYW5GA", "oeffentlich_rechtlich", "public", "DE", "de", -0.3, 1, kind="youtube"),
    C("yt_zdfheute", "ZDFheute (YouTube)", "https://www.youtube.com/@ZDFheute", YT + "UCeqKIgPQfNInOswGRWt48kQ", "oeffentlich_rechtlich", "public", "DE", "de", -0.3, 1, kind="youtube"),
    C("yt_phoenix", "phoenix (YouTube)", "https://www.youtube.com/@phoenix", YT + "UCwyiPnNlT8UABRmGmU0T9jg", "oeffentlich_rechtlich", "public", "DE", "de", -0.2, 1, kind="youtube"),
    C("yt_br24", "BR24 (YouTube)", "https://www.youtube.com/@BR24", YT + "UCcweJsCV2TUP_kzMX25U-oQ", "oeffentlich_rechtlich", "public", "DE", "de", -0.2, 1, kind="youtube"),
    C("yt_dw", "DW Deutsch (YouTube)", "https://www.youtube.com/@dwdeutsch", YT + "UCMIgOXM2JEQ2Pv2d0_PVfcg", "oeffentlich_rechtlich", "public", "DE", "de", -0.2, 1, kind="youtube"),
    C("yt_spiegel", "DER SPIEGEL (YouTube)", "https://www.youtube.com/@DERSPIEGEL", YT + "UC1w6pNGiiLdZgyNpXUnA4Zw", "leitmedien_links", "mainstream", "DE", "de", -0.7, 1, kind="youtube"),
    C("yt_sz", "Süddeutsche Zeitung (YouTube)", "https://www.youtube.com/@sueddeutsche", YT + "UC6bx8B0W0x_5NQFAF3Nbd-A", "leitmedien_links", "mainstream", "DE", "de", -0.7, 1, kind="youtube"),
    C("yt_tagesspiegel", "Tagesspiegel (YouTube)", "https://www.youtube.com/@tagesspiegel", YT + "UCu9uTiwxy7249mRM5CdrJQg", "leitmedien_links", "mainstream", "DE", "de", -0.5, 1, kind="youtube"),
    C("yt_welt", "WELT Nachrichtensender (YouTube)", "https://www.youtube.com/@WELTVideoTV", YT + "UCZMsvbAhhRblVGXmEXW8TSA", "leitmedien_rechts", "mainstream", "DE", "de", 0.9, 1, kind="youtube"),
    C("yt_faz", "FAZ (YouTube)", "https://www.youtube.com/@FAZ", YT + "UCcPcua2PF7hzik2TeOBx3uw", "leitmedien_rechts", "mainstream", "DE", "de", 0.6, 1, kind="youtube"),
    C("yt_bild", "BILD (YouTube)", "https://www.youtube.com/@BILD", YT + "UC4zcMHyrT_xyWlgy5WGpFFQ", "boulevard", "mainstream", "DE", "de", 1.0, 0.8, kind="youtube"),
    C("yt_servustv", "ServusTV On (YouTube)", "https://www.youtube.com/@servustv", YT + "UC-7qscJH_SncZvCm9Ty014Q", "boulevard", "mainstream", "AT", "de", 0.9, 0.6, kind="youtube"),
    C("yt_correctiv", "CORRECTIV (YouTube)", "https://www.youtube.com/@correctiv_org", YT + "UCZ-tUoJJV-18Xtcij_tOgGQ", "alternativ_links", "alternative", "DE", "de", -1.0, 0.6, kind="youtube"),
    C("yt_overton", "Overton Magazin (YouTube)", "https://www.youtube.com/@OvertonMagazin", YT + "UCT4T0-g-2alghvLgm4NNkBA", "alternativ_links", "alternative", "DE", "de", -1.0, 0.2, kind="youtube"),
    C("yt_nius", "NIUS (YouTube)", "https://www.youtube.com/@NIUSde", YT + "UCQGqiGhMjc_p4lZEhSTb12g", "alternativ_rechts", "alternative", "DE", "de", 1.5, 0.2, kind="youtube"),
    C("yt_reichelt", "Achtung, Reichelt! (YouTube)", "https://www.youtube.com/@achtungreichelt", YT + "UCcoQ3WG2J_Xjwwyt-sJqh-w", "alternativ_rechts", "alternative", "DE", "de", 1.5, 0.2, kind="youtube"),
    C("yt_tichy", "Tichys Einblick (YouTube)", "https://www.youtube.com/@TichysEinblick", YT + "UCB37CFICVTUlewYdbMSChIA", "alternativ_rechts", "alternative", "DE", "de", 1.3, 0.3, kind="youtube"),
    C("yt_kontrafunk", "Kontrafunk (YouTube)", "https://www.youtube.com/@Kontrafunk", YT + "UCVujePH5Bq_hUEM0cJ7hCnw", "alternativ_rechts", "alternative", "CH", "de", 1.2, 0.2, kind="youtube"),
    C("yt_bbc", "BBC News (YouTube)", "https://www.youtube.com/@BBCNews", YT + "UC16niRr50-MSBwiO3YDb3RA", "international", "public", "GB", "en", -0.2, 1, kind="youtube"),
    C("yt_aljazeera", "Al Jazeera English (YouTube)", "https://www.youtube.com/@AlJazeeraEnglish", YT + "UCNye-wNBqNL5ZzHSJj3l8Bg", "international", "mainstream", "QA", "en", -0.3, 0.8, kind="youtube"),
    C("yt_foxnews", "Fox News (YouTube)", "https://www.youtube.com/@FoxNews", YT + "UCXIJgqnII2ZOINSWNOGFThA", "international", "mainstream", "US", "en", 1.3, 0.8, kind="youtube"),
    C("yt_cnn", "CNN (YouTube)", "https://www.youtube.com/@CNN", YT + "UCupvZG-5ko_eiXAupbDfxWw", "international", "mainstream", "US", "en", -0.7, 0.9, kind="youtube"),
    # --- Mediathek (Sendungen) ---
    C("mt_tagesschau20", "tagesschau 20 Uhr (Mediathek)", "https://www.tagesschau.de", None, "oeffentlich_rechtlich", "public", "DE", "de", -0.3, 1,
      kind="mediathek", transcribe=True, media_config={"queries": [{"topic": "tagesschau", "title": "20:00 Uhr", "channel": "ARD"}], "min_duration": 600}),
    C("mt_tagesthemen", "tagesthemen (Mediathek)", "https://www.tagesschau.de", None, "oeffentlich_rechtlich", "public", "DE", "de", -0.3, 1,
      kind="mediathek", transcribe=True, media_config={"queries": [{"topic": "tagesthemen", "channel": "ARD"}], "min_duration": 900}),
    C("mt_heutejournal", "heute journal (Mediathek)", "https://www.zdf.de", None, "oeffentlich_rechtlich", "public", "DE", "de", -0.3, 1,
      kind="mediathek", transcribe=True, media_config={"queries": [{"topic": "heute journal", "channel": "ZDF"}], "min_duration": 900}),
    C("mt_lanz", "Markus Lanz (Mediathek)", "https://www.zdf.de", None, "oeffentlich_rechtlich", "public", "DE", "de", -0.2, 1,
      kind="mediathek", transcribe=True, media_config={"queries": [{"topic": "Markus Lanz", "channel": "ZDF"}], "min_duration": 1800}),
    C("mt_miosga", "Caren Miosga (Mediathek)", "https://www.ardmediathek.de", None, "oeffentlich_rechtlich", "public", "DE", "de", -0.3, 1,
      kind="mediathek", transcribe=True, media_config={"queries": [{"topic": "Caren Miosga", "channel": "ARD"}], "min_duration": 1800}),
    C("mt_illner", "maybrit illner (Mediathek)", "https://www.zdf.de", None, "oeffentlich_rechtlich", "public", "DE", "de", -0.2, 1,
      kind="mediathek", transcribe=True, media_config={"queries": [{"topic": "maybrit illner", "channel": "ZDF"}], "min_duration": 1800}),
    # --- Podcasts ---
    C("pod_lage", "Lage der Nation (Podcast)", "https://lagedernation.org", "https://feeds.lagedernation.org/feeds/ldn-mp3.xml", "leitmedien_links", "alternative", "DE", "de", -0.6, 0.6, kind="podcast", transcribe=True),
    C("pod_11km", "11KM – tagesschau-Podcast", "https://www.tagesschau.de", "https://www.tagesschau.de/multimedia/podcast/11km/podcast-11km-100~podcast.xml", "oeffentlich_rechtlich", "public", "DE", "de", -0.3, 1, kind="podcast", transcribe=True),
    C("pod_ndrcoronakrieg", "Streitkräfte und Strategien (NDR)", "https://www.ndr.de", "https://www.ndr.de/nachrichten/info/podcast4510.xml", "oeffentlich_rechtlich", "public", "DE", "de", -0.2, 1, kind="podcast", transcribe=True),
    C("pod_tichy", "Tichys Einblick Talk (Podcast)", "https://www.tichyseinblick.de", "https://tichyseinblick.podigee.io/feed/mp3", "alternativ_rechts", "alternative", "DE", "de", 1.3, 0.3, kind="podcast", transcribe=True),
]


async def check(client: httpx.AsyncClient, c: dict) -> tuple[dict, str]:
    if c.get("kind") == "mediathek":
        from app.ingest import mediathek

        try:
            e = await mediathek.fetch(client, c["media_config"], size=5)
            subs = sum(1 for x in e if x["media_url"] and not x["media_url"].endswith(".mp4"))
            return c, f"ok {len(e)} Sendungen, {subs} mit Untertiteln" if e else "leer"
        except Exception as ex:  # noqa: BLE001
            return c, f"FEHLER {type(ex).__name__}"
    try:
        r = await client.get(c["feeds"][0])
        r.raise_for_status()
        now = datetime.now(UTC)
        entries = parse_entries(r.content, now)
        recent = [e for e in entries if e["published_at"] >= now - timedelta(days=7)]
        if not recent:
            return c, f"keine aktuellen Einträge ({len(entries)} gesamt)"
        imgs = sum(1 for e in recent if e.get("image_url"))
        media = sum(1 for e in recent if e.get("media_type") != "text")
        return c, f"ok {len(recent)} aktuell, {imgs} mit Bild, {media} Medien"
    except Exception as ex:  # noqa: BLE001
        return c, f"FEHLER {type(ex).__name__}: {str(ex)[:60]}"


async def main() -> None:
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (compatible; Parallax/1.0)"}) as client:
        results = await asyncio.gather(*(check(client, c) for c in CANDIDATES))
    ok = []
    for c, res in results:
        print(f"{'✓' if res.startswith('ok') else '✗'} {c['slug']:22} {res}", file=sys.stderr)
        if res.startswith("ok"):
            ok.append(c)
    json.dump(ok, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    asyncio.run(main())
