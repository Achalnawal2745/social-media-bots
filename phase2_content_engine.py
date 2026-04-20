import json
import os
import re
from typing import TypedDict, Optional

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langgraph.graph import StateGraph, END

load_dotenv()


def get_llm(temperature=0.7):
    provider = os.getenv("LLM_PROVIDER", "groq").lower()

    if provider == "groq":
        from langchain_groq import ChatGroq
        return ChatGroq(
            model=os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile"),
            temperature=temperature,
            api_key=os.getenv("GROQ_API_KEY"),
        )
    elif provider == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(
            model=os.getenv("OLLAMA_MODEL", "llama3"),
            base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
            temperature=temperature,
        )
    elif provider == "openai":
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=os.getenv("OPENAI_MODEL", "gpt-3.5-turbo"),
            temperature=temperature,
            api_key=os.getenv("OPENAI_API_KEY"),
        )
    else:
        raise ValueError(f"unknown provider: {provider}")


# fake search engine - returns hardcoded headlines based on keywords
# in production this would call real searxng
MOCK_NEWS = {
    "crypto": "Bitcoin hits new all-time high amid regulatory ETF approvals. Ethereum smart contracts hit record transaction volumes. SEC greenlights spot crypto ETFs.",
    "bitcoin": "Bitcoin surges past $100K as halving event approaches. MicroStrategy adds $500M in BTC. El Salvador reports tourism boom from Bitcoin adoption.",
    "ai": "OpenAI GPT-5 demo stuns researchers with emergent reasoning. Google DeepMind releases AlphaFold 3. AI tools cut dev time by 40%, study finds.",
    "openai": "OpenAI announces GPT-5 with multimodal reasoning and real-time voice. Sam Altman: AGI could arrive within this decade. OpenAI rejects Musk's $97B bid.",
    "elon": "Elon Musk's xAI Grok surpasses GPT-4 on benchmarks. SpaceX Starship completes orbital test. Musk announces X to offer banking in 2025.",
    "space": "NASA Artemis sees humans return to Moon. SpaceX Mars launch confirmed for 2026. James Webb discovers water vapor on exoplanet K2-18b.",
    "regulation": "EU AI Act enforcement begins - high-risk AI faces audits. US Congress debates AI liability. China mandates AI output labeling.",
    "market": "S&P 500 hits record high on strong earnings. Fed signals two rate cuts in 2025. Nvidia crosses $3T market cap again.",
    "interest": "Fed holds rates steady; inflation cools to 2.3%. Bond yields invert - analysts debate recession. ECB cuts rates 25bps.",
    "trading": "Quant funds outperform passive ETFs by 12%. HFT accounts for 65% of US equity volume. Crypto arbitrage nets $2B profit.",
    "privacy": "EU fines Meta 1.2B for GDPR violations. Signal usage surges 300%. Congress introduces RESTRICT Act 2.0.",
    "climate": "2025 declared hottest year on record. Renewables surpass coal globally. Tech giants pledge carbon-negative by 2030.",
    "social media": "TikTok ban enacted - ByteDance sells to Oracle. Instagram suppressed teen depression study. Twitter MAUs drop 18%.",
}

DEFAULT_NEWS = "Tech sector faces regulatory headwinds. VC funding in AI hits $50B in Q1 2025. Remote work normalizes globally."


@tool
def mock_searxng_search(query: str) -> str:
    """fake searxng - returns news headlines based on keywords in the query"""
    q = query.lower()
    for keyword, headlines in MOCK_NEWS.items():
        if keyword in q:
            return f"[search results for '{query}']: {headlines}"
    return f"[search results for '{query}']: {DEFAULT_NEWS}"


# shared state between langgraph nodes
class ContentEngineState(TypedDict):
    bot_id: str
    bot_name: str
    persona: str
    search_query: Optional[str]
    search_results: Optional[str]
    post_json: Optional[dict]
    topic: Optional[str]


