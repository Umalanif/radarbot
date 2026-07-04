from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Optional
from urllib.parse import urlparse

from models import Lead, RadarSource

CORE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "telegram bot": (
        "telegram bot",
        "telegram bots",
        "telegram mini app",
        "mini app",
        "телеграм бот",
        "тг бот",
        "chatbot",
        "чат-бот",
        "нужен бот",
        "нужен telegram bot",
        "нужен телеграм бот",
        "нужен тг бот",
        "сделать бота",
        "сделать телеграм бота",
        "сделать telegram bot",
        "написать бота",
        "написать телеграм бота",
        "написать telegram bot",
        "разработать бота",
        "разработать телеграм бота",
        "разработать telegram bot",
    ),
    "node.js": ("node.js", "nodejs", "nestjs", "express.js", "expressjs"),
    "typescript": ("typescript", "ts backend", "typescript backend"),
    "backend": ("backend", "back-end", "server-side", "бэкенд"),
    "api integration": (
        "api integration",
        "api integrations",
        "integrate api",
        "интеграция api",
        "интеграция по api",
        "интеграция через api",
        "подключить api",
        "настроить api",
        "api sync",
        "синхронизация через api",
        "webhook",
    ),
    "rest api": ("rest api", "restful api"),
    "graphql": ("graphql",),
    "web scraping": ("web scraping", "scraping", "scraper", "веб-скрапинг"),
    "parser": ("parser", "parsing", "парсер", "парсинг"),
    "data extraction": ("data extraction", "extract data"),
    "automation": ("automation", "automate", "workflow automation", "автоматизация", "автоматизировать"),
    "browser automation": ("browser automation",),
    "playwright": ("playwright",),
    "puppeteer": ("puppeteer",),
    "hubspot": ("hubspot",),
    "getcourse": ("getcourse",),
    "google sheets api": ("google sheets api", "google sheets integration"),
    "airtable": ("airtable",),
    "n8n": ("n8n",),
    "make": (" make.com", " make ", "make scenario"),
    "zapier": ("zapier",),
    "openai": ("openai", "chatgpt api"),
    "llm": ("llm", "large language model"),
    "ai agent": ("ai agent", "agentic workflow"),
    "chrome extension": ("chrome extension", "browser extension"),
    "discord bot": ("discord bot", "discord.js bot"),
    "analytics": ("analytics",),
    "dashboard": ("dashboard",),
    "hiring": ("[hiring]", " hiring ", "[task]", " paid "),
    "developer search": ("looking for developer", "looking for a developer", "need developer", "need a developer"),
    "contract": (" contractor ", " contract ", "contractor", "contract"),
    "monitoring": (" monitoring ", " monitor ", "monitoring"),
    "trading bot": ("trading bot", "trading bots"),
    "ai workflow": ("ai workflow", "ai workflows"),
    "web3": (" web3 ",),
}

WEB3_KEYWORDS: dict[str, tuple[str, ...]] = {
    "smart contract audit": ("smart contract audit", "contract audit"),
    "security review": ("security review",),
    "solidity security review": ("solidity security review",),
    "contract vulnerability analysis": ("contract vulnerability analysis", "vulnerability analysis"),
    "audit report": ("audit report",),
    "foundry tests": ("foundry tests", "foundry test", "foundry"),
    "hardhat tests": ("hardhat tests", "hardhat test", "hardhat"),
    "slither": ("slither",),
    "mythril": ("mythril",),
    "echidna": ("echidna",),
    "invariant testing": ("invariant testing", "invariant test"),
    "exploit reproduction for audit": ("exploit reproduction",),
    "wallet tracking": ("wallet tracking", "wallet tracker", "wallet monitoring"),
    "transaction monitoring": ("transaction monitoring",),
    "on-chain analytics": ("on-chain analytics", "onchain analytics"),
    "blockchain parser": ("blockchain parser",),
    "etherscan api": ("etherscan api",),
    "solscan api": ("solscan api",),
    "dune": (" dune", "dune analytics"),
    "the graph": ("the graph",),
    "telegram alert bot": ("telegram alert bot",),
    "dex monitoring": ("dex monitoring", "dex monitor"),
    "cex monitoring": ("cex monitoring", "cex monitor"),
    "price monitoring": ("price monitoring", "price monitor"),
    "liquidity monitoring": ("liquidity monitoring", "liquidity monitor"),
    "whale alerts": ("whale alert", "whale alerts"),
    "trading signal bot": ("trading signal bot",),
    "trading automation": ("trading automation", "trade automation"),
    "sniper bot": ("sniper bot",),
    "token monitoring": ("token monitoring", "token monitor"),
}

PROFILE_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "backend": ("backend", "back-end", "server-side", "node.js", "nodejs", "nestjs", "express.js", "expressjs", "бэкенд"),
    "bot": (
        "telegram bot",
        "telegram bots",
        "telegram mini app",
        "mini app",
        "telegram alert bot",
        "телеграм бот",
        "тг бот",
        "chatbot",
        "чат-бот",
        "нужен бот",
        "написать бота",
        "разработать бота",
        "сделать бота",
    ),
    "api": (
        "api integration",
        "api integrations",
        "integrate api",
        "rest api",
        "restful api",
        "интеграция api",
        "интеграция по api",
        "интеграция через api",
        "подключить api",
        "настроить api",
        "api sync",
        "синхронизация через api",
        "webhook",
        "graphql",
        "crm integration",
        "google sheets api",
        "etherscan api",
        "solscan api",
    ),
    "scraping": (
        "web scraping",
        "scraping",
        "scraper",
        "parser",
        "parsing",
        "парсер",
        "парсинг",
        "data extraction",
        "browser automation",
        "playwright",
        "puppeteer",
        "blockchain parser",
    ),
    "automation": (
        "automation",
        "automate",
        "workflow automation",
        "автоматизация",
        "автоматизировать",
        "n8n",
        "zapier",
        " make.com",
        " make ",
        "make scenario",
        "hubspot",
        "getcourse",
    ),
    "web3 monitoring": (
        "wallet tracking",
        "transaction monitoring",
        "on-chain analytics",
        "onchain analytics",
        "telegram alert bot",
        "dex monitoring",
        "cex monitoring",
        "price monitoring",
        "liquidity monitoring",
        "whale alert",
        "whale alerts",
        "trading signal bot",
        "trading automation",
        "token monitoring",
        "discord bot",
        "ai workflow",
        "monitoring",
        "trading bot",
        "web3",
    ),
}

NEGATIVE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "full-time": ("full-time", "full time"),
    "office": ("office", "in-office"),
    "onsite": ("onsite", "on-site"),
    "hybrid": ("hybrid",),
    "internship": ("internship", "intern"),
    "hr vacancy": ("hr vacancy",),
    "recruiter": ("recruiter", "recruitment agency"),
    "wordpress-only": ("wordpress-only", "wordpress only"),
    "tilda-only": ("tilda-only", "tilda only"),
    "for hire": ("[for hire]", " for hire "),
    "resume": (" resume ",),
    "cv-only": ("cv only", "cv-only", "send cv only"),
    "unpaid": (" unpaid ", " unpaid internship "),
    "commission only": ("commission only",),
    "equity only": ("equity only",),
    "student project": ("student project", "students only"),
    "survey": (" survey ", "surveys"),
}

MARKETING_ADS_KEYWORDS: dict[str, tuple[str, ...]] = {
    "google ads": ("google ads",),
    "bing ads": ("bing ads",),
    "ppc": ("ppc", "pay per click"),
    "paid ads": ("paid ads",),
    "media buyer": ("media buyer", "media buying"),
    "performance marketing": ("performance marketing",),
    "seo": (" seo ", "search engine optimization"),
    "smm": ("smm", "social media marketing"),
    "meta ads": ("meta ads",),
    "facebook ads": ("facebook ads",),
    "tiktok ads": ("tiktok ads",),
    "ad campaign optimization": ("ad campaign optimization", "campaign optimization"),
}

FRONTEND_ONLY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "frontend-only": ("frontend-only", "frontend only", "front-end only"),
    "figma to react": ("figma to react",),
    "pixel-perfect": ("pixel-perfect", "pixel perfect"),
}

CREATIVE_MISMATCH_KEYWORDS: dict[str, tuple[str, ...]] = {
    "design": ("design", "designer"),
    "logo": ("logo",),
    "copywriting": ("copywriting", "copywriter"),
    "translation": ("translation", "translator"),
}

POSITIVE_TASK_ARCHETYPE_PHRASES: dict[str, tuple[str, ...]] = {
    "automation_task_match": ("automation", "automate", "workflow automation", "automation script", "power automate"),
    "api_integration_task_match": ("api integration", "integrate api", "rest api", "graphql", "api sync"),
    "webhook_task_match": ("webhook", "webhooks", "web hook"),
    "bot_task_match": ("chatbot", "discord bot", "slack bot", "support bot", "alert bot"),
    "telegram_bot_task_match": ("telegram bot", "telegram mini app", "mini app"),
    "crm_workflow_task_match": ("crm integration", "crm sync", "hubspot", "salesforce", "amocrm", "bitrix24"),
    "data_sync_export_task_match": ("data sync", "data export", "export sync", "etl", "google sheets api"),
    "scraping_task_match": ("web scraping", "scraping", "scraper", "parser", "data extraction"),
    "llm_workflow_task_match": ("llm", "openai", "chatgpt api", "ai workflow", "prompt engineering"),
    "backend_integration_task_match": ("backend integration", "backend workflow", "build backend", "service integration", "microservice"),
    "web3_security_or_bounty_match": ("bounty", "smart contract audit", "security review", "foundry", "hardhat", "wallet tracking"),
    "headless_commerce_api_match": ("storefront api", "headless commerce", "headless shopify", "shopify api"),
    "workflow_agent_match": ("ai agent", "agentic workflow", "automation agent", "workflow agent"),
}

SALES_ROLE_PHRASES = (
    " business development manager ",
    " bdm ",
    " appointment setter ",
    " sales closer ",
    " sales closure specialist ",
    " cold outreach specialist ",
    " outbound setter ",
    " lead generation specialist ",
    " lead generation role ",
    " apollo ",
    " smartlead ",
)

LEAD_GENERATION_CORE_PHRASES = (
    " lead generation ",
    " lead gen ",
    " lead generation task ",
    " prospecting ",
    " prospect list ",
    " prospect lists ",
    " linkedin leads ",
    " email list building ",
    " appointment setting ",
)

MANUAL_LEAD_GENERATION_MISMATCH_PHRASES = (
    " b2b marketing ",
    " sales ",
    " outreach ",
    " cold outreach ",
    " prospect list ",
    " prospect lists ",
    " data entry ",
    " manual research ",
    " linkedin leads ",
    " email list building ",
    " appointment setting ",
    " appointment setter ",
    " lead list building ",
    " manual lead list ",
)

LEAD_GENERATION_CORE_REGEXES = (
    re.compile(r"\blead generation\b", re.IGNORECASE),
    re.compile(r"\blead gen\b", re.IGNORECASE),
    re.compile(r"\bprospecting\b", re.IGNORECASE),
    re.compile(r"\bprospect lists?\b", re.IGNORECASE),
    re.compile(r"\blinkedin leads?\b", re.IGNORECASE),
    re.compile(r"\bemail list building\b", re.IGNORECASE),
    re.compile(r"\bappointment setting\b", re.IGNORECASE),
)

