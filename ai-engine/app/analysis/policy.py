"""Government policy and regulation that helps (tailwind) or hurts (headwind) a company's industry.

Three kinds of evidence, kept apart on the page:
1. POLICIES - a hand-checked list of measures in force or announced, each with a source and status. Review it every
   quarter and update CHECKED; the page warns once it is older than STALE_DAYS.
2. Headlines - policy news from publisher and regulator feeds that mentions the industry (kept for 120 days).
3. What management itself said about policy on recent earnings calls.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta

from ..data_sources import news
from ..db import now_iso, store

CHECKED = "2026-12-18"
STALE_DAYS = 90

# tag -> (what the industry text must match, words that make a policy headline about this industry)
TAGS = {
    "cables": (r"\bcables?\b|wires? & cables", r"cables?\b|wires? and cables|transmission line|power grid"),
    "power_equipment": (r"heavy electrical|electrical equipment|transformer|switchgear|other electrical",
                        r"transformer|smart meter|discom|power equipment|power transmission|power grid"),
    "electronics": (r"consumer electronics|electronic components?|\bems\b|computers - hardware|semiconductor",
                    r"electronics|mobile phone|smartphone|semiconductor|\bchips?\b|\bECMS\b"),
    "appliances": (r"household appliances|consumer electronics|air condition", r"air conditioner|appliance|white goods|refrigerator|television"),
    "capital_goods": (r"industrial products|industrial manufacturing|compressors|pumps|heavy electrical|civil construction", r"capital goods"),
    "construction": (r"construction|infrastructure|\bepc\b", r"highway|road project|infrastructure|railway|metro rail|\bcapex\b|NHAI"),
    "cement": (r"cement", r"cement"),
    "steel": (r"iron & steel(?! products)|ferrous metals", r"\bsteel\b"),
    "real_estate": (r"realty|residential|real estate", r"housing|real estate|realty|home loan|\bRERA\b"),
    "bank": (r"\bbanks?\b", r"\bbanks?\b|\bCRR\b|\bECL\b|priority sector"),
    "nbfc": (r"\bnbfc\b|non banking financial|housing finance|microfinance|investment company", r"\bNBFCs?\b|housing finance|microfinance|gold loan"),
    "gold_loan": (r"gold loan", r"gold loan"),
    "capital_markets": (r"capital markets|stockbroking|exchange and data|depositor(?:y|ies)|asset management",
                        r"\bF&O\b|derivatives?\b|\bSTT\b|stock ?brokers?|mutual fund|stock exchange"),
    "insurance": (r"insurance", r"insurance|insurers?|\bIRDAI\b"),
    "it": (r"software|\bit\b enabled|it - services", r"H-?1B|IT services|outsourc|software services"),
    "pharma": (r"pharmaceutical|biotech", r"pharma|\bdrugs?\b|medicines?\b|\bUSFDA\b"),
    "hospital": (r"hospital|healthcare service", r"hospital|healthcare|Ayushman|medical device"),
    "cars": (r"passenger cars", r"\bcars?\b|passenger vehicle|\bCAFE\b|automobile|\bEVs?\b|auto industry"),
    "two_wheelers": (r"2/3 wheelers", r"two-wheeler|motorcycle|scooter|\bEVs?\b|auto industry"),
    "auto_parts": (r"auto components|tyres", r"auto (?:parts|components)|tyre|\bEVs?\b|automobile|auto industry"),
    "commercial_vehicles": (r"commercial vehicles|tractors", r"\btrucks?\b|\bbuses\b|tractor|commercial vehicle"),
    "defence": (r"defen[cs]e|aerospace|explosives|shipbuilding", r"defence|missile|\bDRDO\b|fighter jet|warship"),
    "rail": (r"railway", r"railway|vande bharat|metro rail"),
    "solar": (r"solar|renewable", r"solar|renewable|\bALMM\b|wind energy|green energy"),
    "power": (r"power generation|integrated power|power distribution|power - ", r"electricity|power sector|discom|\bcoal\b|renewable"),
    "telecom": (r"telecom - services|cellular", r"telecom|spectrum|\bAGR\b|\bTRAI\b|\b5G\b"),
    "telecom_equipment": (r"telecom - equipment", r"telecom|BharatNet|optical fib|\b5G\b"),
    "textiles": (r"textile|garment|apparel|footwear|leather", r"textile|apparel|garment|cotton|footwear|leather"),
    "jewellery": (r"\bgems\b|jewel", r"\bgold\b|jewel|diamond"),
    "chemicals": (r"chemicals|dyes", r"\bchemicals?\b|petrochemical"),
    "fertiliser": (r"fertili[sz]er|agrochemical|pesticide", r"fertili[sz]er|urea|\bDAP\b|agrochem"),
    "sugar": (r"\bsugar\b", r"sugar|ethanol"),
    "tobacco": (r"tobacco|cigarette", r"tobacco|cigarette"),
    "fmcg": (r"fast moving|personal (?:care|products)|food products|fmcg|packaged foods|beverages", r"\bFMCG\b|packaged food|edible oil|\bFSSAI\b"),
    "fuel": (r"refiner|petroleum|gas transmission|\blpg\b|oil exploration", r"petrol|diesel|crude|\bLPG\b|natural gas|oil marketing|windfall"),
}

# companies whose industry label hides what they do. Names are used only here: "Solar Industries" makes explosives.
NAME_TAGS = {"gold_loan": r"muthoot fin|manappuram", "solar": r"waaree|premier energies|vikram solar",
             "tobacco": r"\bitc\b|godfrey phillips|vst industries"}

_GST = ("Government GST reform document (PIB)", "https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/sep/doc202594628401.pdf")
_REPO = ("Upstox News", "https://upstox.com/news/market-news/economy/rbi-mpc-meeting-live-updates-governor-sanjay-malhotra-speech-address-highlights-repo-rate-december-4-2026/liveblog-204453/")
_USDEAL = ("Al Jazeera", "https://www.aljazeera.com/economy/2026/12/14/us-and-india-announce-trade-deal-at-g20-summit")
_EU = ("European Commission", "https://ec.europa.eu/commission/presscorner/detail/en/ip_26_2838")

# effect: tailwind | headwind | mixed. match / exclude: optional extra test on the industry text + company name.
POLICIES = [
    dict(tags=["cables", "power_equipment"], effect="tailwind", title="Power transmission build-out to 2032", status="In progress",
         why="The government has put the transmission investment opportunity at about ₹9.15 lakh crore by 2032. New lines and substations need cables, conductors and transformers.",
         source=("Business Today", "https://www.businesstoday.in/latest/economy/story/centre-targets-rs-915-lakh-crore-investment-opportunity-in-transmission-sector-by-2032-450046-2024-10-15")),
    dict(tags=["cables", "power_equipment"], effect="tailwind", title="Ministry of Power budget up 39% for FY27", status="In force, FY27",
         why="The budget is ₹29,997 crore, and a large share goes to upgrading state distribution networks. That supports orders for cables, transformers and meters.",
         source=("PRS Legislative Research", "https://prsindia.org/budgets/parliament/demand-for-grants-2026-27-analysis-power-and-new-renewable-energy")),
    dict(tags=["power_equipment"], effect="headwind", title="Smart-meter rollout running late", status="Ongoing",
         why="Rating agency ICRA reports delays in installing meters under the government programme. Orders and payments can arrive later than companies plan.",
         source=("ICRA", "https://www.icra.in/Research/ViewResearchReport/smart-meter-rollout-faces-execution-delays-payment-track-record-under-ddf-yet-to-be-established/7080")),
    dict(tags=["construction", "cement", "steel", "capital_goods", "rail", "cables", "commercial_vehicles"], effect="tailwind",
         title="Central capital spending of ₹12.2 lakh crore in FY27", status="In force, FY27",
         why="The Budget raised capital spending by about 11% over the previous year's revised estimate, led by roads and railways. That supports orders across the infrastructure chain.",
         source=("Business Standard", "https://www.business-standard.com/budget/news/union-budget-2026-infra-push-capex-rises-12-2-trillion-126020100385_1.html")),
    dict(tags=["electronics"], effect="tailwind", title="Electronics component scheme raised to ₹40,000 crore", status="In force",
         why="The Budget lifted the outlay from ₹22,919 crore. It rewards making components in India rather than only assembling them.",
         source=("Business Today", "https://www.businesstoday.in/union-budget/news/story/electronics-component-scheme-gets-rs-40000-crore-boost-to-deepen-indias-manufacturing-value-chain-513999-2026-02-01")),
    dict(tags=["electronics"], effect="tailwind", title="Mobile Phone Manufacturing Scheme, ₹62,500 crore", status="In force, FY27 to FY31",
         why="It replaces the phone incentive that ended in March 2026. Reported rates of 2.25% to 5% are below the old scheme's 4% to 6%, so support per phone is smaller.",
         source=("Prime Minister's Office", "https://www.pmindia.gov.in/en/news_updates/cabinet-approves-mobile-phone-manufacturing-scheme-mpms/")),
    dict(tags=["appliances"], effect="tailwind", title="GST on air conditioners and TVs cut from 28% to 18%", status="In force since 22 Sep 2025",
         why="Lower shelf prices help demand. The cut is more than a year old, so growth rates now compare with the lower price.", source=_GST),
    dict(tags=["cement"], effect="tailwind", title="GST on cement cut from 28% to 18%", status="In force since 22 Sep 2025",
         why="Cheaper cement lowers the cost of building. How much producers keep depends on how much of the cut they pass on.", source=_GST),
    dict(tags=["cars", "two_wheelers", "auto_parts"], effect="tailwind", title="Lower GST on small cars and on two-wheelers up to 350cc", status="In force since 22 Sep 2025",
         why="The rate fell from 28% to 18%. Motorcycles above 350cc do not get the cut.", source=_GST),
    dict(tags=["fmcg"], effect="tailwind", title="GST on everyday goods cut to 5%", status="In force since 22 Sep 2025",
         why="Soaps, shampoos, toothpaste and many packaged foods moved down to 5%. Lower prices help volumes, and the cut is now more than a year old.", source=_GST),
    dict(tags=["commercial_vehicles"], match=r"commercial vehicles", effect="tailwind", title="GST on trucks and buses cut from 28% to 18%", status="In force since 22 Sep 2025",
         why="Lower prices make it cheaper for fleet owners to replace old vehicles.", source=_GST),
    dict(tags=["commercial_vehicles"], match=r"tractor", effect="tailwind", title="GST on tractors cut from 12% to 5%", status="In force since 22 Sep 2025",
         why="Tractors became cheaper for farmers, and tyres and parts moved from 18% to 5%.", source=_GST),
    dict(tags=["insurance"], match=r"life|health", exclude=r"general insurance", effect="tailwind", title="No GST on individual life and health insurance",
         status="In force since 22 Sep 2025", why="Policies became cheaper to buy, which helps demand.", source=_GST),
    dict(tags=["insurance"], effect="mixed", title="100% foreign ownership of insurers allowed", status="In force since 5 Feb 2026",
         why="Insurers can raise foreign capital more easily. Easier entry also means tougher competition, and the regulator gained powers over commissions.",
         source=("Skadden", "https://www.skadden.com/insights/publications/2026/02/indias-landmark-insurance-sector-reforms")),
    dict(tags=["real_estate", "nbfc", "cars", "two_wheelers", "commercial_vehicles"], effect="headwind", title="RBI raised the repo rate to 6.00%", status="In force since 4 Dec 2026",
         why="The rate rose by half a percentage point and the RBI described its stance as calibrated tightening. Dearer loans slow home and vehicle purchases and raise lenders' borrowing costs.",
         source=_REPO),
    dict(tags=["bank"], effect="mixed", title="RBI raised the repo rate to 6.00%", status="In force since 4 Dec 2026",
         why="Floating-rate loans usually reprice faster than deposits, which helps margins at first. Later, deposits cost more, bond values fall and loan demand can slow.", source=_REPO),
    dict(tags=["bank"], effect="headwind", title="Expected-credit-loss provisioning for banks", status="From 1 Apr 2027",
         why="Banks must set money aside for loans before they go bad. The first-time impact is charged to opening reserves, which lowers capital.",
         source=("Business Standard", "https://www.business-standard.com/finance/news/rbi-to-roll-out-ecl-based-provisioning-framework-from-april-2027-126042701330_1.html")),
    dict(tags=["gold_loan"], effect="mixed", title="RBI's rules for lending against gold", status="In force, compliance due by 1 Apr 2026",
         why="One set of rules now covers loans against gold and silver, including how much can be lent against them. Lenders had to change renewals and valuation to comply.",
         source=("Reserve Bank of India", "https://www.rbi.org.in/Scripts/NotificationUser.aspx?Id=12859")),
    dict(tags=["capital_markets"], exclude=r"asset management", effect="headwind", title="Higher transaction tax on futures and options", status="In force since 1 Apr 2026",
         why="The tax rose to 0.05% on futures and 0.15% on option premiums. Higher trading costs can reduce derivatives volumes, a main income source for exchanges and brokers.",
         source=("Business Today", "https://www.businesstoday.in/markets/story/stt-hike-on-fo-trades-to-take-effect-from-april-1-trading-costs-to-rise-522428-2026-03-26")),
    dict(tags=["capital_markets"], exclude=r"asset management", effect="mixed", title="One weekly index expiry per exchange", status="In force",
         why="The limit holds back options volumes. SEBI's chairman has said no further curbs are being considered, which removes some uncertainty.",
         source=("Angel One", "https://www.angelone.in/news/market-updates/following-stt-hike-sebi-chair-signals-no-near-term-plans-for-f-o-market-restrictions")),
    dict(tags=["it"], effect="headwind", title="US $100,000 fee on new H-1B visas", status="Extended to Sep 2027, challenged in US courts",
         why="Sending new staff to the US costs far more. Industry body Nasscom calls the impact marginal, because large firms now hire more people locally.",
         source=("Business Standard", "https://www.business-standard.com/immigration/h-1b-shock-continues-100-000-fee-extended-through-september-2027-126092200230_1.html")),
    dict(tags=["textiles", "jewellery"], effect="tailwind", title="India-US interim trade deal", status="Announced 14 Dec 2026, not yet in force",
         why="Reports put the US tariff on Indian goods at 17%, and the government says labour-intensive exports get better terms than rivals. It matters only if the company exports to the US.",
         source=_USDEAL),
    dict(tags=["auto_parts", "chemicals"], exclude=r"explosives", effect="mixed", title="India-US interim trade deal", status="Announced 14 Dec 2026, not yet in force",
         why="Reports put the US tariff on Indian goods at 17%, lower than the 2025 peak but not zero. Product-level terms for this industry were not clear when this was checked.",
         source=_USDEAL),
    dict(tags=["pharma"], effect="tailwind", title="Indian generics keep duty-free access to the US", status="Part of the trade deal of 14 Dec 2026",
         why="The deal retains duty-free entry for generic medicines, a major export for many Indian drug makers.",
         source=("Business Standard", "https://www.business-standard.com/amp/industry/news/india-us-trade-deal-generic-drug-exports-tariff-free-access-medtech-126121500508_1.html")),
    dict(tags=["pharma"], effect="headwind", title="US tariff of up to 100% on patented medicines", status="In force, generics under review",
         why="Branded and specialty exports can be hit. Generics are exempt, but the US Commerce Department was asked in April 2026 to report within a year on them too.",
         source=("India Briefing", "https://www.india-briefing.com/news/us-patented-pharma-tariff-2026-india-generic-drug-exports-exempted-43899.html")),
    dict(tags=["pharma"], effect="tailwind", title="Biopharma SHAKTI, ₹10,000 crore over five years", status="Announced in Budget 2026-27",
         why="The programme supports biologics and biosimilars made in India. Companies already investing in them stand to gain most.",
         source=("All India Radio News", "https://www.newsonair.gov.in/government-proposes-biopharma-shakti-initiative-to-boost-indias-biopharmaceutical-sector")),
    dict(tags=["textiles", "jewellery"], effect="tailwind", title="India-EU free trade agreement", status="Signed 16 Dec 2026, expected in force in 2027",
         why="About 90% of Indian exports by value would enter the EU duty-free from the first day, including labour-intensive goods. The European Parliament must still approve it.",
         source=_EU),
    dict(tags=["cars"], effect="headwind", title="Lower import duty on EU cars", status="Signed 16 Dec 2026, expected in force in 2027",
         why="Duty on EU-built cars falls from as much as 110% to 10% within a yearly quota of 250,000. The pressure falls mainly on premium models.", source=_EU),
    dict(tags=["cars"], effect="mixed", title="Tighter fuel-efficiency rules (CAFE III)", status="From 1 Apr 2027",
         why="Targets tighten through March 2032. Electric cars earn triple credits that can be traded, so makers with strong electric ranges gain and the others pay.",
         source=("Autocar Professional", "https://www.autocarpro.in/news/new-cafe-iii-rules-give-evs-3x-credit-allow-credit-trading-134973")),
    dict(tags=["cars", "two_wheelers", "auto_parts", "commercial_vehicles"], effect="tailwind", title="Auto production incentive raised to ₹5,940 crore", status="In force, FY27",
         why="The scheme pays approved makers of advanced and electric vehicles and parts. Check whether the company is one of them.",
         source=("Business Today", "https://www.businesstoday.in/amp/union-budget/story/union-budget-2026-pli-auto-allocation-doubled-to-rs-5940-crore-battery-scheme-sees-steep-cut-514088-2026-02-01")),
    dict(tags=["steel"], effect="tailwind", title="Safeguard duty on flat steel imports", status="11.5% until Apr 2027, then 11%",
         why="The duty protects Indian prices from cheap imports. It steps down each year.",
         source=("Outlook Business", "https://www.outlookbusiness.com/economy-and-policy/india-imposes-safeguard-duty-for-3-years-on-certain-steel-products")),
    dict(tags=["defence"], effect="tailwind", title="Defence capital budget of ₹2.19 lakh crore, up about 22%", status="In force, FY27",
         why="About 75% of the money for new equipment is set aside for Indian industry. Orders can take years to turn into revenue.",
         source=("PRS Legislative Research", "https://prsindia.org/budgets/parliament/demand-for-grants-2026-27-analysis-defence")),
    dict(tags=["solar"], effect="mixed", title="Indian-made solar cells required (ALMM List-II)", status="In force since 1 Jun 2026",
         why="Domestic cell makers gain protected demand. Developers, and module makers without their own cells, face tighter supply and higher costs.",
         source=("Taiyang News", "https://taiyangnews.info/markets/india-enforces-almm-list-ii-for-solar-cells")),
    dict(tags=["telecom"], match=r"vodafone idea", effect="tailwind", title="Relief on Vodafone Idea's AGR dues", status="In force",
         why="Dues were cut by about 27% to roughly ₹64,046 crore, with payment spread to FY41.",
         source=("Outlook Business", "https://www.outlookbusiness.com/markets/after-27-agr-cut-heres-what-vodafone-idea-still-needs-to-pay")),
    dict(tags=["tobacco"], effect="headwind", title="Higher excise on cigarettes plus 40% GST", status="In force since 1 Feb 2026",
         why="Excise is now ₹2,050 to ₹8,500 per 1,000 sticks. Companies raised prices to recover it, which puts volumes at risk.",
         source=("Business Standard", "https://www.business-standard.com/markets/news/tobacco-stocks-tank-as-new-taxes-come-into-effect-from-feb-126010100801_1.html")),
    dict(tags=["sugar"], effect="headwind", title="No sugar may be diverted to ethanol in 2026-27", status="In force, Nov 2026 to Oct 2027",
         why="Mills lose income from ethanol made directly from cane juice and B-heavy molasses.",
         source=("Business Today", "https://businesstoday.in/india/story/2026-27-supply-season-government-sets-sugar-diversion-for-ethanol-to-zero-heres-why-562257-2026-10-17")),
    dict(tags=["chemicals"], exclude=r"explosives", effect="tailwind", title="Three dedicated chemical parks, ₹600 crore", status="Announced in Budget 2026-27",
         why="Shared infrastructure should lower costs for new plants. The sum is small, so any effect is long term.",
         source=("Business Standard", "https://www.business-standard.com/budget/news/budget-2026-rs-600-crore-chemical-parks-scheme-three-dedicated-clusters-126020100412_1.html")),
]


def tags_for(industry: str, name: str = "") -> list[str]:
    return [k for k, (rx, _) in TAGS.items() if re.search(rx, industry or "", re.I)
            or k in NAME_TAGS and re.search(NAME_TAGS[k], name or "", re.I)]


def standing(tags: list[str], text: str) -> list[dict]:
    out = []
    for p in POLICIES:
        if not set(p["tags"]) & set(tags):
            continue
        if p.get("match") and not re.search(p["match"], text, re.I):
            continue
        if p.get("exclude") and re.search(p["exclude"], text, re.I):
            continue
        out.append({"title": p["title"], "effect": p["effect"], "status": p["status"], "why": p["why"],
                    "source": p["source"][0], "url": p["source"][1]})
    return sorted(out, key=lambda x: ("tailwind", "headwind", "mixed").index(x["effect"]))


# ------------------------------------------------------------------ live headlines

FEEDS = [
    ("Economic Times", "https://economictimes.indiatimes.com/news/economy/policy/rssfeeds/1106944246.cms"),
    ("Economic Times", "https://economictimes.indiatimes.com/industry/rssfeeds/13352306.cms"),
    ("Mint", "https://www.livemint.com/rss/economy"),
    ("Mint", "https://www.livemint.com/rss/industry"),
    ("Business Standard", "https://www.business-standard.com/rss/economy-102.rss"),
    ("Business Standard", "https://www.business-standard.com/rss/industry-217.rss"),
]
REGULATOR_FEEDS = [("RBI", "https://www.rbi.org.in/pressreleases_rss.xml", {"bank", "nbfc", "gold_loan"}),
                   ("SEBI", "https://www.sebi.gov.in/sebirss.xml", {"capital_markets"})]

GOV = re.compile(r"\b(govt|government|centre|cabinet|ministry|minister|parliament|union budget|polic(?:y|ies)|scheme|PLI|subsid\w+|"
                 r"dut(?:y|ies)|tariffs?|GST|tax(?:es)?|cess|excise|levy|RBI|SEBI|TRAI|IRDAI|CCI|DGFT|DGTR|BIS|QCO|USFDA|NPPA|FSSAI|"
                 r"regulat\w+|norms?|rules|mandate\w*|notif\w+|ban(?:s|ned)?|curbs?|quota|trade (?:deal|pact|agreement)|FTA|"
                 r"anti-dumping|safeguard|incentives?|licen[cs]\w+|H-?1B|repo)\b", re.I)
_LEVY = r"(?:import |customs? |excise |export )?(?:duty|duties|tax|taxes|GST|tariffs?|cess|levy)"
HELPS = re.compile(rf"\b(?:(?:cuts?|reduc\w+|lowers?|waives?|scraps?|removes?|exempts?) (?:\w+ ){{0,3}}{_LEVY}|(?:duty|tax|GST|tariff)[- ](?:cut|relief|exemption|free)|"
                   r"incentives?|subsid(?:y|ies)|PLI|approves?|approval|clears|cleared|boosts?|relief|eases?|eased|relax\w*|outlay|promotes?)\b", re.I)
HURTS = re.compile(rf"\b(?:(?:hikes?|rais\w+|imposes?|increases?|levies) (?:\w+ ){{0,3}}(?:{_LEVY}|repo|rates?)|(?:duty|tax|GST|tariff|rate)[- ]hikes?|"
                   r"bans?|banned|curbs?|crackdown|penal\w+|restrict\w*|tighten\w*|stricter|probe|price cap|price control|"
                   r"show[- ]cause|delay\w*|rejects?|halts?|suspend\w*)\b", re.I)
# duties on imports protect Indian producers, which is how they are read here
PROTECTS = re.compile(r"\b(?:impos\w+|levies|extends?|notif\w+)\b.*\b(?:anti-dumping|safeguard|countervailing|minimum import price)\b", re.I)
# not decided yet, or a request: too early to call it a help or a hurt
UNSURE = re.compile(r"\b(no|not|denies|rules out|unlikely|won't|seeks?|urges?|demands?|wants?|calls? for|may|could|considers?|mulls?|"
                    r"likely|plans?|planning|radar|examin\w+|looks? to|eyes?|set to|talks|proposes?|proposal|expected|should|if|why|how)\b|\?", re.I)


def effect_of(title: str) -> str:
    """Rule-based reading of a headline: tailwind, headwind, or watch when it is unclear, undecided or both."""
    up, down = bool(HELPS.search(title)), bool(HURTS.search(title))
    if PROTECTS.search(title) and not UNSURE.search(title):
        return "tailwind"
    if up == down or UNSURE.search(title):
        return "watch"
    return "tailwind" if up else "headwind"


def _remember(items: list[dict]) -> list[dict]:
    """RSS feeds only hold a few days, so policy items are kept for 120 days and returned with the older ones."""
    col = store["policy_news"]
    known = {d["_id"] for d in col.find({})}
    for i in items:
        _id = hashlib.sha1((i.get("url") or i["title"]).encode()).hexdigest()[:24]
        if _id not in known:
            known.add(_id)
            doc = {"_id": _id, "title": i["title"], "url": i.get("url"), "date": i.get("date"), "source": i.get("source"), "created_at": now_iso()}
            col.update_one({"_id": _id}, doc, upsert=True)
    cutoff = (date.today() - timedelta(days=120)).isoformat()
    out = []
    for d in col.find({}):
        if (d.get("date") or d["created_at"]) < cutoff:
            col.delete_one({"_id": d["_id"]})
        else:
            out.append(d)
    return out


def headlines(tags: list[str], limit: int = 12) -> list[dict]:
    if not tags:
        return []
    rx = re.compile("|".join(f"(?:{TAGS[t][1]})" for t in tags), re.I)
    pool = _remember([i for s, u in FEEDS for i in news._feed(s, u) if i.get("title") and GOV.search(i["title"])])
    for s, u, for_tags in REGULATOR_FEEDS:
        if for_tags & set(tags):
            pool += [i for i in news._feed(s, u) if i.get("title") and re.search(
                r"direction|norms|rules|circular|regulation|policy rate|guideline|framework|consultation|amend", i["title"], re.I)]
    out, seen = [], set()
    for i in sorted(pool, key=lambda x: x.get("date") or "", reverse=True):
        key = re.sub(r"\W+", "", i["title"].lower())[:60]
        if key in seen or not rx.search(i["title"]):
            continue
        seen.add(key)
        out.append({"date": i.get("date"), "source": i.get("source"), "title": i["title"], "url": i.get("url"), "effect": effect_of(i["title"])})
    return out[:limit]


# ------------------------------------------------------------------ management on policy

POLICY_TALK = re.compile(r"\b(government (?:polic\w+|spending|push|initiative\w*|scheme\w*|capex)|polic(?:y|ies) (?:support|change|push|environment)|"
                         r"PLI|subsid(?:y|ies)|GST|customs? dut\w+|import dut\w+|anti-dumping|BIS|QCO|regulations?|regulatory (?:change|approval|clarity|uncertainty)|RBI|SEBI|USFDA|"
                         r"union budget|tariffs?|RDSS|labou?r codes?|trade deal|FTA)\b", re.I)


def _period(doc: dict) -> tuple:
    p = (doc.get("extract") or {}).get("period") or {}
    return (p.get("fy") or 0, p.get("q") or 0)


def on_calls(company_id: str, limit: int = 6) -> list[dict]:
    """Policy remarks by management, newest call first, from the transcripts already read for the Management Commentary tab."""
    docs = sorted(store["transcript_extracts"].find({"company_id": company_id}), key=_period, reverse=True)[:6]
    out, seen = [], set()
    for d in docs:
        ex, n = d.get("extract") or {}, 0
        period = ex.get("period") or {}
        for field, view in (("concerns", "concern"), ("highlights", "positive"), ("forward_statements", "outlook"), ("updates", "update")):
            for text in ex.get(field) or []:
                key = text[:60].lower() if isinstance(text, str) else ""
                if n < 3 and len(key) >= 40 and key not in seen and POLICY_TALK.search(text):
                    seen.add(key)
                    n += 1
                    out.append({"quarter": period.get("label"), "date": d.get("date"), "view": view, "quote": text[:420], "url": d.get("url")})
    return out[:limit]


def build(ds: dict, name: str, industry: str | None = None) -> dict:
    # Tijori's sector is broad ("Asset management & exchanges"), so it is only a fallback
    text = " | ".join(t for t in (ds.get("sector"), ds.get("industry"), industry) if t) or ds.get("tijori_sector") or ""
    tags = tags_for(text, name)
    policies = standing(tags, f"{text} | {name}")
    return {"available": True, "industry": ds.get("industry") or industry or ds.get("sector"), "tags": tags, "policies": policies,
            "counts": {e: sum(p["effect"] == e for p in policies) for e in ("tailwind", "headwind", "mixed")},
            "checked": CHECKED, "stale": (date.today() - date.fromisoformat(CHECKED)).days > STALE_DAYS,
            "headlines": headlines(tags)}