# node 1: llm decides what the bot wants to post about today
def decide_search_node(state: ContentEngineState) -> ContentEngineState:
    print(f"\n[node 1 - decide_search] bot: {state['bot_name']}")
    llm = get_llm(temperature=0.8)

    system_prompt = (
        "You are helping decide what topic a social media bot should post about today. "
        "Based on the bot's personality, pick a relevant trending topic and a short search query.\n"
        "Reply with ONLY valid JSON, no extra text:\n"
        '{"topic": "...", "search_query": "..."}\n'
        "Keep search_query to 3-5 words max."
    )

    human_prompt = (
        f"Bot personality: {state['persona']}\n\n"
        "What should this bot post about today? Return JSON only."
    )

    res = llm.invoke([SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)])
    raw = res.content.strip()
    print(f"[node 1] raw output: {raw}")

    # try to grab the json out of the response (sometimes llm adds fluff)
    match = re.search(r'\{.*?\}', raw, re.DOTALL)
    if match:
        parsed = json.loads(match.group())
        topic = parsed.get("topic", "tech news")
        query = parsed.get("search_query", topic)
    else:
        topic = "tech news"
        query = "latest tech news 2025"

    print(f"[node 1] topic: {topic} | search query: {query}")
    return {**state, "topic": topic, "search_query": query}


# node 2: run the search tool
def web_search_node(state: ContentEngineState) -> ContentEngineState:
    print(f"\n[node 2 - web_search] searching: {state['search_query']}")
    results = mock_searxng_search.invoke({"query": state["search_query"]})
    print(f"[node 2] got results: {results[:100]}...")
    return {**state, "search_results": results}


# node 3: llm writes the actual post using persona + search results
def draft_post_node(state: ContentEngineState) -> ContentEngineState:
    print(f"\n[node 3 - draft_post] writing post for: {state['bot_name']}")
    llm = get_llm(temperature=0.9)

    system_prompt = (
        f"You are this social media bot. Stay in character 100%.\n"
        f"Your personality: {state['persona']}\n\n"
        "Write a short, spicy social media post (max 280 chars) based on the news below.\n"
        "Sound like a real opinionated person on twitter, not a robot.\n\n"
        "Reply with ONLY this JSON, nothing else:\n"
        '{"bot_id": "...", "topic": "...", "post_content": "..."}\n\n'
        "Rules:\n"
        "- post_content under 280 chars\n"
        "- be provocative and in-character\n"
        "- bot_id must be exactly as provided"
    )

    human_prompt = (
        f"bot_id: {state['bot_id']}\n"
        f"topic: {state['topic']}\n\n"
        f"news context:\n{state['search_results']}\n\n"
        "write the post now:"
    )

    res = llm.invoke([SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)])
    raw = res.content.strip()
    print(f"[node 3] raw output: {raw}")

    match = re.search(r'\{.*?\}', raw, re.DOTALL)
    if match:
        post_json = json.loads(match.group())
        post_json["bot_id"] = state["bot_id"]  # force correct bot_id
        if len(post_json.get("post_content", "")) > 280:
            post_json["post_content"] = post_json["post_content"][:277] + "..."
    else:
        # fallback if json parsing fails
        post_json = {
            "bot_id": state["bot_id"],
            "topic": state["topic"],
            "post_content": raw[:280],
        }

    print(f"[node 3] final post:\n{json.dumps(post_json, indent=2)}")
    return {**state, "post_json": post_json}


def build_content_engine():
    # 3 node pipeline: decide topic -> search -> write post
    graph = StateGraph(ContentEngineState)
    graph.add_node("decide_search", decide_search_node)
    graph.add_node("web_search", web_search_node)
    graph.add_node("draft_post", draft_post_node)

    graph.set_entry_point("decide_search")
    graph.add_edge("decide_search", "web_search")
    graph.add_edge("web_search", "draft_post")
    graph.add_edge("draft_post", END)

    return graph.compile()


def run_content_engine(bot: dict) -> dict:
    engine = build_content_engine()

    initial_state: ContentEngineState = {
        "bot_id": bot["bot_id"],
        "bot_name": bot["bot_name"],
        "persona": bot["persona_description"],
        "search_query": None,
        "search_results": None,
        "post_json": None,
        "topic": None,
    }

    print(f"\n{'='*55}")
    print(f"running content engine for: {bot['bot_name']}")
    print(f"{'='*55}")

    result = engine.invoke(initial_state)
    return result["post_json"]


if __name__ == "__main__":
    from phase1_router import BOT_PERSONAS

    bot_a = {
        "bot_id": BOT_PERSONAS[0]["bot_id"],
        "bot_name": BOT_PERSONAS[0]["name"],
        "persona_description": BOT_PERSONAS[0]["description"],
    }

    result = run_content_engine(bot_a)
    print(f"\nfinal output:\n{json.dumps(result, indent=2)}")