MANUAL_LEAD_GENERATION_MISMATCH_REGEXES = (
    re.compile(r"\bb2b marketing\b", re.IGNORECASE),
    re.compile(r"\bsales\b", re.IGNORECASE),
    re.compile(r"\boutreach\b", re.IGNORECASE),
    re.compile(r"\bcold outreach\b", re.IGNORECASE),
    re.compile(r"\bprospect lists?\b", re.IGNORECASE),
    re.compile(r"\bdata entry\b", re.IGNORECASE),
    re.compile(r"\bmanual research\b", re.IGNORECASE),
    re.compile(r"\blinkedin leads?\b", re.IGNORECASE),
    re.compile(r"\bemail list building\b", re.IGNORECASE),
    re.compile(r"\bappointment setting\b", re.IGNORECASE),
    re.compile(r"\bappointment setter\b", re.IGNORECASE),
    re.compile(r"\blead list building\b", re.IGNORECASE),
    re.compile(r"\bmanual lead list\b", re.IGNORECASE),
)

SUPPORT_OPS_PHRASES = (
    " customer support setup ",
    " customer support ",
    " support reps ",
    " support rep ",
    " support process setup ",
    " support team setup ",
    " support manager ",
    " hiring support reps ",
    " gorgias ",
    " zendesk ",
    " intercom ",
    " loop returns ",
)

MARKETING_ONLY_PHRASES = (
    " social media manager ",
    " marketing assistant ",
    " campaign manager ",
    " content marketing ",
    " copywriting ",
    " seo ",
    " ads manager ",
    " google ads ",
    " meta ads ",
    " paid ads ",
)

VA_ADMIN_PHRASES = (
    " virtual assistant ",
    " admin assistant ",
    " administrative assistant ",
    " data entry ",
    " research assistant ",
    " spreadsheet cleanup ",
    " lead list building ",
    " manual lead list ",
)

NO_CODE_BUILDER_PHRASES = (
    " tilda ",
    " wix ",
    " squarespace ",
    " godaddy website builder ",
    " carrd ",
    " canva ",
    " elementor ",
    " webflow ",
    " shopify theme ",
)

NO_CODE_ALLOWED_TECH_PHRASES = (
    " custom code ",
    " api ",
    " storefront api ",
    " headless ",
    " webhook ",
    " integration ",
)

CREATIVE_ONLY_PHRASES = (
    " logo design ",
    " banner design ",
    " social media creatives ",
    " canva templates ",
    " presentation design ",
    " print design ",
    " branding ",
)

CREATIVE_DIRECTOR_ROLE_PHRASES = (
    " creative director ",
    " creative directors ",
    " art director ",
    " art directors ",
    " clothing brand ",
    " clothing brands ",
    " fashion brand ",
    " fashion brands ",
    " brand campaign creative ",
    " social creative ",
    " social ad creative ",
    " ad creative ",
    " visual direction ",
    " creative strategy ",
)

CREATIVE_DIRECTOR_ROLE_REGEXES = (
    re.compile(r"\bcreative directors?\b", re.IGNORECASE),
    re.compile(r"\bart directors?\b", re.IGNORECASE),
    re.compile(r"\bclothing brands?\b", re.IGNORECASE),
    re.compile(r"\bfashion brands?\b", re.IGNORECASE),
    re.compile(r"\bbrand campaign creative\b", re.IGNORECASE),
    re.compile(r"\bsocial(?: ad)? creative\b", re.IGNORECASE),
    re.compile(r"\bad creative\b", re.IGNORECASE),
    re.compile(r"\bvisual direction\b", re.IGNORECASE),
    re.compile(r"\bcreative strategy\b", re.IGNORECASE),
)

CREATIVE_ROLE_TECHNICAL_OVERRIDE_PHRASES = (
    " build ",
    " develop ",
    " backend ",
    " api ",
    " integration ",
    " webhook ",
    " asset pipeline ",
    " asset management ",
    " workflow automation ",
    " image generation workflow ",
    " video generation workflow ",
    " creative generation workflow ",
    " creative platform ",
    " creative tool ",
    " software task ",
    " saas ",
)

DESIGN_TASK_PHRASES = (
    " ux/ui ",
    " ux ui ",
    " ui/ux ",
    " figma ",
    " website design ",
    " landing page design ",
    " dashboard design ",
    " saas website design ",
    " design system ",
    " prototype ",
    " product ui ",
    " ux designer ",
    " website designer ",
)

DESIGN_IMPLEMENTATION_PHRASES = (
    " react ",
    " next.js ",
    " nextjs ",
    " frontend implementation ",
    " implementation ",
    " figma to react ",
    " figma-to-code ",
    " full-stack ",
    " full stack ",
    " api ",
    " backend ",
)

GENERIC_ROLE_PHRASES = (
    " full stack developer ",
    " full-stack developer ",
    " senior engineer ",
    " lead engineer ",
    " technical lead ",
    " multiple roles ",
    " software engineer ",
    " developer role ",
)

LONG_TERM_ROLE_PHRASES = (
    " long-term ",
    " long term ",
    " long-term role ",
    " long term role ",
    " full-time role ",
    " full time role ",
    " staff augmentation ",
    " agency hiring ",
    " more than 6 months ",
    " long-term partnership ",
)

US_STAFFING_SIGNAL_PHRASES = (
    " est work hours ",
    " rate range ",
    " long-term contract ",
    " long term contract ",
    " staff augmentation ",
    " work authorization ",
    " w2 ",
    " c2c ",
)

US_STAFFING_SIGNAL_REGEXES = (
    re.compile(r"\bw2\b", re.IGNORECASE),
    re.compile(r"\bc2c\b", re.IGNORECASE),
    re.compile(r"\b(?:usc|u\.s\. citizen)\b", re.IGNORECASE),
    re.compile(r"\bgc\b", re.IGNORECASE),
    re.compile(r"\bh1b\b", re.IGNORECASE),
    re.compile(r"\bead(?:s)?\b", re.IGNORECASE),
    re.compile(r"\bopt\b", re.IGNORECASE),
    re.compile(r"\bcpt\b", re.IGNORECASE),
    re.compile(r"\bwork authorization\b", re.IGNORECASE),
    re.compile(r"\best work hours?\b", re.IGNORECASE),
    re.compile(r"\b(?:6|12|18|24)\s*months?\b", re.IGNORECASE),
    re.compile(r"\blong[- ]term contract\b", re.IGNORECASE),
    re.compile(r"\brate range\b", re.IGNORECASE),
)

US_WORK_AUTHORIZATION_REGEXES = (
    re.compile(r"\bw2\b", re.IGNORECASE),
    re.compile(r"\bc2c\b", re.IGNORECASE),
    re.compile(r"\b(?:usc|u\.s\. citizen)\b", re.IGNORECASE),
    re.compile(r"\bgc\b", re.IGNORECASE),
    re.compile(r"\bh1b\b", re.IGNORECASE),
    re.compile(r"\bead(?:s)?\b", re.IGNORECASE),
    re.compile(r"\bopt\b", re.IGNORECASE),
    re.compile(r"\bcpt\b", re.IGNORECASE),
    re.compile(r"\bwork authorization\b", re.IGNORECASE),
)

WHATSAPP_TEMPLATE_NOISE_PHRASES = (
    " whatsapp template ",
    " template chat whatsapp ",
    " menghasilkan uang ",
    " earn money ",
    " marketing template ",
)

SECONDARY_BACKEND_PHRASES = (
    " fastapi ",
    " python ",
    " python3 ",
)

HARD_REJECT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "phishing": ("phishing",),
    "wallet drainer": ("wallet drainer", "drainer"),
    "private key stealer": ("private key stealer", "steal private key"),
    "seed phrase stealing": ("seed phrase", "mnemonic stealing"),
    "captcha solving": ("captcha solving", "solve captcha"),
    "adult content": ("adult content", "nsfw", "onlyfans"),
}

PROJECT_SIGNAL_PHRASES = (
    " нужен бот ",
    " need a bot ",
    " нужен telegram bot ",
    " нужен телеграм бот ",
    " нужен тг бот ",
    " нужно сделать telegram bot ",
    " нужно сделать телеграм бота ",
    " сделать telegram bot ",
    " сделать телеграм бота ",
    " разработать telegram bot ",
    " разработать телеграм бота ",
    " написать telegram bot ",
    " написать телеграм бота ",
    " разработать ",
    " разработка ",
    " написать скрипт ",
    " написать бота ",
    " сделать парсер ",
    " нужна интеграция ",
    " настроить интеграцию ",
    " нужно автоматизировать ",
    " надо автоматизировать ",
    " автоматизировать ",
    " автоматизация ",
    " автоматизировать заявки ",
    " автоматизировать crm ",
    " автоматизировать отчеты ",
    " автоматизировать отчёты ",
    " автоматизировать парсинг ",
    " автоматизировать google sheets ",
    " автоматизировать telegram ",
    " автоматизировать телеграм ",
    " automation script ",
    " backend automation script ",
    " workflow automation ",
    " data pipeline automation ",
    " настроить webhook ",
    " подключить webhook ",
    " интеграция через api ",
    " настроить api integration ",
    " подключить api ",
    " синхронизация через api ",
    " mvp ",
    " разовая задача ",
    " one-off task ",
    " one off task ",
    " проект ",
    " project ",
    " тз ",
    " technical specification ",
    " deadline ",
    " дедлайн ",
    " fixed budget ",
    " fixed-price ",
    " fixed price ",
    " фиксированный бюджет ",
    " оплата за задачу ",
    " freelance ",
    " фриланс ",
    " исполнитель ",
    " contractor ",
    " ищу разработчика на задачу ",
    " looking for a developer for a task ",
    " нужно сделать ",
)

CONTRACT_OR_FREELANCE_SIGNAL_PHRASES = (
    " contract ",
    " contractor ",
    " freelance ",
    " part-time ",
    " part time ",
    " consulting ",
    " consultant ",
    " hourly ",
    " temporary ",
    " fixed price ",
    " fixed-price ",
    " paid project ",
)

DIRECT_PROJECT_OVERRIDE_PHRASES = (
    " нужен бот ",
    " need a bot ",
    " нужен telegram bot ",
    " нужен телеграм бот ",
    " нужен тг бот ",
    " нужно сделать telegram bot ",
    " нужно сделать телеграм бота ",
    " сделать telegram bot ",
    " сделать телеграм бота ",
    " разработать telegram bot ",
    " разработать телеграм бота ",
    " написать telegram bot ",
    " написать телеграм бота ",
    " написать скрипт ",
    " написать бота ",
    " сделать парсер ",
    " нужна интеграция ",
    " настроить интеграцию ",
    " нужно автоматизировать ",
    " надо автоматизировать ",
    " автоматизировать заявки ",
    " автоматизировать crm ",
    " автоматизировать отчеты ",
    " автоматизировать отчёты ",
    " автоматизировать парсинг ",
    " автоматизировать google sheets ",
    " автоматизировать telegram ",
    " автоматизировать телеграм ",
    " automation script ",
    " backend automation script ",
    " workflow automation ",
    " data pipeline automation ",
    " настроить webhook ",
    " подключить webhook ",
    " интеграция через api ",
    " настроить api integration ",
    " подключить api ",
    " синхронизация через api ",
    " mvp ",
    " разовая задача ",
    " fixed budget ",
    " фиксированный бюджет ",
    " оплата за задачу ",
    " ищу разработчика на задачу ",
    " нужно сделать ",
)

TECHNICAL_BUILD_PHRASES = (
    " api ",
    " интегра",
    " automation ",
    " автоматиза",
    " webhook ",
    " web hook ",
    " bot ",
    " бот ",
    " telegram bot ",
    " parser ",
    " парсер ",
    " backend ",
    " script ",
    " скрипт ",
    " develop ",
    " разработ",
    " sync ",
    " синхрон",
    " data ",
    " данные ",
    " module ",
    " модул",
)

VACANCY_SIGNAL_PHRASES = (
    " вакансия ",
    " vacancy ",
    " job opening ",
    " job posting ",
    " ищем сотрудника ",
    " ищем специалиста в команду ",
    " в команду ",
    " резюме ",
    " resume ",
    " hh.ru ",
    " hh ",
    " headhunter ",
    " собеседование ",
    " interview ",
    " коммерческий опыт ",
    " higher education ",
    " высшее образование ",
    " график ",
    " schedule ",
    " занятость ",
    " employment ",
    " full-time ",
    " full time ",
    " part-time ",
    " part time ",
    " штат ",
    " staff ",
    " payroll ",
    " оформление ",
    " оклад ",
    " salary ",
    " зарплата ",
    " recruiter ",
    " hr ",
    " hrbp ",
    " рекрутер ",
    " удаленная работа ",
    " remote job ",
)

MANAGER_ROLE_PHRASES = (
    " менеджер по приему заявок ",
    " менеджер по приёму заявок ",
    " менеджер по продажам ",
    " sales manager ",
    " account manager ",
    " оператор ",
    " консультирование клиентов ",
    " обработка входящих обращений ",
    " ведение клиентской базы ",
    " поддержание связи с клиентами ",
    " грамотная устная и письменная речь ",
    " без опыта ",
    " no experience ",
    " студенты ",
    " students ",
    " помощь в выборе продукта ",
    " работа с клиентами ",
    " customer support ",
    " support manager ",
    " tech support ",
    " техподдержка ",
    " client communication ",
)

REDDIT_HIRING_INTENT_PHRASES = (
    "[hiring]",
    " hiring ",
    " looking for ",
    " need someone ",
    " need developer ",
    " need a developer ",
    " seeking contractor ",
)

REDDIT_SELLER_INTENT_PHRASES = (
    "[for hire]",
    " for hire ",
    " available for work ",
    " hire me ",
    " my portfolio ",
)

SALES_NOISE_PHRASES = (
    " business development manager ",
    " appointment setter ",
    " lead generation ",
    " virtual assistant ",
    " cold calling ",
    " outreach specialist ",
)

HARD_VACANCY_MARKER_PHRASES = (
    " собеседование ",
    " interview ",
    " оффер ",
    " offer ",
    " зарплата ",
    " оклад ",
    " в месяц ",
    " резюме ",
    " resume ",
    " полный рабочий день ",
    " full working day ",
    " full-time ",
    " full time ",
    " в команду ",
)

CRM_TERMS = (
    " crm ",
    " amocrm ",
    " amo crm ",
    " bitrix ",
    " bitrix24 ",
)

CRM_TECHNICAL_CONTEXT_PHRASES = (
    " api ",
    " integration ",
    " интегра",
    " automation ",
    " автоматиза",
    " webhook ",
    " web hook ",
    " bot ",
    " бот ",
    " telegram bot ",
    " parser ",
    " парсер ",
    " backend ",
    " script ",
    " скрипт ",
    " разработ",
    " synchronize ",
    " sync ",
    " синхрон",
    " module ",
    " модул",
    " данные ",
    " data ",
    " бизнес-процесс ",
    " бизнес процесс ",
    " воронк",
)

CRM_USER_SKILL_PHRASES = (
    " пользователь пк ",
    " pc user ",
    " знание crm ",
    " опыт работы в crm ",
    " работа в crm ",
    " ведение crm ",
    " ведение клиентской базы ",
    " работа с клиентами ",
    " call center ",
    " sales funnel ",
)

BITRIX_CONSULTING_PHRASES = (
    " под ключ ",
    " внедрение ",
    " implementation ",
    " администрирование ",
    " administration ",
    " обучение ",
    " training ",
    " демонстраци",
    " presentation ",
    " презентаци",
    " сопровождение ",
)

STACK_MISMATCH_PHRASES = (
    " android ",
    " android-разработчик ",
    " ios ",
    " ios-разработчик ",
    " flutter ",
    " react native ",
    " swift ",
    " kotlin ",
    " unity ",
    " java ",
    " spring ",
    " spring boot ",
    " kafka ",
    " mobile developer ",
    " mobile engineer ",
)

VACANCY_REGEXES = (
    re.compile(r"\b(?:опыт|experience)\b.{0,24}\b(?:от|from)?\s*\d+\+?\s*(?:лет|years?)\b", re.IGNORECASE),
    re.compile(r"\b(?:коммерческий опыт)\b.{0,16}\b(?:от)?\s*\d+\+?\s*лет\b", re.IGNORECASE),
    re.compile(r"\b(?:до|from|up to)?\s*\d[\d\s]{3,}\s*(?:₽|руб(?:\.|лей)?|rub)\s*(?:в\s*месяц|/ ?month|per month)\b", re.IGNORECASE),
    re.compile(r"\b(?:salary|зарплата|оклад)\b.{0,24}\b(?:month|месяц)\b", re.IGNORECASE),
)

BANK_CORP_SIGNAL_REGEXES = (
    re.compile(r"\b(?:сбер|sber|банк|bank|corp|corporation)\b", re.IGNORECASE),
)

TOXIC_RISK_KEYWORDS: dict[str, tuple[str, ...]] = {
    "bypass kyc": ("bypass kyc",),
    "stolen account": ("stolen account", "buy account"),
    "carding": ("carding",),
    "fake volume": ("fake volume",),
    "wash trading": ("wash trading",),
    "fake holders": ("fake holders",),
    "fake transactions": ("fake transactions",),
    "crypto scam": ("crypto scam",),
    "botnet": ("botnet",),
    "spam attack": ("spam attack",),
    "fake airdrop": ("fake airdrop",),
    "rug pull": ("rug pull",),
    "scam token": ("scam token",),
}

URL_PATTERN = re.compile(r"https?://[^\s<>()\"']+|(?:www\.)[^\s<>()\"']+", flags=re.IGNORECASE)
EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
TELEGRAM_USERNAME_PATTERN = re.compile(r"(?<![\w@])@[A-Za-z0-9_]{4,}")
TELEGRAM_URL_PATTERN = re.compile(r"https?://t\.me/(?:s/)?[A-Za-z0-9_]+", flags=re.IGNORECASE)
LATIN_WORD_PATTERN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĀ-ɏ]+")

DM_PHRASES = (
    " dm me ",
    " pm me ",
    " message me ",
    " write me ",
    " contact me ",
    " send cv ",
    " send resume ",
    " email me ",
    " reach out ",
)

MARKETPLACE_HOST_MARKERS = (
    "upwork.com",
    "freelancer.com",
    "peopleperhour.com",
    "guru.com",
    "workana.com",
    "truelancer.com",
)

EXTERNAL_APPLY_HOST_MARKERS = (
    "greenhouse.io",
    "boards.greenhouse.io",
    "job-boards.greenhouse.io",
    "lever.co",
    "jobs.lever.co",
    "ashbyhq.com",
    "workable.com",
    "applytojob.com",
)

COMMUNITY_HOST_MARKERS = (
    "discord.gg",
    "discord.com",
)

NON_COMPANY_HOST_MARKERS = (
    *MARKETPLACE_HOST_MARKERS,
    *EXTERNAL_APPLY_HOST_MARKERS,
    *COMMUNITY_HOST_MARKERS,
    "t.me",
    "telegram.me",
    "github.com",
    "reddit.com",
    "x.com",
    "twitter.com",
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "youtube.com",
)

CONTACT_BONUS_RULES = {
    "telegram_username": (12, "direct_telegram_contact"),
    "email": (12, "visible_email_contact"),
    "reddit_author": (6, "reddit_author_reachable"),
    "github": (10, "github_contact_path"),
    "external_apply_url": (8, "external_apply_available"),
    "company_domain": (6, "company_domain_visible"),
    "discord": (5, "discord_contact_path"),
    "explicit_dm_phrase": (4, "explicit_dm_phrase"),
}

DIRECT_CONTACT_SIGNALS = {
    "telegram_username",
    "email",
    "reddit_author",
}

DIGEST_CONTACT_SIGNALS = {
    "telegram_username",
    "email",
    "reddit_author",
    "github",
    "external_apply_url",
    "company_domain",
    "discord",
}

BUDGET_PLACEHOLDER_PATTERNS = (
    "по договоренности",
    "договоримся",
    "обсуждается",
    "negotiable",
    "tbd",
    "not specified",
)

CURRENCY_RATES_USD: dict[str, float] = {
    "USD": 1.0,
    "EUR": 1.15,
    "GBP": 1.35,
    "RUB": 0.0125,
    "INR": 0.0105,
    "UAH": 0.024,
    "KZT": 0.00205,
}

CURRENCY_PATTERNS: dict[str, tuple[str, ...]] = {
    "USD": (r"\$", r"\busd\b", r"\busdt\b"),
    "EUR": (r"€", r"\beur\b"),
    "GBP": (r"£", r"\bgbp\b"),
    "RUB": (r"₽", r"\brub\b", r"\bруб\.?\b", r"рублей"),
    "INR": (r"₹", r"\binr\b"),
    "UAH": (r"₴", r"\buah\b", r"\bгрн\b"),
    "KZT": (r"₸", r"\bkzt\b", r"тенге"),
}

NUMBER_PATTERN = r"\d[\d\s,._]*"


@dataclass(slots=True)
class BudgetAnalysis:
    min_usd: Optional[float] = None
    max_usd: Optional[float] = None
    estimate_usd: Optional[float] = None
    confidence: str = "low"
    currencies: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    placeholder: bool = False
    missing: bool = False
    has_numeric_budget: bool = False


@dataclass(slots=True)
class ContactAnalysis:
    contact_signals: list[str] = field(default_factory=list)
    contactability: str = "unknown"
    actionability_bonus: int = 0
    actionability_reasons: list[str] = field(default_factory=list)
    has_digest_contact_path: bool = False


@dataclass(slots=True)
class LanguageAnalysis:
    dominant_language: str = "unknown"
    allowed_for_digest: bool = False
    total_letters: int = 0
    latin_letters: int = 0
    cyrillic_letters: int = 0
    other_letters: int = 0
    script_counts: dict[str, int] = field(default_factory=dict)
    english_stopword_hits: int = 0
    foreign_stopword_hits: int = 0
    foreign_stopword_language: str = ""


def _normalize_text(parts: Iterable[str]) -> str:
    combined = " ".join(part for part in parts if part)
    normalized = combined.casefold()
    normalized = re.sub(r"\s+", " ", normalized)
    return f" {normalized} "


def _dedupe(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))


def _find_phrase_matches(text: str, phrases: Iterable[str]) -> list[str]:
    return _dedupe([phrase.strip() for phrase in phrases if phrase and phrase in text])


def _find_regex_matches(text: str, patterns: Iterable[re.Pattern[str]]) -> list[str]:
    matches: list[str] = []
    for pattern in patterns:
        match = pattern.search(text)
        if match:
            matches.append(match.group(0).strip())
    return _dedupe(matches)


def _find_keywords(text: str, patterns: dict[str, tuple[str, ...]]) -> list[str]:
    matches: list[str] = []
    for keyword, variants in patterns.items():
        for variant in variants:
            candidate = variant.casefold()
            if candidate in text:
                matches.append(keyword)
                break
    return matches


def _find_task_archetypes(text: str) -> list[str]:
    matches: list[str] = []
    for reason, variants in POSITIVE_TASK_ARCHETYPE_PHRASES.items():
        if any(variant.casefold() in text for variant in variants):
            matches.append(reason)
    return _dedupe(matches)


def _has_contact(text: str) -> bool:
    return bool(
        TELEGRAM_URL_PATTERN.search(text)
        or TELEGRAM_USERNAME_PATTERN.search(text)
        or EMAIL_PATTERN.search(text)
    )


def _iter_payload_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        text = value.strip()
        if text:
            yield text
        return

    if isinstance(value, dict):
        for nested in value.values():
            yield from _iter_payload_strings(nested)
        return

    if isinstance(value, (list, tuple, set)):
        for nested in value:
            yield from _iter_payload_strings(nested)


_ENGLISH_STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "need",
    "build",
    "looking",
    "developer",
    "engineer",
    "project",
    "help",
    "this",
    "that",
    "our",
    "your",
    "from",
    "into",
    "will",
    "are",
    "you",
    "we",
}

_FOREIGN_LATIN_STOPWORDS: dict[str, set[str]] = {
    "es": {
        "para",
        "con",
        "que",
        "una",
        "un",
        "necesito",
        "necesitamos",
        "buscamos",
        "por",
        "las",
        "los",
        "del",
        "como",
    },
    "id": {
        "dan",
        "untuk",
        "dengan",
        "yang",
        "kami",
        "mencari",
        "perlu",
        "dari",
        "ini",
        "anda",
        "dalam",
    },
    "tr": {
        "ve",
        "için",
        "ile",
        "bir",
        "bu",
        "gibi",
        "arıyoruz",
        "gerekli",
        "olan",
        "daha",
        "ihtiyacımız",
    },
}

_LANGUAGE_SCRIPT_TO_CODE = {
    "arabic": "ar",
    "hebrew": "he",
    "cjk": "cjk",
    "devanagari": "hi",
    "other": "other",
}


def _strip_language_noise(value: str) -> str:
    cleaned = URL_PATTERN.sub(" ", value or "")
    cleaned = TELEGRAM_URL_PATTERN.sub(" ", cleaned)
    cleaned = EMAIL_PATTERN.sub(" ", cleaned)
    cleaned = TELEGRAM_USERNAME_PATTERN.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _language_script_bucket(character: str) -> str:
    codepoint = ord(character)
    if 0x0041 <= codepoint <= 0x005A or 0x0061 <= codepoint <= 0x007A:
        return "latin"
    if (
        0x00C0 <= codepoint <= 0x024F
        or 0x1E00 <= codepoint <= 0x1EFF
    ):
        return "latin"
    if (
        0x0400 <= codepoint <= 0x052F
        or 0x2DE0 <= codepoint <= 0x2DFF
        or 0xA640 <= codepoint <= 0xA69F
        or 0x1C80 <= codepoint <= 0x1C8F
    ):
        return "cyrillic"
    if (
        0x0600 <= codepoint <= 0x06FF
        or 0x0750 <= codepoint <= 0x077F
        or 0x08A0 <= codepoint <= 0x08FF
        or 0xFB50 <= codepoint <= 0xFDFF
        or 0xFE70 <= codepoint <= 0xFEFF
    ):
        return "arabic"
    if 0x0590 <= codepoint <= 0x05FF:
        return "hebrew"
    if (
        0x0900 <= codepoint <= 0x097F
        or 0xA8E0 <= codepoint <= 0xA8FF
    ):
        return "devanagari"
    if (
        0x3040 <= codepoint <= 0x30FF
        or 0x3400 <= codepoint <= 0x4DBF
        or 0x4E00 <= codepoint <= 0x9FFF
        or 0xF900 <= codepoint <= 0xFAFF
    ):
        return "cjk"
    return "other"


def _detect_dominant_language(*parts: str) -> LanguageAnalysis:
    raw_text = " ".join(part for part in parts if part)
    cleaned = _strip_language_noise(raw_text)
    if not cleaned:
        return LanguageAnalysis(dominant_language="unknown", allowed_for_digest=False)

    script_counts: Counter[str] = Counter()
    for character in cleaned:
        if not character.isalpha():
            continue
        script_counts[_language_script_bucket(character)] += 1

    latin_letters = int(script_counts.get("latin", 0))
    cyrillic_letters = int(script_counts.get("cyrillic", 0))
    other_letters = int(
        sum(
            script_counts.get(bucket, 0)
            for bucket in ("arabic", "hebrew", "cjk", "devanagari", "other")
        )
    )
    total_letters = latin_letters + cyrillic_letters + other_letters

    latin_tokens = [token.casefold() for token in LATIN_WORD_PATTERN.findall(cleaned)]
    english_stopword_hits = sum(1 for token in latin_tokens if token in _ENGLISH_STOPWORDS)
    foreign_stopword_counts = {
        language: sum(1 for token in latin_tokens if token in stopwords)
        for language, stopwords in _FOREIGN_LATIN_STOPWORDS.items()
    }
    foreign_stopword_language = ""
    foreign_stopword_hits = 0
    if foreign_stopword_counts:
        foreign_stopword_language, foreign_stopword_hits = max(
            foreign_stopword_counts.items(),
            key=lambda item: item[1],
        )

    analysis = LanguageAnalysis(
        dominant_language="unknown",
        allowed_for_digest=False,
        total_letters=total_letters,
        latin_letters=latin_letters,
        cyrillic_letters=cyrillic_letters,
        other_letters=other_letters,
        script_counts=dict(script_counts),
        english_stopword_hits=english_stopword_hits,
        foreign_stopword_hits=foreign_stopword_hits,
        foreign_stopword_language=foreign_stopword_language,
    )

    if total_letters == 0:
        return analysis

    if other_letters >= 12 and other_letters > (latin_letters + cyrillic_letters) and (other_letters / total_letters) >= 0.45:
        dominant_script = max(
            ("arabic", "hebrew", "cjk", "devanagari", "other"),
            key=lambda bucket: script_counts.get(bucket, 0),
        )
        analysis.dominant_language = _LANGUAGE_SCRIPT_TO_CODE.get(dominant_script, "other")
        analysis.allowed_for_digest = False
        return analysis

    if (
        other_letters >= 20
        and other_letters >= max(18, int(latin_letters * 0.25))
        and english_stopword_hits <= 4
    ):
        dominant_script = max(
            ("arabic", "hebrew", "cjk", "devanagari", "other"),
            key=lambda bucket: script_counts.get(bucket, 0),
        )
        analysis.dominant_language = _LANGUAGE_SCRIPT_TO_CODE.get(dominant_script, "other")
        analysis.allowed_for_digest = False
        return analysis

    if cyrillic_letters >= max(latin_letters, other_letters) and cyrillic_letters >= 4:
        analysis.dominant_language = "ru"
        analysis.allowed_for_digest = True
        return analysis

    if latin_letters >= max(cyrillic_letters, other_letters) and latin_letters >= 4:
        if (
            foreign_stopword_hits >= 3
            and foreign_stopword_hits > max(english_stopword_hits * 2, 2)
            and english_stopword_hits <= 1
        ):
            analysis.dominant_language = foreign_stopword_language or "other"
            analysis.allowed_for_digest = False
            return analysis
        analysis.dominant_language = "en"
        analysis.allowed_for_digest = True
        return analysis

    if latin_letters + cyrillic_letters >= max(other_letters, 4):
        analysis.dominant_language = "ru" if cyrillic_letters >= latin_letters else "en"
        analysis.allowed_for_digest = True
        return analysis

    if other_letters >= 4:
        dominant_script = max(
            ("arabic", "hebrew", "cjk", "devanagari", "other"),
            key=lambda bucket: script_counts.get(bucket, 0),
        )
        analysis.dominant_language = _LANGUAGE_SCRIPT_TO_CODE.get(dominant_script, "other")
        analysis.allowed_for_digest = False
        return analysis

    return analysis


def _extract_urls(values: Iterable[str]) -> list[str]:
    urls: list[str] = []
    for value in values:
        for match in URL_PATTERN.findall(value or ""):
            candidate = match.rstrip(".,);]")
            if candidate.startswith("www."):
                candidate = f"https://{candidate}"
            urls.append(candidate)
    return _dedupe(urls)


def _normalize_host(url: str) -> str:
    try:
        host = urlparse(url).netloc.casefold()
    except ValueError:
        return ""
    if host.startswith("www."):
        host = host[4:]
    return host


def _host_matches(host: str, markers: Iterable[str]) -> bool:
    return any(host == marker or host.endswith(f".{marker}") for marker in markers if marker)


def _is_marketplace_host(host: str) -> bool:
    return _host_matches(host, MARKETPLACE_HOST_MARKERS)


def _is_external_apply_url(url: str, host: str) -> bool:
    if _host_matches(host, EXTERNAL_APPLY_HOST_MARKERS):
        return True
    if _is_marketplace_host(host):
        return False
    path = urlparse(url).path.casefold()
    return bool(host and re.search(r"/(careers?|jobs?|apply|join-us|open-positions?)(?:/|$)", path))


def _is_company_domain_host(host: str) -> bool:
    return bool(host and "." in host and not _host_matches(host, NON_COMPANY_HOST_MARKERS))


def _analyze_contact_actionability(lead: Lead) -> ContactAnalysis:
    payload_strings = list(_iter_payload_strings(lead.raw_payload))
    text_values = [lead.title, lead.text, lead.url, lead.author, lead.budget, *payload_strings]
    raw_text = "\n".join(part for part in text_values if part)
    normalized_text = _normalize_text(text_values)
    urls = _extract_urls(text_values)
    hosts = [_normalize_host(url) for url in urls]
    marketplace_hosts = [host for host in hosts if _is_marketplace_host(host)]

    contact_signals: list[str] = []
    actionability_reasons: list[str] = []
    bonus_total = 0

    def add_signal(signal: str) -> None:
        nonlocal bonus_total
        if signal in contact_signals:
            return
        contact_signals.append(signal)
        points, reason = CONTACT_BONUS_RULES[signal]
        bonus_total += points
        actionability_reasons.append(reason)

    if TELEGRAM_USERNAME_PATTERN.search(raw_text) or TELEGRAM_URL_PATTERN.search(raw_text):
        add_signal("telegram_username")

    if EMAIL_PATTERN.search(raw_text):
        add_signal("email")

    if any(_host_matches(host, COMMUNITY_HOST_MARKERS) for host in hosts) or " dm me on discord " in normalized_text:
        add_signal("discord")

    if any(host == "github.com" or host.endswith(".github.com") for host in hosts):
        add_signal("github")

    if any(_is_external_apply_url(url, host) for url, host in zip(urls, hosts)):
        add_signal("external_apply_url")

    if any(_is_company_domain_host(host) for host in hosts):
        add_signal("company_domain")

    if (" reddit.com " in normalized_text or any(host == "reddit.com" or host.endswith(".reddit.com") for host in hosts)) and lead.author.strip():
        add_signal("reddit_author")

    if any(phrase in normalized_text for phrase in DM_PHRASES):
        add_signal("explicit_dm_phrase")

    has_digest_contact_path = any(signal in DIGEST_CONTACT_SIGNALS for signal in contact_signals)
    only_marketplace_links = bool(marketplace_hosts) and all(_is_marketplace_host(host) for host in hosts if host)

    if any(signal in DIRECT_CONTACT_SIGNALS for signal in contact_signals):
        contactability = "direct_contact"
    elif "external_apply_url" in contact_signals:
        contactability = "external_apply"
    elif any(signal in {"company_domain", "github", "discord"} for signal in contact_signals):
        contactability = "company_visible"
    elif only_marketplace_links and not has_digest_contact_path:
        contactability = "platform_only"
        actionability_reasons.append("platform_only_link")
    else:
        contactability = "unknown"

    actionability_bonus = min(15, bonus_total)
    if bonus_total > 15:
        actionability_reasons.append("contactability_bonus_capped")

    return ContactAnalysis(
        contact_signals=_dedupe(contact_signals),
        contactability=contactability,
        actionability_bonus=actionability_bonus,
        actionability_reasons=_dedupe(actionability_reasons),
        has_digest_contact_path=has_digest_contact_path,
    )


def _has_any_prefix(text: str, prefixes: Iterable[str]) -> bool:
    return any(prefix in text for prefix in prefixes if prefix)


def _parse_amount(value: Optional[str]) -> Optional[float]:
    if not value:
        return None

    cleaned = re.sub(r"[^\d,.\s_]", "", value).replace("_", "")
    cleaned = re.sub(r"\s+", "", cleaned)
    if not cleaned:
        return None

    if "," in cleaned and "." in cleaned:
        decimal_separator = "," if cleaned.rfind(",") > cleaned.rfind(".") else "."
        thousands_separator = "." if decimal_separator == "," else ","
        cleaned = cleaned.replace(thousands_separator, "")
        if decimal_separator == ",":
            cleaned = cleaned.replace(",", ".")
    elif cleaned.count(",") > 1:
        cleaned = cleaned.replace(",", "")
    elif cleaned.count(".") > 1:
        cleaned = cleaned.replace(".", "")
    elif "," in cleaned:
        head, tail = cleaned.rsplit(",", 1)
        if len(tail) == 3 and head.replace(",", "").isdigit():
            cleaned = head.replace(",", "") + tail
        else:
            cleaned = head.replace(",", "") + "." + tail
    elif "." in cleaned:
        head, tail = cleaned.rsplit(".", 1)
        if len(tail) == 3 and head.replace(".", "").isdigit():
            cleaned = head.replace(".", "") + tail

    try:
        return float(cleaned)
    except ValueError:
        return None


def _detect_currencies(raw_text: str) -> list[str]:
    matches: list[str] = []
    for code, patterns in CURRENCY_PATTERNS.items():
        if any(re.search(pattern, raw_text, flags=re.IGNORECASE) for pattern in patterns):
            matches.append(code)
    return _dedupe(matches)


def _extract_currency_amounts(raw_text: str) -> list[tuple[str, float]]:
    normalized = raw_text.replace("–", "-").replace("—", "-")
    values: list[tuple[str, float]] = []

    for code, patterns in CURRENCY_PATTERNS.items():
        currency_pattern = "(?:" + "|".join(patterns) + ")"

        prefix_pattern = re.compile(
            rf"(?P<currency>{currency_pattern})\s*(?P<first>{NUMBER_PATTERN})"
            rf"(?:\s*-\s*(?:(?:{currency_pattern})\s*)?(?P<second>{NUMBER_PATTERN}))?",
            flags=re.IGNORECASE,
        )
        suffix_pattern = re.compile(
            rf"(?P<first>{NUMBER_PATTERN})\s*(?P<currency>{currency_pattern})"
            rf"(?:\s*-\s*(?P<second>{NUMBER_PATTERN})(?:\s*(?:{currency_pattern}))?)?",
            flags=re.IGNORECASE,
        )

        for match in prefix_pattern.finditer(normalized):
            first = _parse_amount(match.group("first"))
            second = _parse_amount(match.group("second"))
            if first is not None:
                values.append((code, first))
            if second is not None:
                values.append((code, second))

        for match in suffix_pattern.finditer(normalized):
            first = _parse_amount(match.group("first"))
            second = _parse_amount(match.group("second"))
            if first is not None:
                values.append((code, first))
            if second is not None:
                values.append((code, second))

    return values


def _analyze_budget(lead: Lead, raw_text: str, normalized_text: str) -> BudgetAnalysis:
    currencies = _detect_currencies(raw_text)
    amounts = _extract_currency_amounts(raw_text)
    placeholder = any(marker in normalized_text for marker in BUDGET_PLACEHOLDER_PATTERNS)
    missing = False
    min_usd: Optional[float] = None
    max_usd: Optional[float] = None
    estimate_usd: Optional[float] = None

    converted_values: list[float] = []
    for code, amount in amounts:
        if amount <= 0:
            continue
        converted_values.append(amount * CURRENCY_RATES_USD[code])

    if converted_values:
        min_usd = min(converted_values)
        max_usd = max(converted_values)
        estimate_usd = max_usd
    elif lead.budget_usd_estimate is not None:
        min_usd = float(lead.budget_usd_estimate)
        max_usd = float(lead.budget_usd_estimate)
        estimate_usd = float(lead.budget_usd_estimate)

    if amounts and max(amount for _, amount in amounts) <= 1:
        placeholder = True
        min_usd = None
        max_usd = None
        estimate_usd = None

    if not placeholder and not currencies and estimate_usd is None and not lead.budget.strip():
        missing = True

    flags = [f"currency_detected_{code}" for code in currencies]
    if placeholder:
        flags.append("budget_placeholder_or_negotiable")
    elif missing:
        flags.append("budget_missing")

    if estimate_usd is not None and currencies:
        confidence = "high"
    elif estimate_usd is not None:
        confidence = "medium"
    else:
        confidence = "low"

    return BudgetAnalysis(
        min_usd=round(min_usd, 2) if min_usd is not None else None,
        max_usd=round(max_usd, 2) if max_usd is not None else None,
        estimate_usd=round(estimate_usd, 2) if estimate_usd is not None else None,
        confidence=confidence,
        currencies=currencies,
        flags=_dedupe(flags),
        placeholder=placeholder,
        missing=missing,
        has_numeric_budget=estimate_usd is not None,
    )


def _source_base_score(source: Optional[RadarSource]) -> int:
    if source is not None:
        try:
            return int(source.raw_config.get("source_base"))
        except (TypeError, ValueError):
            pass
    priority = (source.priority if source is not None else "").strip().lower()
    if priority == "high":
        return 20
    if priority == "low":
        return 10
    return 5 if priority in {"manual", "fallback"} else 0


def _score_threshold(priority: str, scoring_config: Optional[dict[str, Any]] = None) -> float:
    config = scoring_config or {}
    high_default = float(config.get("high_priority_min_score_default", 65))
    low_default = float(config.get("low_priority_min_score_default", 82))
    digest_default = float(config.get("digest_min_score", 70))

    normalized_priority = priority.strip().lower()
    if normalized_priority == "high":
        return high_default
    if normalized_priority == "low":
        return low_default
    return digest_default


def resolve_min_score(
    source: Optional[RadarSource],
    scoring_config: Optional[dict[str, Any]] = None,
) -> float:
    if source is not None and source.min_score is not None:
        return float(source.min_score)
    priority = source.priority if source is not None else ""
    return _score_threshold(priority, scoring_config)


def would_send_lead(
    lead: Lead,
    source: Optional[RadarSource],
    scoring_config: Optional[dict[str, Any]] = None,
) -> bool:
    reasons = set(lead.reasons)
    require_contact_signal = bool(
        source is not None and bool(source.raw_config.get("require_contact_signal_for_digest", False))
    )
    require_strong_profile_match = bool(
        source is not None and bool(source.raw_config.get("require_strong_profile_match", False))
    )
    require_contract_or_freelance_signal = bool(
        source is not None and bool(source.raw_config.get("require_contract_or_freelance_signal", False))
    )
    if lead.status in {"duplicate", "rejected", "trash", "skipped", "too_frontend", "low_budget"}:
        return False
    if lead.risk_flags:
        return False
    if "unsupported_language" in reasons:
        return False
    if (
        "creative_director_or_clothing_brand" in reasons
        and "creative_director_technical_override" not in reasons
    ):
        return False
    if require_strong_profile_match and "weak_profile_match" in reasons:
        lead.reasons = _dedupe([*lead.reasons, "requires_strong_profile_match"])
        return False
    if (
        require_contract_or_freelance_signal
        and "contract_or_freelance_signal" not in reasons
        and "very_strong_profile_match" not in reasons
    ):
        lead.reasons = _dedupe([*lead.reasons, "requires_contract_or_freelance_signal"])
        return False
    if "marketing_ads_mismatch" in reasons or "frontend_only_mismatch" in reasons:
        return False
    if "weak_profile_match" in reasons and "budget_below_50_usd" in reasons:
        return False
    if require_contact_signal and lead.contactability == "platform_only" and not any(
        signal in DIGEST_CONTACT_SIGNALS for signal in lead.contact_signals
    ):
        lead.reasons = _dedupe([*lead.reasons, "skipped_platform_only_no_contact"])
        return False
    if (lead.review_band or "").strip().lower() != "digest":
        return False
    return lead.score >= resolve_min_score(source, scoring_config)


def _legacy_score_lead(
    lead: Lead,
    source: Optional[RadarSource],
    scoring_config: Optional[dict[str, Any]] = None,
) -> Lead:
    raw_text = " ".join(part for part in (lead.title, lead.text, lead.budget, lead.author) if part)
    text = _normalize_text((lead.title, lead.text, lead.budget, lead.author))
    title_text = _normalize_text((lead.title,))
    language_analysis = _detect_dominant_language(lead.title, lead.text)
    source_platform = ""
    if source is not None:
        source_platform = str(source.raw_config.get("platform", "")).strip().casefold()
    if not source_platform:
        source_platform = str(lead.raw_payload.get("platform", "")).strip().casefold()
    is_reddit_source = source_platform == "reddit" or str(lead.raw_payload.get("via", "")).strip().casefold() == "reddit_rss"
    core_matches = _find_keywords(text, CORE_KEYWORDS)
    web3_matches = _find_keywords(text, WEB3_KEYWORDS)
    profile_categories = _find_keywords(text, PROFILE_CATEGORY_KEYWORDS)
    negative_matches = _find_keywords(text, NEGATIVE_KEYWORDS)
    marketing_matches = _find_keywords(text, MARKETING_ADS_KEYWORDS)
    frontend_matches = _find_keywords(text, FRONTEND_ONLY_KEYWORDS)
    creative_matches = _find_keywords(text, CREATIVE_MISMATCH_KEYWORDS)
    hard_reject_matches = _find_keywords(text, HARD_REJECT_KEYWORDS)
    toxic_matches = _find_keywords(text, TOXIC_RISK_KEYWORDS)

    if " token " in text:
        if any(
            marker in text
            for marker in (
                " monitor ",
                " monitoring ",
                " track ",
                " tracking ",
                " analyze ",
                " analysis ",
                " alerts ",
                " trading ",
            )
        ):
            if "token monitoring" not in web3_matches:
                web3_matches.append("token monitoring")
        if any(marker in text for marker in (" launch ", " create ", " deploy ")):
            negative_matches.append("token launch")

    matched_keywords = _dedupe([*core_matches, *web3_matches])
    reasons: list[str] = []
    risk_flags: list[str] = []
    status = lead.status or "new"
    strong_profile_match = bool(profile_categories)

    score = _source_base_score(source)
    if score:
        reasons.append(f"source priority base +{score}")

    if strong_profile_match:
        profile_bonus = min(24, len(profile_categories) * 8)
        score += profile_bonus
        reasons.append(f"profile match +{profile_bonus}: {', '.join(_dedupe(profile_categories))}")
    else:
        score -= 16
        reasons.append("weak_profile_match")

    if core_matches:
        core_bonus = min(48, len(core_matches) * 12)
        score += core_bonus
        reasons.append(f"core profile matches +{core_bonus}: {', '.join(_dedupe(core_matches))}")

    if web3_matches:
        web3_bonus = min(28, len(web3_matches) * 7)
        score += web3_bonus
        reasons.append(f"web3/security matches +{web3_bonus}: {', '.join(_dedupe(web3_matches))}")

    contact_analysis = _analyze_contact_actionability(lead)
    if contact_analysis.actionability_bonus:
        score += contact_analysis.actionability_bonus
        reasons.append(f"contactability bonus +{contact_analysis.actionability_bonus}")
    reasons.extend(contact_analysis.actionability_reasons)

    if len((lead.title + " " + lead.text).split()) >= 8:
        score += 10
        reasons.append("clear scope +10")

    for phrase, bonus, reason in (
        (" mvp ", 4, "mentions MVP +4"),
        (" solo ", 3, "solo-friendly +3"),
        (" remote ", 4, "remote format +4"),
        (" freelance ", 4, "freelance format +4"),
        (" fixed price ", 4, "fixed-price format +4"),
        (" Ñ‚Ð· ", 4, "has technical brief +4"),
    ):
        if phrase in text:
            score += bonus
            reasons.append(reason)

    budget_analysis = _analyze_budget(lead, raw_text, text)
    lead.raw_payload = {
        **lead.raw_payload,
        "budget_analysis": asdict(budget_analysis),
    }
    if budget_analysis.estimate_usd is not None:
        lead.budget_usd_estimate = budget_analysis.estimate_usd

    if budget_analysis.max_usd is not None:
        if budget_analysis.max_usd < 50:
            reasons.append("budget_below_50_usd")
            if strong_profile_match:
                reasons.append("weak_budget")
                score -= 4
            else:
                reasons.extend(["weak_budget", "low_budget"])
                status = "low_budget"
                score -= 14
        elif budget_analysis.max_usd >= 150:
            score += 8
            reasons.append("budget_good")
        else:
            score += 5
            reasons.append("budget_acceptable")

        if (
            budget_analysis.min_usd is not None
            and budget_analysis.max_usd is not None
            and budget_analysis.min_usd < 50 <= budget_analysis.max_usd
        ):
            reasons.append("weak_budget_floor")

    reasons.extend(budget_analysis.flags)
    reasons.append(f"budget_confidence_{budget_analysis.confidence}")

    penalty_total = 0
    for penalty in _dedupe(negative_matches):
        if penalty == "token launch":
            penalty_total += 6
            reasons.append("token launch/deploy is outside the main profile -6")
            continue
        if penalty in {"full-time", "office", "onsite", "hybrid", "internship", "hr vacancy", "recruiter"}:
            penalty_total += 10
        elif penalty in {"wordpress-only", "tilda-only"}:
            penalty_total += 12
        else:
            penalty_total += 8
        reasons.append(f"negative signal: {penalty}")

    if marketing_matches:
        penalty_total += 22 if not strong_profile_match else 12
        reasons.append("marketing_ads_mismatch")
        if not strong_profile_match and not has_technical_rescue:
            status = "rejected"

    if frontend_matches:
        penalty_total += 24 if not strong_profile_match else 14
        reasons.append("frontend_only_mismatch")
        if not strong_profile_match:
            status = "too_frontend"

    if creative_matches:
        penalty_total += 18 if not strong_profile_match else 10
        if not strong_profile_match:
            status = "rejected"

    if penalty_total:
        score -= penalty_total

    if toxic_matches:
        risk_flags.extend(sorted(set(toxic_matches)))
        score -= min(20, len(set(toxic_matches)) * 10)
        reasons.append(f"toxic risk flags: {', '.join(sorted(set(toxic_matches)))}")

    if hard_reject_matches:
        risk_flags.extend(sorted(set(hard_reject_matches)))
        status = "rejected"
        score = 0
        reasons.append(f"hard reject: {', '.join(sorted(set(hard_reject_matches)))}")

    lead.contact_signals = contact_analysis.contact_signals
    lead.contactability = contact_analysis.contactability
    lead.actionability_bonus = contact_analysis.actionability_bonus
    lead.actionability_reasons = contact_analysis.actionability_reasons
    lead.raw_payload = {
        **lead.raw_payload,
        "contact_analysis": asdict(contact_analysis),
    }
    lead.matched_keywords = matched_keywords
    lead.reasons = _dedupe(reasons)
    lead.risk_flags = _dedupe(risk_flags)
    lead.status = status
    lead.score = round(max(0, min(100, score)), 2)
    return lead


def score_lead(
    lead: Lead,
    source: Optional[RadarSource],
    scoring_config: Optional[dict[str, Any]] = None,
) -> Lead:
    raw_text = " ".join(part for part in (lead.title, lead.text, lead.budget, lead.author) if part)
    text = _normalize_text((lead.title, lead.text, lead.budget, lead.author))
    title_text = _normalize_text((lead.title,))
    language_analysis = _detect_dominant_language(lead.title, lead.text)
    source_platform = ""
    if source is not None:
        source_platform = str(source.raw_config.get("platform", "")).strip().casefold()
    if not source_platform:
        source_platform = str(lead.raw_payload.get("platform", "")).strip().casefold()
    is_reddit_source = source_platform == "reddit" or str(lead.raw_payload.get("via", "")).strip().casefold() == "reddit_rss"
    core_matches = _find_keywords(text, CORE_KEYWORDS)
    web3_matches = _find_keywords(text, WEB3_KEYWORDS)
    profile_categories = _find_keywords(text, PROFILE_CATEGORY_KEYWORDS)
    negative_matches = _find_keywords(text, NEGATIVE_KEYWORDS)
    marketing_matches = _find_keywords(text, MARKETING_ADS_KEYWORDS)
    frontend_matches = _find_keywords(text, FRONTEND_ONLY_KEYWORDS)
    creative_matches = _find_keywords(text, CREATIVE_MISMATCH_KEYWORDS)
    hard_reject_matches = _find_keywords(text, HARD_REJECT_KEYWORDS)
    toxic_matches = _find_keywords(text, TOXIC_RISK_KEYWORDS)
    project_signal_matches = _find_phrase_matches(text, PROJECT_SIGNAL_PHRASES)
    direct_project_override_matches = _find_phrase_matches(text, DIRECT_PROJECT_OVERRIDE_PHRASES)
    contract_or_freelance_matches = _find_phrase_matches(text, CONTRACT_OR_FREELANCE_SIGNAL_PHRASES)
    technical_build_matches = _find_phrase_matches(text, TECHNICAL_BUILD_PHRASES)
    vacancy_signal_matches = _find_phrase_matches(text, VACANCY_SIGNAL_PHRASES)
    vacancy_regex_matches = _find_regex_matches(text, VACANCY_REGEXES)
    hard_vacancy_marker_matches = _find_phrase_matches(text, HARD_VACANCY_MARKER_PHRASES)
    manager_role_matches = _find_phrase_matches(text, MANAGER_ROLE_PHRASES)
    reddit_hiring_intent_matches = _find_phrase_matches(text, REDDIT_HIRING_INTENT_PHRASES)
    reddit_seller_intent_matches = _find_phrase_matches(text, REDDIT_SELLER_INTENT_PHRASES)
    sales_noise_matches = _find_phrase_matches(text, SALES_NOISE_PHRASES)
    sales_noise_title_matches = _find_phrase_matches(title_text, SALES_NOISE_PHRASES)
    sales_role_matches = _find_phrase_matches(text, SALES_ROLE_PHRASES)
    lead_generation_core_matches = _dedupe(
        [
            *_find_phrase_matches(text, LEAD_GENERATION_CORE_PHRASES),
            *_find_regex_matches(text, LEAD_GENERATION_CORE_REGEXES),
        ]
    )
    manual_lead_generation_matches = _dedupe(
        [
            *_find_phrase_matches(text, MANUAL_LEAD_GENERATION_MISMATCH_PHRASES),
            *_find_regex_matches(text, MANUAL_LEAD_GENERATION_MISMATCH_REGEXES),
        ]
    )
    crm_matches = _find_phrase_matches(text, CRM_TERMS)
    crm_technical_matches = _find_phrase_matches(text, CRM_TECHNICAL_CONTEXT_PHRASES)
    crm_user_skill_matches = _find_phrase_matches(text, CRM_USER_SKILL_PHRASES)
    bitrix_consulting_matches = _find_phrase_matches(text, BITRIX_CONSULTING_PHRASES)
    stack_mismatch_matches = _find_phrase_matches(text, STACK_MISMATCH_PHRASES)
    secondary_backend_matches = _find_phrase_matches(text, SECONDARY_BACKEND_PHRASES)
    bank_corp_matches = _find_regex_matches(text, BANK_CORP_SIGNAL_REGEXES)
    support_ops_matches = _find_phrase_matches(text, SUPPORT_OPS_PHRASES)
    marketing_only_matches = _find_phrase_matches(text, MARKETING_ONLY_PHRASES)
    va_admin_matches = _find_phrase_matches(text, VA_ADMIN_PHRASES)
    no_code_matches = _find_phrase_matches(text, NO_CODE_BUILDER_PHRASES)
    no_code_allowed_matches = _find_phrase_matches(text, NO_CODE_ALLOWED_TECH_PHRASES)
    creative_only_matches = _find_phrase_matches(text, CREATIVE_ONLY_PHRASES)
    creative_director_role_matches = _dedupe(
        [
            *_find_phrase_matches(text, CREATIVE_DIRECTOR_ROLE_PHRASES),
            *_find_regex_matches(text, CREATIVE_DIRECTOR_ROLE_REGEXES),
        ]
    )
    design_task_matches = _find_phrase_matches(text, DESIGN_TASK_PHRASES)
    design_implementation_matches = _find_phrase_matches(text, DESIGN_IMPLEMENTATION_PHRASES)
    generic_role_matches = _find_phrase_matches(text, GENERIC_ROLE_PHRASES)
    long_term_role_matches = _find_phrase_matches(text, LONG_TERM_ROLE_PHRASES)
    us_staffing_matches = _dedupe(
        [
            *_find_phrase_matches(text, US_STAFFING_SIGNAL_PHRASES),
            *_find_regex_matches(text, US_STAFFING_SIGNAL_REGEXES),
        ]
    )
    us_work_authorization_matches = _dedupe(_find_regex_matches(text, US_WORK_AUTHORIZATION_REGEXES))
    whatsapp_template_noise_matches = _find_phrase_matches(text, WHATSAPP_TEMPLATE_NOISE_PHRASES)
    task_archetypes = _find_task_archetypes(text)

    if " token " in text:
        if any(
            marker in text
            for marker in (
                " monitor ",
                " monitoring ",
                " track ",
                " tracking ",
                " analyze ",
                " analysis ",
                " alerts ",
                " trading ",
            )
        ) and "token monitoring" not in web3_matches:
            web3_matches.append("token monitoring")
        if any(marker in text for marker in (" launch ", " create ", " deploy ")):
            negative_matches.append("token launch")

    vacancy_signal_count = len(_dedupe([*vacancy_signal_matches, *vacancy_regex_matches]))
    manager_signal_count = len(manager_role_matches)
    strong_project_signal_matches = [
        match for match in project_signal_matches if match not in {"проект", "project"}
    ]
    project_signal_count = len(project_signal_matches)
    has_project_signal = project_signal_count > 0
    has_strong_project_signal = bool(strong_project_signal_matches)
    has_direct_project_override = bool(direct_project_override_matches)
    has_hard_vacancy_marker = bool(hard_vacancy_marker_matches or vacancy_regex_matches)
    has_technical_build_context = bool(core_matches or web3_matches or technical_build_matches)
    has_backend_execution_signal = bool(
        {"telegram bot", "node.js", "typescript", "backend", "api integration", "rest api", "web scraping", "parser"} & set(core_matches)
        or {"backend", "bot", "api", "scraping"} & set(profile_categories)
    )
    has_contract_or_freelance_signal = bool(contract_or_freelance_matches)
    has_crm_terms = bool(crm_matches)
    has_crm_technical_context = has_crm_terms and bool(crm_technical_matches)
    has_bitrix_terms = bool({"bitrix", "bitrix24"} & set(crm_matches))
    has_bank_corp_context = bool(bank_corp_matches)
    has_task_archetype = bool(task_archetypes)
    has_design_task = bool(design_task_matches)
    has_design_implementation = bool(design_implementation_matches)
    has_no_code_allowed_tech = bool(no_code_allowed_matches)
    has_no_code_builder_mismatch = bool(no_code_matches) and not has_no_code_allowed_tech
    has_creative_only_mismatch = bool(creative_only_matches) and not has_design_implementation
    has_creative_director_role_context = bool(creative_director_role_matches)
    has_sales_role_context = bool(sales_role_matches)
    has_manual_lead_generation_context = bool(lead_generation_core_matches) and bool(manual_lead_generation_matches)
    has_support_ops_context = bool(support_ops_matches)
    has_marketing_only_context = bool(marketing_only_matches)
    has_va_admin_context = bool(va_admin_matches)
    has_generic_role_context = bool(generic_role_matches)
    has_long_term_role_context = bool(long_term_role_matches)
    has_us_staffing_context = bool(
        len(us_staffing_matches) >= 3
        or (us_work_authorization_matches and len(us_staffing_matches) >= 2)
    )
    has_whatsapp_template_noise = bool(whatsapp_template_noise_matches)
    has_manager_human_context = manager_signal_count >= 2 or (
        manager_signal_count >= 1 and not has_technical_build_context
    )
    vacancy_like_context = vacancy_signal_count >= 2
    ambiguous_project_vs_vacancy = (
        vacancy_signal_count >= 1
        and (has_direct_project_override or has_crm_technical_context)
        and has_technical_build_context
    )
    has_concrete_task_match = bool(
        has_task_archetype
        or has_direct_project_override
        or (has_strong_project_signal and has_technical_build_context)
        or has_crm_technical_context
    )
    has_technical_rescue = bool(
        has_backend_execution_signal
        or has_concrete_task_match
        or has_design_implementation
    )
    has_strong_staffing_send_override = bool(
        has_us_staffing_context
        and has_backend_execution_signal
        and has_concrete_task_match
        and has_strong_project_signal
        and has_contract_or_freelance_signal
    )
    has_creative_director_send_override = bool(
        has_creative_director_role_context
        and (
            has_task_archetype
            or has_design_implementation
            or (
                _find_phrase_matches(text, CREATIVE_ROLE_TECHNICAL_OVERRIDE_PHRASES)
                and has_concrete_task_match
                and has_backend_execution_signal
            )
        )
    )
    allow_generic_role_manual_review = bool(
        (has_generic_role_context or has_long_term_role_context) and not has_concrete_task_match
    )

    matched_keywords = _dedupe([*core_matches, *web3_matches])
    reasons: list[str] = []
    risk_flags: list[str] = []
    status = lead.status or "new"
    strong_profile_match = bool(profile_categories)
    score_cap: Optional[float] = None
    min_score = resolve_min_score(source, scoring_config)

    score = _source_base_score(source)
    if score:
        reasons.append(f"source priority base +{score}")

    if strong_profile_match:
        profile_bonus = min(24, len(profile_categories) * 8)
        score += profile_bonus
        reasons.append(f"profile match +{profile_bonus}: {', '.join(_dedupe(profile_categories))}")
    else:
        score -= 16
        reasons.append("weak_profile_match")

    if core_matches:
        core_bonus = min(48, len(core_matches) * 12)
        score += core_bonus
        reasons.append(f"core profile matches +{core_bonus}: {', '.join(_dedupe(core_matches))}")
        if strong_profile_match and has_technical_build_context and len(_dedupe([*core_matches, *web3_matches])) >= 3:
            reasons.append("very_strong_profile_match")

    if secondary_backend_matches and (
        has_project_signal
        or has_direct_project_override
        or any(match in core_matches for match in ("api integration", "rest api", "parser", "web scraping", "automation"))
    ):
        score += 4
        reasons.append("secondary_backend_match +4")
        matched_keywords.append("secondary backend")

    if has_direct_project_override and has_technical_build_context:
        score += 6
        reasons.append("direct client-task override +6")

    if has_strong_project_signal and has_technical_build_context:
        project_bonus = min(18, 6 + len(strong_project_signal_matches) * 2)
        score += project_bonus
        reasons.append(f"project/freelance signals +{project_bonus}")
    elif has_project_signal:
        score += 4
        reasons.append("project intent mentioned +4")

    if is_reddit_source and reddit_hiring_intent_matches:
        reasons.append("hiring_intent_detected")

    if has_contract_or_freelance_signal:
        reasons.append("contract_or_freelance_signal")

    if has_creative_director_role_context:
        reasons.append("creative_director_or_clothing_brand")
        if has_creative_director_send_override:
            reasons.append("creative_director_technical_override")
        elif has_technical_rescue:
            reasons.append("creative_director_send_block")

    if task_archetypes:
        task_bonus = min(24, len(task_archetypes) * 4)
        score += task_bonus
        reasons.extend(task_archetypes)
        reasons.append(f"task archetypes +{task_bonus}")
        matched_keywords.extend(task_archetypes)

    if has_design_task and has_design_implementation:
        score += 4
        reasons.append("design_plus_implementation_context")

    if web3_matches:
        web3_bonus = min(28, len(web3_matches) * 7)
        score += web3_bonus
        reasons.append(f"web3/security matches +{web3_bonus}: {', '.join(_dedupe(web3_matches))}")

    if has_crm_terms:
        if has_crm_technical_context:
            crm_bonus = 8 if {"amocrm", "amo crm"} & set(crm_matches) else 6
            score += crm_bonus
            reasons.append("crm_technical_match")
            reasons.append(f"crm technical context +{crm_bonus}")
            matched_keywords.append("crm technical")
        elif crm_user_skill_matches:
            reasons.append("crm_only_user_skill")
        else:
            reasons.append("crm_context_not_technical")

        if has_bitrix_terms:
            if has_crm_technical_context:
                score += 4
                reasons.append("bitrix_api_integration_match")
                matched_keywords.append("bitrix api integration")
            elif bitrix_consulting_matches:
                reasons.append("bitrix_consulting_mismatch")

    contact_analysis = _analyze_contact_actionability(lead)
    if contact_analysis.actionability_bonus:
        score += contact_analysis.actionability_bonus
        reasons.append(f"contactability bonus +{contact_analysis.actionability_bonus}")
    reasons.extend(contact_analysis.actionability_reasons)

    if len((lead.title + " " + lead.text).split()) >= 8:
        scope_bonus = 3 if (vacancy_like_context or has_manager_human_context) else (8 if has_project_signal else 6)
        score += scope_bonus
        reasons.append(f"clear scope +{scope_bonus}")

    for phrase, bonus, reason in (
        (" mvp ", 4, "mentions MVP +4"),
        (" solo ", 3, "solo-friendly +3"),
        (" freelance ", 4, "freelance format +4"),
        (" fixed price ", 4, "fixed-price format +4"),
        (" тз ", 4, "has technical brief +4"),
    ):
        if phrase in text:
            score += bonus
            reasons.append(reason)

    budget_analysis = _analyze_budget(lead, raw_text, text)
    lead.raw_payload = {
        **lead.raw_payload,
        "budget_analysis": asdict(budget_analysis),
        "contact_analysis": asdict(contact_analysis),
    }
    if budget_analysis.estimate_usd is not None:
        lead.budget_usd_estimate = budget_analysis.estimate_usd

    if budget_analysis.max_usd is not None:
        if budget_analysis.max_usd < 50:
            reasons.append("budget_below_50_usd")
            if strong_profile_match or (has_strong_project_signal and has_technical_build_context):
                reasons.append("weak_budget")
                score -= 4
            else:
                reasons.extend(["weak_budget", "low_budget"])
                status = "low_budget"
                score -= 14
        elif budget_analysis.max_usd >= 150:
            score += 8
            reasons.append("budget_good")
        else:
            score += 5
            reasons.append("budget_acceptable")

        if (
            budget_analysis.min_usd is not None
            and budget_analysis.max_usd is not None
            and budget_analysis.min_usd < 50 <= budget_analysis.max_usd
        ):
            reasons.append("weak_budget_floor")

    reasons.extend(budget_analysis.flags)
    reasons.append(f"budget_confidence_{budget_analysis.confidence}")

    penalty_total = 0
    for penalty in _dedupe(negative_matches):
        if penalty == "token launch":
            penalty_total += 6
            reasons.append("token launch/deploy is outside the main profile -6")
            continue
        if penalty in {"full-time", "office", "onsite", "hybrid", "internship", "hr vacancy", "recruiter"}:
            penalty_total += 10
        elif penalty in {"wordpress-only", "tilda-only"}:
            penalty_total += 12
        else:
            penalty_total += 8
        reasons.append(f"negative signal: {penalty}")

    if stack_mismatch_matches and not (has_direct_project_override and has_technical_build_context):
        penalty_total += 12
        reasons.append("stack_mismatch")

    if is_reddit_source and reddit_seller_intent_matches:
        status = "rejected"
        penalty_total += 45
        reasons.append("seller_self_promo_intent")

    if has_bitrix_terms and bitrix_consulting_matches and not has_crm_technical_context:
        penalty_total += 18
        reasons.append("bitrix_consulting_mismatch")
        if not has_strong_project_signal:
            status = "rejected"

    if has_bank_corp_context:
        if has_direct_project_override and has_technical_build_context:
            reasons.append("project_vs_vacancy_ambiguous")
            score_cap = 74
        elif has_hard_vacancy_marker or vacancy_like_context:
            penalty_total += 6
            reasons.append("corporate_job_context_risk")
        else:
            penalty_total += 4
            reasons.append("corporate_job_context_risk")

    if has_hard_vacancy_marker and not has_direct_project_override:
        if allow_generic_role_manual_review:
            reasons.append("project_vs_vacancy_ambiguous")
            reasons.append("fulltime_job_mismatch")
            penalty_total += 18
            score_cap = min(score_cap, min_score - 1) if score_cap is not None else (min_score - 1)
        else:
            status = "rejected"
            reasons.append("vacancy_mismatch")
            reasons.append("fulltime_job_mismatch")
            penalty_total += 45
    elif vacancy_like_context:
        if has_hard_vacancy_marker and not has_direct_project_override:
            if allow_generic_role_manual_review:
                reasons.append("project_vs_vacancy_ambiguous")
                reasons.append("fulltime_job_mismatch")
                penalty_total += 18
                score_cap = min(score_cap, min_score - 1) if score_cap is not None else (min_score - 1)
            else:
                status = "rejected"
                reasons.append("vacancy_mismatch")
                reasons.append("fulltime_job_mismatch")
                penalty_total += 45
        elif not has_direct_project_override and not has_crm_technical_context:
            if allow_generic_role_manual_review:
                reasons.append("project_vs_vacancy_ambiguous")
                if any(signal in text for signal in (" full-time ", " full time ", " salary ", " зарплата ", " оклад ", " в месяц ")):
                    reasons.append("fulltime_job_mismatch")
                penalty_total += 18
                score_cap = min(score_cap, min_score - 1) if score_cap is not None else (min_score - 1)
            else:
                status = "rejected"
                reasons.append("vacancy_mismatch")
                if any(signal in text for signal in (" full-time ", " full time ", " salary ", " зарплата ", " оклад ", " в месяц ")):
                    reasons.append("fulltime_job_mismatch")
                penalty_total += 40
        else:
            reasons.append("project_vs_vacancy_ambiguous")
            penalty_total += 10
    elif vacancy_signal_count >= 1 and not has_direct_project_override and not has_crm_technical_context:
        penalty_total += 12
        reasons.append("vacancy_mismatch")

    if has_manager_human_context:
        if not has_technical_build_context and not has_crm_technical_context:
            status = "rejected"
            reasons.append("manager_sales_role_mismatch")
            penalty_total += 45
        else:
            reasons.append("project_vs_vacancy_ambiguous")
            penalty_total += 12

    if sales_noise_title_matches and not has_backend_execution_signal:
        status = "rejected"
        reasons.append("sales_role_mismatch")
        penalty_total += 45
    elif sales_noise_matches and (has_manager_human_context or has_crm_terms) and not has_backend_execution_signal:
        status = "rejected"
        reasons.append("sales_role_mismatch")
        penalty_total += 35

    if has_sales_role_context and not has_technical_rescue:
        status = "rejected"
        reasons.append("sales_role_mismatch")
        penalty_total += 35

    if has_support_ops_context:
        if has_technical_rescue:
            reasons.append("support_ops_with_automation_context")
        else:
            penalty_total += 24
            reasons.append("support_ops_without_automation_mismatch")
            if not has_strong_project_signal:
                status = "rejected"

    if has_marketing_only_context and not has_technical_rescue:
        penalty_total += 24
        reasons.append("marketing_only_mismatch")
        status = "rejected"

    if has_manual_lead_generation_context and not has_technical_rescue:
        penalty_total += 30
        reasons.append("lead_generation_manual_marketing_mismatch")
        status = "rejected"

    if has_va_admin_context and not has_technical_rescue:
        penalty_total += 26
        reasons.append("va_admin_mismatch")
        status = "rejected"

    if has_no_code_builder_mismatch and not has_technical_rescue:
        penalty_total += 30
        reasons.append("no_code_builder_mismatch")
        status = "rejected"

    if has_whatsapp_template_noise and not has_technical_rescue:
        penalty_total += 28
        reasons.append("whatsapp_template_mismatch")
        reasons.append("low_context_non_english_mismatch")
        status = "rejected"

    if has_creative_director_role_context and not has_technical_rescue:
        penalty_total += 30
        reasons.append("creative_director_role_mismatch")
        status = "rejected"

    if not language_analysis.allowed_for_digest:
        reasons.append("unsupported_language")
        reasons.append(f"language_detected_{language_analysis.dominant_language or 'other'}")

    if ambiguous_project_vs_vacancy and "project_vs_vacancy_ambiguous" not in reasons:
        reasons.append("project_vs_vacancy_ambiguous")

    if has_crm_terms and not has_crm_technical_context and (vacancy_like_context or has_manager_human_context):
        penalty_total += 8
        if "crm_only_user_skill" not in reasons:
            reasons.append("crm_context_not_technical")

    if has_generic_role_context and not has_concrete_task_match:
        penalty_total += 14
        reasons.append("generic_role_mismatch")
        score_cap = min(score_cap, min_score - 1) if score_cap is not None else (min_score - 1)

    if has_long_term_role_context and not has_concrete_task_match:
        penalty_total += 12
        reasons.append("long_term_role_mismatch")
        score_cap = min(score_cap, min_score - 1) if score_cap is not None else (min_score - 1)

    if has_us_staffing_context:
        reasons.append("us_staffing_or_work_authorization_constraint")
        if us_work_authorization_matches:
            reasons.append("work_authorization_constraints_present")
        if has_strong_staffing_send_override:
            penalty_total += 8
        else:
            penalty_total += 18 if not has_direct_project_override else 12
            if "project_vs_vacancy_ambiguous" not in reasons:
                reasons.append("project_vs_vacancy_ambiguous")
            score_cap = min(score_cap, min_score - 1) if score_cap is not None else (min_score - 1)

    if marketing_matches:
        penalty_total += 22 if not strong_profile_match else 12
        reasons.append("marketing_ads_mismatch")
        if not strong_profile_match and not has_technical_rescue:
            status = "rejected"

    if frontend_matches:
        if has_design_implementation or has_concrete_task_match:
            penalty_total += 6
            reasons.append("frontend_with_implementation_context")
        else:
            penalty_total += 24 if not strong_profile_match else 14
            reasons.append("frontend_only_mismatch")
            if not strong_profile_match:
                status = "too_frontend"

    if creative_matches:
        design_only_context = has_design_task and not has_design_implementation and not has_no_code_builder_mismatch
        if design_only_context:
            penalty_total += 8
            reasons.append("design_manual_review")
            score_cap = min(score_cap, min_score - 1) if score_cap is not None else (min_score - 1)
        elif has_design_task and has_design_implementation:
            penalty_total += 4
            reasons.append("design_plus_implementation_context")
        else:
            penalty_total += 18 if not strong_profile_match else 10
            if {"design", "logo"} & set(creative_matches):
                reasons.append("design_mismatch")
            if "copywriting" in creative_matches:
                reasons.append("copywriting_mismatch")
            if "translation" in creative_matches:
                reasons.append("translation_mismatch")
            if has_creative_only_mismatch and not has_technical_rescue:
                reasons.append("creative_design_only_mismatch")
            if (not strong_profile_match and not design_only_context) or (
                has_creative_only_mismatch and not has_technical_rescue
            ):
                status = "rejected"

    if penalty_total:
        score -= penalty_total

    if toxic_matches:
        risk_flags.extend(sorted(set(toxic_matches)))
        score -= min(20, len(set(toxic_matches)) * 10)
        reasons.append(f"toxic risk flags: {', '.join(sorted(set(toxic_matches)))}")

    if hard_reject_matches:
        risk_flags.extend(sorted(set(hard_reject_matches)))
        status = "rejected"
        score = 0
        reasons.append(f"hard reject: {', '.join(sorted(set(hard_reject_matches)))}")

    review_band = "manual_review"
    reject_reason_markers = {
        "seller_self_promo_intent",
        "sales_role_mismatch",
        "manager_sales_role_mismatch",
        "support_ops_without_automation_mismatch",
        "marketing_only_mismatch",
        "lead_generation_manual_marketing_mismatch",
        "va_admin_mismatch",
        "no_code_builder_mismatch",
        "creative_director_role_mismatch",
        "creative_design_only_mismatch",
        "whatsapp_template_mismatch",
        "low_context_non_english_mismatch",
        "vacancy_mismatch",
    }
    manual_review_reason_markers = {
        "design_manual_review",
        "generic_role_mismatch",
        "long_term_role_mismatch",
        "project_vs_vacancy_ambiguous",
        "unsupported_language",
        "creative_director_send_block",
    }
    effective_score = score
    if score_cap is not None and status not in {"rejected", "trash", "skipped"}:
        effective_score = min(effective_score, score_cap)

    if status in {"duplicate", "rejected", "trash", "skipped", "too_frontend", "low_budget"} or risk_flags:
        review_band = "reject"
    elif any(marker in reasons for marker in reject_reason_markers):
        review_band = "reject"
    elif any(marker in reasons for marker in manual_review_reason_markers):
        review_band = "manual_review"
    elif effective_score >= min_score and has_concrete_task_match and contact_analysis.has_digest_contact_path:
        review_band = "digest"
    elif has_design_task or has_concrete_task_match or strong_profile_match or has_project_signal:
        review_band = "manual_review"
    else:
        review_band = "reject"

    lead.contact_signals = contact_analysis.contact_signals
    lead.contactability = contact_analysis.contactability
    lead.actionability_bonus = contact_analysis.actionability_bonus
    lead.actionability_reasons = contact_analysis.actionability_reasons
    lead.matched_keywords = _dedupe(matched_keywords)
    lead.reasons = _dedupe(reasons)
    lead.risk_flags = _dedupe(risk_flags)
    lead.status = status
    lead.review_band = review_band
    lead.task_archetypes = list(task_archetypes)
    if score_cap is not None and status not in {"rejected", "trash", "skipped"}:
        score = min(score, score_cap)
    lead.score = round(max(0, min(100, score)), 2)
    lead.raw_payload = {
        **lead.raw_payload,
        "review_band": lead.review_band,
        "task_archetypes": list(lead.task_archetypes),
        "language_analysis": asdict(language_analysis),
    }
    return lead
